// Reads a JSON array over stdin and returns aggregate decisions only.
import fs from 'node:fs';
import { decide } from '../frontend/scorer.mjs';

const model = JSON.parse(fs.readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
const messages = JSON.parse(fs.readFileSync(0, 'utf8'));
const profiles = {};
for (const profile of model.profiles) {
  const counts = {spam: 0, ham: 0, review: 0};
  for (const message of messages) counts[decide(message, profile, model).label] += 1;
  profiles[profile.profile_id] = {threshold: profile.threshold, ...counts};
}
console.log(JSON.stringify(profiles));
