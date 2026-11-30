// Inference for the exported Spark fit. Word counts, binary character triples and
// eight numeric features follow processing/spark_lakehouse.py at threshold 0.5.
const words = /(?<![\p{L}\p{Nl}\p{M}\p{Nd}\p{Pc}\u200c\u200d])[a-z0-9_]{2,}(?![\p{L}\p{Nl}\p{M}\p{Nd}\p{Pc}\u200c\u200d])/gu;
const urlPattern = /(https?:\/\/|www\.|\.(com|co\.uk|net|org)\b)/i;
const serviceTerm = /\b(customer service|account|billing|security|payroll)\b/i;
const noticeTerm = /\b(announcement|notice|alert|notification|suspended|on hold)\b/i;

export function scoreSpark(message, model) {
  if (model.format !== 'scard-spark-lr-v2') throw new Error('Unsupported Spark model.');
  const text = message.trim();
  if (!text) throw new Error('Enter a message before running the Spark model.');
  const lower = text.toLowerCase();
  let logit = model.intercept;
  for (const [token] of lower.matchAll(words)) {
    if (Object.hasOwn(model.words, token)) logit += model.words[token];
  }
  const chars = Array.from(lower);
  const triples = new Set();
  for (let i = 2; i < chars.length; i++) {
    triples.add(chars[i - 2] + ' ' + chars[i - 1] + ' ' + chars[i]);
  }
  for (const triple of triples) {
    if (Object.hasOwn(model.triples, triple)) logit += model.triples[triple];
  }
  const length = Array.from(text).length;
  const letters = text.match(/[A-Za-z]/g)?.length || 0;
  const hasUrl = urlPattern.test(text);
  const numeric = {
    char_count: length,
    word_count: text.split(/[ \t\r\n\v\f]+/).length,
    digit_ratio: (text.match(/[0-9]/g)?.length || 0) / length,
    upper_ratio: (text.match(/[A-Z]/g)?.length || 0) / Math.max(1, letters),
    exclamation_count: text.match(/!/g)?.length || 0,
    has_url: Number(hasUrl),
    has_long_number: Number(/[0-9]{5,}/.test(text)),
    has_currency: Number(/[£$€]/.test(text))
  };
  for (const [feature, value] of Object.entries(numeric)) logit += model.numeric[feature] * value;
  const score = 1 / (1 + Math.exp(-logit));
  const modelLabel = score >= model.threshold ? 'spam' : 'ham';
  let reviewReason = '';
  if (/^\p{Nd}+$/u.test(text)) reviewReason = 'numeric';
  else if (modelLabel === 'ham' && !hasUrl && !/\p{Nd}/u.test(text)
    && serviceTerm.test(text) && noticeTerm.test(text)) reviewReason = 'service';
  return {score, modelLabel, decision: reviewReason ? 'review' : modelLabel, reviewReason};
}

let modelPromise;

export function loadSparkModel() {
  if (!modelPromise) {
    modelPromise = fetch('/public/spark-model.json', {signal: AbortSignal.timeout(12000)})
      .then(async response => {
        if (!response.ok) throw new Error('Spark model unavailable');
        const model = await response.json();
        if (model.format !== 'scard-spark-lr-v2' || !model.run_id) throw new Error('Invalid Spark export');
        return model;
      })
      .catch(error => { modelPromise = undefined; throw error; });
  }
  return modelPromise;
}
