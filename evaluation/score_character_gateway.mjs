// Input is an in-memory array of research examples. Output contains aggregate counts only.
import fs from 'node:fs';
import { scoreCharacterModel } from '../frontend/character-model.mjs';

const model = JSON.parse(fs.readFileSync(new URL('../frontend/public/character-model-v1.json', import.meta.url)));
const messages = JSON.parse(fs.readFileSync(0, 'utf8'));
const profiles = {};
for (const [id, threshold] of Object.entries(model.profiles)) {
  const counts = { spam: 0, ham: 0, review: 0 };
  for (const text of messages) counts[scoreCharacterModel(text, model, id).decision]++;
  profiles[id] = { threshold, ...counts };
}
console.log(JSON.stringify({ model_id: model.model_id, profiles }));
