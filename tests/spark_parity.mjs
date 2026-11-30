// Run from any directory with node tests/spark_parity.mjs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { scoreSpark } from '../frontend/spark-scorer.mjs';

const root = new URL('../', import.meta.url);
const readJson = path => JSON.parse(readFileSync(new URL(path, root), 'utf8'));
const model = readJson('frontend/public/spark-model.json');
const evidence = readJson('frontend/public/spark-results.json');
const expected = readJson('evidence/sprint4/' + model.run_id + '/score-parity.json');
const rows = new Map(readJson('evidence/parity_vectors.json').map(row => [row.message_id, row.text]));
assert.equal(expected.run_id, evidence.run_id);
assert.equal(expected.run_id, model.run_id);
assert.equal(expected.rows.length, evidence.split_sizes.test);
assert.equal(new Set(expected.rows.map(row => row[0])).size, rows.size);
let maximumError = 0;
for (const [id, sparkScore, sparkDecision] of expected.rows) {
  const result = scoreSpark(rows.get(id), model);
  const error = Math.abs(result.score - sparkScore);
  maximumError = Math.max(maximumError, error);
  assert.ok(error <= 1e-10, 'Score mismatch on ' + id + ': ' + error);
  assert.equal(result.decision, sparkDecision, id);
}
for (const example of evidence.modern_topic_probes.cases) {
  const result = scoreSpark(example.text, model);
  assert.ok(Math.abs(result.score - example.raw_score) <= 1e-10);
  assert.equal(result.decision, example.decision);
}
assert.equal(scoreSpark('６４５', model).reviewReason, 'numeric');
assert.equal(scoreSpark('You have an important customer service announcement from PREMIER.', model).reviewReason, 'service');
assert.throws(() => scoreSpark('  ', model));
console.log(JSON.stringify({run_id: model.run_id, checked: expected.rows.length, maximum_absolute_error: maximumError,
  decision_mismatches: 0, supplemental_probes: evidence.modern_topic_probes.cases.length}, null, 2));
