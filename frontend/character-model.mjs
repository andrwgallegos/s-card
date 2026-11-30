// Runs only on this device. The download contains trained weights and no messages.
const artifactURL = new URL('./public/character-model-v1.json', import.meta.url);
let modelPromise;

function validateArtifact(model) {
  if (model?.model_id !== 'sms-char-lr-v1' || model.format_version !== 1
      || !Number.isFinite(model.intercept) || !model.features
      || !['protect', 'catch'].every(id => model.profiles?.[id] > 0 && model.profiles[id] < 1)) {
    throw new Error('The character model could not be read. Try loading it again.');
  }
  const features = Object.entries(model.features);
  if (features.length !== 5000 || !features.every(([gram, pair]) =>
    gram.length >= 3 && gram.length <= 5 && Array.isArray(pair) && pair.length === 2
    && Number.isFinite(pair[0]) && pair[0] > 0 && Number.isFinite(pair[1]))) {
    throw new Error('The character weights are incomplete. Try loading them again.');
  }
  return model;
}

async function fetchModel() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch(artifactURL, {
      signal: controller.signal, credentials: 'omit', mode: 'same-origin'
    });
    if (!response.ok) throw new Error('The character model is unavailable. Try again.');
    return validateArtifact(await response.json());
  } finally {
    clearTimeout(timeout);
  }
}

export function loadCharacterModel() {
  if (!modelPromise) {
    modelPromise = fetchModel().catch(error => {
      modelPromise = undefined;
      throw error;
    });
  }
  return modelPromise;
}

export function scoreCharacterModel(text, model, profileId = 'protect') {
  if (!Object.hasOwn(model.profiles, profileId)) throw new Error('Choose a listed filter profile.');
  const threshold = model.profiles[profileId];
  const review = reason => ({ decision: 'review', reason, score: null, threshold, signals: [] });
  if (typeof text !== 'string' || !text.trim()) return review('Enter a message to compare.');
  if (text.length > 5000) return review('Use up to 5,000 characters for one comparison.');
  if (/^\p{Nd}+$/u.test(text.trim())) return review('A number alone gives too little context.');
  if (!/[A-Za-z]/.test(text)) return review('This reader needs recognizable English words.');

  const words = new Map();
  const contributors = new Map();
  for (const match of text.matchAll(/[A-Za-z0-9]+/g)) {
    const token = match[0].toLowerCase().replace(/[0-9]/g, '0');
    if (words.has(token)) continue;
    const word = { original: match[0], contribution: 0 };
    words.set(token, word);
    const padded = ' ' + token + ' ';
    const wordGrams = new Set();
    for (let size = 3; size <= 5; size++) {
      for (let offset = 0; offset + size <= padded.length; offset++) {
        const gram = padded.slice(offset, offset + size);
        if (wordGrams.has(gram) || !Object.hasOwn(model.features, gram)) continue;
        wordGrams.add(gram);
        if (!contributors.has(gram)) contributors.set(gram, []);
        contributors.get(gram).push(word);
      }
    }
  }
  if (contributors.size < 3) return review('Too few familiar character patterns to compare.');
  let squaredNorm = 0;
  let dot = 0;
  for (const [gram, owners] of contributors) {
    const [idf, weight] = model.features[gram];
    squaredNorm += idf * idf;
    dot += idf * weight;
    // A binary feature counts once. Share its influence across the words containing it.
    const share = idf * weight / owners.length;
    for (const word of owners) word.contribution += share;
  }
  const score = 1 / (1 + Math.exp(-(model.intercept + dot / Math.sqrt(squaredNorm))));
  const decision = score >= threshold ? 'spam' : 'ham';
  const direction = decision === 'spam' ? 1 : -1;
  const signals = [...words.values()]
    .filter(word => direction * word.contribution > 0 && word.original.length <= 32 && /[A-Za-z]/.test(word.original))
    .sort((a, b) => direction * (b.contribution - a.contribution))
    .slice(0, 3).map(word => word.original);
  return { decision, reason: '', score, threshold, signals };
}
