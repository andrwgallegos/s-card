// A bounded wording check on published delivery examples, separate from inbox replay.
import { readFileSync } from 'node:fs';
import { decide } from '../frontend/scorer.mjs';
import { signature, applyHint } from './feedback_replay.mjs';

const rows = readFileSync(process.argv[2], 'utf8').trim().split('\n').map(line => JSON.parse(line));
const model = JSON.parse(readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
const profile = model.profiles.find(item => item.profile_id === 'protect');
const earlier = rows.find(row => row.kind === 'imc-usps-earlier');
const later = rows.find(row => row.kind === 'imc-usps-later');
if (!earlier || !later || earlier.time >= later.time || earlier.text === later.text) {
  throw new Error('Expected distinct, dated reports in chronological order');
}
const corrected = new Map([[earlier.text, {label: 'spam', signature: signature(earlier.text)}]]);
const exact = Object.fromEntries([[earlier.text, 'spam']]);
const cases = rows.filter(row => row !== earlier).map(row => {
  const baseline = decide(row.text, profile, model, exact);
  return {kind: row.kind, date: row.time, reference: row.label, baseline: baseline.label,
    candidate: applyHint(baseline, row.text, corrected)};
});
console.log(JSON.stringify({earlierReportDate: earlier.time, cases}, null, 2));
