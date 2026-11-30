// The training script pipes reference scores over stdin for release-wide verification.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import { compareReadings, decide } from '../frontend/scorer.mjs';
import { loadCharacterModel, scoreCharacterModel } from '../frontend/character-model.mjs';

if (process.argv.includes('--parity')) {
  const { model, examples } = JSON.parse(fs.readFileSync(0, 'utf8'));
  const wordModel = JSON.parse(fs.readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
  const heldout = {};
  for (const {profile_id} of wordModel.profiles) {
    heldout[profile_id] = {};
    for (const actual of ['spam', 'ham']) {
      heldout[profile_id][actual] = { both_flagged: 0, word_only: 0, character_only: 0, neither_flagged: 0 };
    }
  }
  let maxError = 0;
  let scored = 0;
  const splitMessages = { train: 0, validation: 0, test: 0 };
  for (const example of examples) {
    splitMessages[example.split]++;
    for (const id of Object.keys(model.profiles)) {
      const result = scoreCharacterModel(example.text, model, id);
      const expected = example.review ? 'review' : example.score >= model.profiles[id] ? 'spam' : 'ham';
      assert.equal(result.decision, expected);
      if (example.split === 'test') {
        const profile = wordModel.profiles.find(p => p.profile_id === id);
        const wordFlagged = decide(example.text, profile, wordModel).label === 'spam';
        const charFlagged = result.decision === 'spam';
        const group = wordFlagged
          ? (charFlagged ? 'both_flagged' : 'word_only')
          : (charFlagged ? 'character_only' : 'neither_flagged');
        heldout[id][example.label][group]++;
      }
      if (id !== 'protect' || example.review) continue;
      scored++;
      maxError = Math.max(maxError, Math.abs(result.score - example.score));
    }
  }
  assert.ok(maxError < 1e-7);
  console.log(JSON.stringify({
    python_js_parity: { messages: examples.length, split_messages: splitMessages, profile_decisions: 2 * examples.length,
      scored_messages: scored, reviews: examples.length - scored, maximum_absolute_score_error: maxError },
    heldout_spam_flags_by_profile_and_true_label: heldout
  }));
} else {
  const artifact = fs.readFileSync(new URL('../frontend/public/character-model-v1.json', import.meta.url));
  const model = JSON.parse(artifact);
  const release = JSON.parse(fs.readFileSync(new URL('../evidence/showcase/character-v1.json', import.meta.url)));
  assert.equal(model.model_id, release.model_id);
  assert.equal(createHash('sha256').update(artifact).digest('hex'), release.artifact_sha256);
  for (const input of [null, '   ', '１２５', '645', '😶', 'مرحبا', 'x'.repeat(5001)]) {
    const result = scoreCharacterModel(input, model);
    assert.equal(result.decision, 'review');
    assert.deepEqual(result.signals, []);
  }
  const spam = 'WIN a FREE cash prize! Text CLAIM to 87121 now';
  const spamResult = scoreCharacterModel(spam, model);
  assert.equal(spamResult.decision, 'spam');
  assert.ok(spamResult.signals.length > 0 && spamResult.signals.length <= 3);
  assert.ok(spamResult.signals.every(token => token.length <= 32 && spam.includes(token)));
  const wordModel = JSON.parse(fs.readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
  const word = decide(spam, wordModel.profiles[0], wordModel, {[spam]: 'ham'});
  assert.equal(word.label, 'ham');
  assert.equal(compareReadings(word, spamResult).decision, 'spam');
  for (const left of ['spam', 'ham', 'review']) {
    for (const right of ['spam', 'ham', 'review']) {
      const word = {modelLabel: left === 'review' ? 'ham' : left, review: left === 'review' ? 'digits' : ''};
      const result = compareReadings(word, {decision: right});
      assert.equal(result.decision, left === right && left !== 'review' ? left : 'review');
      assert.equal(result.basis, left === 'review' || right === 'review' ? 'insufficient'
        : left === right ? 'agreement' : 'disagreement');
    }
  }
  assert.equal(compareReadings(undefined, undefined).decision, 'review');
  const explain = {intercept: 0, profiles: {protect: 0.5}, features: {
    ' wi': [1, 3], win: [1, 4], 'in ': [1, 3], ' pl': [1, -2], pla: [1, -2], 'an ': [1, -2]
  }};
  assert.deepEqual(scoreCharacterModel('WIN plan WIN', explain).signals, ['WIN']);
  assert.deepEqual(scoreCharacterModel('plan', explain).signals, ['plan']);
  assert.equal(scoreCharacterModel('Meet me at the library after class', model).decision, 'ham');
  assert.equal(scoreCharacterModel('Free call 123 NOW', model).score,
    scoreCharacterModel('FREE call 987 now', model).score);
  assert.ok(Number.isFinite(scoreCharacterModel('__proto__ constructor', model).score));
  assert.throws(() => scoreCharacterModel(spam, model, '__proto__'));
  let calls = 0;
  globalThis.fetch = async (url, options) => {
    calls++;
    assert.equal(url.pathname.endsWith('/public/character-model-v1.json'), true);
    assert.equal(options.body, undefined);
    assert.equal(options.mode, 'same-origin');
    if (calls === 1) return {ok: true, json: async () => ({})};
    return {ok: true, json: async () => model};
  };
  await assert.rejects(loadCharacterModel());
  const [first, second] = await Promise.all([loadCharacterModel(), loadCharacterModel()]);
  assert.equal(first, second);
  assert.equal(calls, 2);
  console.log('Character comparison: input guards, decisions, bounded retry and shared download passed.');
}
