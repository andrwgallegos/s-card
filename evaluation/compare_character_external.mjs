// Score a fixed, in-memory message array with both exported character readers.
// Print aggregates only. Used by the fixed gateway and ExAIS holdout evaluations.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { scoreCharacterModel } from '../frontend/character-model.mjs';
import { scoreStudyCharacter } from '../frontend/study-character.mjs';

function artifact(path) {
  const bytes = readFileSync(path);
  return { model: JSON.parse(bytes), sha256: createHash('sha256').update(bytes).digest('hex') };
}

function counts() {
  return { spam: 0, ham: 0, review: 0 };
}

const incumbent = artifact(new URL('../frontend/public/character-model-v1.json', import.meta.url));
const candidate = artifact(new URL('../ml/candidates/character-transfer-v2.json', import.meta.url));
const texts = JSON.parse(readFileSync(0, 'utf8'));
const profiles = {};
for (const id of ['protect', 'catch']) {
  const current = counts();
  const study = counts();
  const paired = { spam: counts(), ham: counts(), review: counts() };
  for (const text of texts) {
    const before = scoreCharacterModel(text, incumbent.model, id).decision;
    const after = scoreStudyCharacter(text, candidate.model, id).decision;
    if (!Object.hasOwn(current, before) || !Object.hasOwn(study, after)) {
      throw new Error('Unknown decision in browser comparison');
    }
    current[before]++;
    study[after]++;
    paired[before][after]++;
  }
  profiles[id] = {
    incumbent: { threshold: incumbent.model.profiles[id], ...current },
    candidate: { threshold: candidate.model.profiles[id], ...study },
    incumbent_to_candidate: paired
  };
}

console.log(JSON.stringify({
  incumbent: { model_id: incumbent.model.model_id, sha256: incumbent.sha256 },
  candidate: { model_id: candidate.model.model_id, sha256: candidate.sha256 },
  profiles
}));
