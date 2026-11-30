// Compare the two frozen readers on the same messages. Only aggregate counts leave this process.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {scoreCharacterModel} from '../frontend/character-model.mjs';
import {studyText, scoreStudyCharacter} from '../frontend/study-character.mjs';
import {compareReadings, decide} from '../frontend/scorer.mjs';

const incumbent = JSON.parse(fs.readFileSync(new URL('../frontend/public/character-model-v1.json', import.meta.url)));
const word = JSON.parse(fs.readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
const {artifact, examples} = JSON.parse(fs.readFileSync(0, 'utf8'));
const outcomes = {};
let maxError = 0;
let scored = 0;

function count(counts, trueLabel, decision) {
  const row = counts[trueLabel] ??= {spam: 0, ham: 0, review: 0};
  row[decision]++;
}

for (const row of examples) {
  const split = outcomes[row.split] ??= {};
  const source = split[row.source] ??= {};
  assert.equal(studyText(row.text), row.normalized, 'Python and JavaScript preprocessing must agree.');
  for (const profile of word.profiles) {
    const id = profile.profile_id;
    const selected = source[id] ??= {};
    const first = decide(row.text, profile, word);
    const old = scoreCharacterModel(row.text, incumbent, id);
    const next = scoreStudyCharacter(row.text, artifact, id);
    const expected = row.review ? 'review' : row.expected >= artifact.profiles[id] ? 'spam' : 'ham';
    assert.equal(next.decision, expected);
    if (!row.review && id === 'protect') {
      scored++;
      maxError = Math.max(maxError, Math.abs(next.score - row.expected));
    }
    const decisions = {
      incumbent: old.decision, candidate: next.decision, word: first.label,
      incumbent_combined: compareReadings(first, old).decision,
      candidate_combined: compareReadings(first, next).decision
    };
    for (const [reader, decision] of Object.entries(decisions)) {
      count(selected[reader] ??= {}, row.label, decision);
    }
  }
}
assert.ok(maxError < 1e-7, 'Reference and exported candidate scores differ.');
const parity = {
  examples: examples.length, scored, profile_decisions: 2 * examples.length, maximum_absolute_error: maxError
};
console.log(JSON.stringify({outcomes, parity}));
