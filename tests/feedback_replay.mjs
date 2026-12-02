import assert from 'node:assert/strict';
import { applyHint, replay, signature } from '../evaluation/feedback_replay.mjs';

const original = 'Please collect your parcel from counter 17 today.';
const variant = 'PLEASE collect your parcel from counter 84 today!';
const different = 'Please collect your parcel from the help desk today.';
const ham = { label: 'ham', overridden: false };
const memory = new Map();
const add = text => memory.set(text, { label: 'spam', signature: signature(text) });

add(original);
assert.equal(applyHint(ham, variant, memory), 'review');
assert.equal(applyHint(ham, different, memory), 'ham');
assert.equal(applyHint({ label: 'ham', overridden: true }, variant, memory), 'ham');
assert.equal(applyHint({ label: 'spam' }, variant, memory), 'spam');
assert.equal(applyHint({ label: 'review' }, variant, memory), 'review');
add(variant);
memory.delete(original);
assert.equal(applyHint(ham, original, memory), 'review');
memory.delete(variant);
assert.equal(applyHint(ham, variant, memory), 'ham');
assert.equal(signature('Your parcel 123'), null);
assert.equal(signature('one two one two one two'), null);
assert.equal(signature('Visit <URL> <PHONE_NUMBER> <US_BANK_NUMBER> <DATE_TIME>'), null);
assert.equal(signature('Please find this note on our website first.invalid/path'),
  signature('Please find this note on our website second.invalid/other'));
assert.equal(signature('Please find the message we sent to Alice@example.invalid.'),
  signature('please find the message we sent to Bob@example.invalid'));
assert.equal(signature('Please find the message we sent to https://example.invalid/a'),
  signature('please find the message we sent to https://example.invalid/b'));
assert.notEqual(signature(original), signature('Today please collect your parcel from counter 17.'));
assert.notEqual(signature(original), signature('Please collect your parcel from counter today.'));

// Seven warm-up messages, then three held-out SMS. The fixture makes every message
// lean legitimate, so the corrected exact repeat and the cross-user boundary are observable.
const model = { features: { please: [1, -1] }, intercept: -3 };
const profile = { threshold: 0.5 };
const row = (n, text, label = 'ham', user = 'a', family = 'parcel') =>
  ({ cohort: 'fixture', user, time: '2020-01-' + String(n).padStart(2, '0'), text, label, family });
const rows = [
  row(1, original, 'spam'), row(2, different), row(3, different), row(4, different),
  row(5, different), row(6, different), row(7, different),
  row(8, original, 'spam'), row(9, variant, 'spam'), row(10, variant, 'ham', 'b')
];
const result = replay(rows, model, profile);
assert.equal(result.correctionsPerArm, 1);
assert.equal(result.exactRepeats.baseline.positiveFlagged, 1);
assert.equal(result.distinctLater.transitions.wrongToReview, 1);
assert.equal(result.distinctLater.transitions.wrongToCorrect, 0);
assert.equal(result.coldStartRecipientRows.candidate.benignReview, 0);
assert.equal(result.distinctLater.familyBootstrap.intervalPP.missed, null);

// The split timestamp cannot teach either arm, including a tied observation. Earlier
// appearances in the final set only affect familiarity reporting.
const tied = rows.map(r => ({ ...r, label: 'ham' }));
tied[6] = row(8, original, 'spam');
tied[7] = row(8, variant, 'spam');
const noLeak = replay(tied, model, profile);
assert.equal(noLeak.warmRows, 6);
assert.equal(noLeak.correctionsPerArm, 0);
assert.equal(noLeak.allLater.candidate.review, 0);
assert.equal(noLeak.allLater.candidate.missed, 2);

console.log('Passed normalized-match, exact precedence, undo, recipient isolation, held-out tie and transition checks.');
