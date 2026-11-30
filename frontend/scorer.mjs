// Portable inference shared by the browser and Node parity checks.
export function tokenize(text) {
  // Match Python's Unicode word boundaries while accepting ASCII feature tokens.
  return [...text.toLowerCase().matchAll(/(?<![\p{L}\p{N}_])[a-z0-9_]{2,}(?![\p{L}\p{N}_])/gu)].map(m => m[0]);
}

export function scoreMessage(text, model) {
  const counts = new Map();
  for (const token of tokenize(text)) {
    if (Object.hasOwn(model.features, token)) counts.set(token, (counts.get(token) || 0) + 1);
  }
  let norm2 = 0, dot = 0;
  const signals = [];
  for (const [token, count] of counts) {
    const [idf, weight] = model.features[token];
    const tfidf = count * idf;
    norm2 += tfidf * tfidf;
    dot += tfidf * weight;
    signals.push({ token, contribution: tfidf * weight });
  }
  const norm = Math.sqrt(norm2);
  const logit = model.intercept + (norm ? dot / norm : 0);
  const score = logit >= 0 ? 1 / (1 + Math.exp(-logit)) : Math.exp(logit) / (1 + Math.exp(logit));
  signals.sort((a, b) => b.contribution - a.contribution);
  return { score, knownTokens: counts.size,
    signals: signals.filter(s => s.contribution > 0).slice(0, 4),
    legitimateSignals: signals.filter(s => s.contribution < 0).reverse().slice(0, 4) };
}

export function decide(text, profile, model, overrides = {}) {
  const result = scoreMessage(text, model);
  const correction = Object.hasOwn(overrides, text) ? overrides[text] : undefined;
  const modelLabel = result.score >= profile.threshold ? 'spam' : 'ham';
  const serviceNotice = modelLabel === 'ham' && !/\p{Nd}/u.test(text)
    && !/(https?:\/\/|www\.|\.(com|co\.uk|net|org)\b)/i.test(text)
    && /\b(customer service|account|billing|security|payroll)\b/i.test(text)
    && /\b(announcement|notice|alert|notification|suspended|on hold)\b/i.test(text);
  let review = '';
  if (/^\p{Nd}+$/u.test(text.trim())) review = 'digits';
  else if (!result.knownTokens) review = 'unknown';
  else if (serviceNotice) review = 'service';
  return { ...result, review, modelLabel, label: correction || (review ? 'review' : modelLabel),
    reason: correction ? 'Your local correction' : 'Public SMS model', overridden: Boolean(correction) };
}

// The comparison uses the two fitted models. An exact-text correction remains
// the user's decision and must never be presented as either model's opinion.
export function compareReadings(wordResult, characterResult) {
  const word = wordResult?.review ? 'review' : wordResult?.modelLabel;
  const character = characterResult?.decision;
  if (!['spam', 'ham'].includes(word) || !['spam', 'ham'].includes(character)) {
    return {decision: 'review', basis: 'insufficient',
      explanation: 'At least one reader needs more context. Check the sender and the conversation.'};
  }
  if (word !== character) {
    return {decision: 'review', basis: 'disagreement',
      explanation: 'The readers disagree. Check the sender through a contact method you already know.'};
  }
  return {decision: word, basis: 'agreement',
    explanation: word === 'spam' ? 'Both readers flagged the wording as likely spam.'
      : 'Both readers lean legitimate. If the request was unexpected, verify it using a contact you already know.'};
}

// Browsers cache a failed module import. Request a fresh module URL on retry
// while allowing its trained weights to keep their own independent cache.
let characterModule;
let characterAttempts = 0;
export function loadCharacterReader() {
  if (!characterModule) {
    const attempt = characterAttempts++;
    const url = attempt ? './character-model.mjs?retry=' + attempt : './character-model.mjs';
    characterModule = import(url).catch(error => {
      characterModule = undefined;
      throw error;
    });
  }
  return characterModule;
}
