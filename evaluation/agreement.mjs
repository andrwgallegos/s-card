// Score the fixed release through the same two readers used in the browser.
// Default: emit historical aggregate JSON. --verify: reproduce the public file.
// --gateway: accept an array of known phishing messages and return counts only.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import {compareReadings, decide} from '../frontend/scorer.mjs';
import {scoreCharacterModel} from '../frontend/character-model.mjs';

const root = new URL('../', import.meta.url);
function json(path) {
  return JSON.parse(fs.readFileSync(new URL(path, root), 'utf8'));
}
const wordModel = json('frontend/public/model.json');
const characterModel = json('frontend/public/character-model-v1.json');
function readings(text, profile) {
  const word = decide(text, profile, wordModel);
  const character = scoreCharacterModel(text, characterModel, profile.profile_id);
  return {word: word.label, character: character.decision, combined: compareReadings(word, character).decision};
}
function counts() {
  return {spam: 0, ham: 0, review: 0};
}
function summarize(rows, profile) {
  const systems = {};
  for (const system of ['word', 'character', 'combined']) {
    systems[system] = {spam: counts(), ham: counts()};
  }
  for (const {text, label} of rows) {
    const decisions = readings(text, profile);
    for (const [system, decision] of Object.entries(decisions)) systems[system][label][decision]++;
  }
  for (const matrix of Object.values(systems)) {
    const total = rows.length;
    const review = matrix.spam.review + matrix.ham.review;
    const resolved = total - review;
    const wrong = matrix.spam.ham + matrix.ham.spam;
    matrix.totals = {messages: total, review, resolved, wrong_among_resolved: wrong,
      coverage: resolved / total, error_rate_among_resolved: resolved ? wrong / resolved : null};
  }
  return systems;
}

function historicalEvaluation() {
  const directory = 'data/processed/partitioned_demo/run-1/';
  const manifest = json(directory + 'processing_manifest.json');
  const partitions = {validation: [], test: []};
  const ids = new Set();
  for (const part of manifest.partitions) {
    const raw = fs.readFileSync(new URL(directory + part.all_path, root));
    assert.equal(createHash('sha256').update(raw).digest('hex'), part.all_sha256);
    for (const line of raw.toString('utf8').trimEnd().split('\n')) {
      const row = JSON.parse(line);
      if (!Object.hasOwn(partitions, row.split)) continue;
      assert.ok(!ids.has(row.message_id), 'An evaluation message appears more than once');
      ids.add(row.message_id);
      partitions[row.split].push(row);
    }
  }
  const splits = {};
  for (const [split, rows] of Object.entries(partitions)) {
    assert.equal(rows.length, 1032);
    splits[split] = {};
    for (const profile of wordModel.profiles) splits[split][profile.profile_id] = summarize(rows, profile);
  }

  const probeSet = json('processing/modern_sms_probes.json');
  const protect = wordModel.profiles.find(profile => profile.profile_id === 'protect');
  const probes = probeSet.cases.map(example => ({id: example.id, scenario_action: example.expected_action,
    ...readings(example.text, protect)}));
  return {
    rule: 'agreement-v1',
    models: [wordModel.model_id, characterModel.model_id],
    policy: 'Use the selected profile on both frozen readers. Return its label only if both readers resolve the text and agree. Otherwise request human review.',
    dataset: 'UCI SMS Spam Collection, fixed historical split',
    source_sha256: manifest.input_sha256,
    definitions: 'Spam and ham rows give actual labels. Columns give system outcomes. Coverage is resolved/messages. Error among resolved is incorrect/resolved. Review has a separate count and is never counted as correct.',
    splits,
    authored_probes: {profile: 'protect', source: 'processing/modern_sms_probes.json', scope: probeSet.scope, cases: probes},
    limitations: 'Previously examined evaluation splits. Both fitted readers share training messages and can agree on the same error. This rule introduces no fitted parameters. No user corrections enter evaluation.'
  };
}

const mode = process.argv[2];
if (mode === '--gateway') {
  const texts = JSON.parse(fs.readFileSync(0, 'utf8'));
  assert.ok(Array.isArray(texts) && texts.length > 0 && texts.every(text => typeof text === 'string'));
  const profiles = {};
  for (const profile of wordModel.profiles) {
    const outcomes = counts();
    for (const text of texts) outcomes[readings(text, profile).combined]++;
    profiles[profile.profile_id] = outcomes;
  }
  console.log(JSON.stringify(profiles));
} else {
  assert.ok(mode === undefined || mode === '--verify', 'Use --verify, --gateway or no option');
  const result = historicalEvaluation();
  if (mode === '--verify') {
    assert.deepEqual(result, json('frontend/public/agreement-evaluation-v1.json'));
    console.log('Matched frozen reader and agreement outcomes on 1,032 validation and 1,032 test texts, both profiles, and eight scenario probes.');
  } else {
    console.log(JSON.stringify(result, null, 2));
  }
}
