// Offline by default. A local Login.gov YAML path also enables exact score replay after npm ci.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {loadCharacterReader} from '../frontend/scorer.mjs';
import {scoreStudyCharacter} from '../frontend/study-character.mjs';

const root = new URL('../', import.meta.url);
const bytes = path => readFileSync(new URL(path, root));
const json = path => JSON.parse(bytes(path));
const report = name => json('evidence/showcase/' + name + '.json');
const hash = data => createHash('sha256').update(data).digest('hex');
const outcomes = ['ham', 'spam', 'review'];
const profiles = ['protect', 'catch'];
const total = (counts) => outcomes.reduce((sum, label) => {
  assert.ok(Number.isSafeInteger(counts[label]) && counts[label] >= 0);
  return sum + counts[label];
}, 0);
const candidateFile = bytes('ml/candidates/character-transfer-v2.json');
const model = JSON.parse(candidateFile);
const candidateHash = hash(candidateFile);
const release = report('character-transfer-v2');
assert.equal(candidateHash, release.artifact_sha256);
assert.deepEqual(model.profiles, release.training.thresholds);

// Resolve the same on-demand reader used by both checkers, serving only its local artifact.
const publicFile = bytes('frontend/public/character-model-v1.json');
globalThis.fetch = async url => {
  assert.equal(new URL(url).href, new URL('frontend/public/character-model-v1.json', root).href);
  return new Response(publicFile);
};
const deployed = await (await loadCharacterReader()).loadCharacterModel();
assert.equal(deployed.model_id, release.incumbent);
assert.equal(hash(publicFile), release.incumbent_sha256);
assert.notEqual(candidateHash, release.incumbent_sha256);

for (const name of ['character-transfer-exais-v2', 'financial-transfer-v2', 'character-transfer-gateway-v2']) {
  const result = report(name);
  assert.deepEqual(result.candidate, {model_id: model.model_id, sha256: candidateHash});
  assert.deepEqual(result.incumbent, {model_id: deployed.model_id, sha256: hash(publicFile)});
  const groups = result.by_original_label ?? {spam: {n: result.sample_n, profiles: result.profiles}};
  if (result.by_original_label) assert.deepEqual(Object.keys(groups).sort(), ['ham', 'spam']);
  const measured = Object.values(groups).reduce((n, group) => n + group.n, 0);
  if (result.filter_counts) {
    const f = result.filter_counts;
    assert.equal(measured, f.source_rows - f.other_script_or_no_letters - f.overlap_rows - f.other_rows_in_same_family);
  } else assert.equal(measured, result.sample_n);
  for (const group of Object.values(groups)) {
    for (const id of profiles) {
      const {candidate, incumbent, incumbent_to_candidate: paired} = group.profiles[id];
      assert.equal(candidate.threshold, model.profiles[id]);
      assert.equal(incumbent.threshold, deployed.profiles[id]);
      assert.equal(total(incumbent), group.n);
      assert.equal(total(candidate), group.n);
      for (const label of outcomes) {
        assert.equal(total(paired[label]), incumbent[label], name + ' incumbent ' + label);
        assert.equal(outcomes.reduce((n, old) => n + paired[old][label], 0), candidate[label], name + ' candidate ' + label);
      }
    }
  }
}

// Re-run both candidate thresholds on every bundled validation and test SMS.
const dir = 'data/processed/partitioned_demo/run-1/';
const historical = {};
for (const part of json(dir + 'processing_manifest.json').partitions) {
  const rows = bytes(dir + part.all_path);
  assert.equal(hash(rows), part.all_sha256);
  for (const line of rows.toString('utf8').trimEnd().split('\n')) {
    const {split, text, label} = JSON.parse(line);
    if (split === 'train') continue;
    const observed = historical[split] ??= {};
    for (const id of profiles) {
      const matrix = observed[id] ??= {};
      const counts = matrix[label] ??= {ham: 0, spam: 0, review: 0};
      counts[scoreStudyCharacter(text, model, id).decision]++;
    }
  }
}
let evaluated = 0;
for (const split of ['validation', 'test']) {
  evaluated += release.uci_split_sizes[split];
  for (const id of profiles) assert.deepEqual(historical[split][id], release.outcomes[split].uci[id].candidate);
  for (const [source, audit] of Object.entries(release.added_data)) {
    for (const label of ['ham', 'spam']) {
      const expected = audit[split + '_' + label] ?? 0;
      evaluated += expected;
      for (const id of profiles) {
        const comparison = release.outcomes[split][source]?.[id];
        for (const reader of ['incumbent', 'candidate', 'word', 'incumbent_combined', 'candidate_combined']) {
          const counts = comparison?.[reader]?.[label];
          assert.equal(counts ? total(counts) : 0, expected, [split, source, id, reader, label].join(' '));
        }
      }
    }
  }
}
assert.equal(evaluated, release.parity.examples);
assert.equal(evaluated * profiles.length, release.parity.profile_decisions);

const gsa = report('login-gov-templates');
assert.equal(gsa.candidate.weights_sha256, candidateHash);
assert.equal(gsa.character.weights_sha256, hash(publicFile));
assert.equal(gsa.word.weights_sha256, hash(bytes('frontend/public/model.json')));
for (const id of profiles) {
  for (const key of ['word', 'character', 'candidate']) assert.equal(total(gsa[key].profiles[id]), gsa.distinct_templates);
  assert.equal(gsa.candidate.profiles[id].spam, gsa.distinct_templates);
  assert.equal(gsa.character.profiles[id].spam, 0);
}
if (process.argv[2]) {
  const replay = execFileSync(process.execPath, [
    fileURLToPath(new URL('evaluation/login_gov_templates.mjs', root)), process.argv[2]
  ], {encoding: 'utf8'});
  assert.deepEqual(JSON.parse(replay), gsa, 'Login.gov decision counts and numeric score digests must reproduce');
}
console.log('Matched released reader, candidate weights, paired outcomes and both historical holdouts.' +
  (process.argv[2] ? ' Reproduced all Login.gov scores.' : ''));
