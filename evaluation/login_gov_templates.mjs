// From the repository root after npm ci: node evaluation/login_gov_templates.mjs
// For offline reproduction, pass the path to the pinned English telephony YAML.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import yaml from 'js-yaml';
import {decide} from '../frontend/scorer.mjs';
import {scoreCharacterModel} from '../frontend/character-model.mjs';
import {scoreStudyCharacter} from '../frontend/study-character.mjs';

const repo = 'GSA-TTS/identity-idp';
const commit = '811bf0510b7d3da9006c9f8ecb76294557d35622';
const path = 'config/locales/telephony/en.yml';
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

async function fetchSource() {
  const response = await fetch(`https://raw.githubusercontent.com/${repo}/${commit}/${path}`,
    {signal: AbortSignal.timeout(20000)});
  if (!response.ok) throw new Error('Could not download the pinned locale file: HTTP ' + response.status);
  return Buffer.from(await response.arrayBuffer());
}

const bytes = process.argv[2] ? await readFile(process.argv[2]) : await fetchSource();
const digest = sha256(bytes);
assert.equal(digest, '7a45aa1dd236430f3d0fdd5bfad8c4d1c7561273cdcb1f3584a6331bfb8dc02a', 'Source differs from the inspected revision');
const entries = Object.values(yaml.load(bytes.toString('utf8')).en.telephony)
  .map(event => event.sms).filter(text => typeof text === 'string' && text.trim());
const texts = [...new Set(entries)];
assert.equal(entries.length, 13);
assert.equal(texts.length, 12);

async function scoreFile(file, classify) {
  const weights = await readFile(new URL('../' + file, import.meta.url));
  const model = JSON.parse(weights);
  const profiles = {};
  const scores = [];
  for (const profileId of ['protect', 'catch']) {
    const counts = {ham: 0, spam: 0, review: 0};
    for (const text of texts) {
      const reading = classify(text, model, profileId);
      const decision = reading.decision ?? reading.label;
      assert.ok(Object.hasOwn(counts, decision), 'Unexpected reader decision');
      assert.ok(reading.score === null || Number.isFinite(reading.score), 'Invalid model score');
      scores.push(reading.score === null ? null : reading.score.toFixed(8));
      counts[decision]++;
    }
    profiles[profileId] = counts;
  }
  return {model_id: model.model_id, weights_sha256: sha256(weights),
    scores_sha256: sha256(JSON.stringify(scores)), profiles};
}

const word = await scoreFile('frontend/public/model.json', (text, model, id) =>
  decide(text, model.profiles.find(profile => profile.profile_id === id), model));
const character = await scoreFile('frontend/public/character-model-v1.json', scoreCharacterModel);
const candidate = await scoreFile('ml/candidates/character-transfer-v2.json', scoreStudyCharacter);
console.log(JSON.stringify({
  dataset: 'Login.gov English identity and account notification templates',
  source: `https://github.com/${repo}/blob/${commit}/${path}`,
  license: `https://github.com/${repo}/blob/${commit}/LICENSE.md`,
  source_sha256: digest,
  published_sms_entries: entries.length,
  distinct_templates: texts.length,
  method: 'Every English SMS template in the pinned GSA locale file, deduplicated by exact template body. Variables and line breaks are preserved. Each distinct template counts once. No examples from this source were supplied for training or threshold selection.',
  measures: 'All labels are legitimate by institutional provenance. Spam is a false alarm. Review is an independent outcome. The two profiles use each model’s existing thresholds.',
  limits: 'One US identity service; related notification wording; unfilled template variables. This measures behavior on published templates, not on delivered recipient texts or a representative inbox. No estimate of scam recall or population false-alarm rate.',
  word, character, candidate
}, null, 2));
