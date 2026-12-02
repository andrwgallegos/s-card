// Offline paired replay. The CLI writes aggregate counts, with no messages or recipient keys.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { decide } from '../frontend/scorer.mjs';

const MODEL = JSON.parse(readFileSync(new URL('../frontend/public/model.json', import.meta.url)));
const PROTECT = MODEL.profiles.find(profile => profile.profile_id === 'protect');
const WARMUP_FRACTION = 0.7;
const BUDGET = 3;
const DRAWS = 2000;
const SEED = 20261202;

// Keep word order. Distinguish an address, a number and a URL, but discard their values.
const PARTS = /(?<redaction><[a-z][a-z_]*>)|(?<email>[\w.+-]+@[\w.-]+\.[a-z]{2,})|(?<url>(?:https?:\/\/|www\.)[^\s]+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/[^\s]*)?)|(?<number>\p{N}+)|(?<word>\p{L}+)/gu;
export function signature(text) {
  if (!text || text.length > 5000) return null;
  const tokens = [];
  const words = new Set();
  let wordCount = 0;
  for (const match of text.normalize('NFKC').toLowerCase().matchAll(PARTS)) {
    const { word, email, url, redaction } = match.groups;
    if (redaction) {
      // Public sources can already have deleted the underlying personal information.
      // Keep an opaque marker typed by the publisher. Its name is not SMS wording.
      tokens.push(redaction);
    } else if (word) {
      tokens.push(word);
      words.add(word);
      wordCount++;
    } else {
      tokens.push(email ? '<email>' : url ? '<url>' : '<number>');
    }
  }
  return wordCount >= 6 && words.size >= 4 ? tokens.join(' ') : null;
}

// The index is derived exclusively from the same exact-text corrections as the baseline.
// Replacing or deleting an entry immediately removes its contribution. No fitted parameters.
export function applyHint(verdict, text, corrections) {
  if (verdict.overridden || verdict.label !== 'ham') return verdict.label;
  return matchesCorrection(text, corrections) ? 'review' : verdict.label;
}

function matchesCorrection(text, corrections) {
  const key = signature(text);
  return Boolean(key && [...corrections.values()].some(c => c.label === 'spam' && c.signature === key));
}

const OUTCOMES = [
  ['missed', 'positive', r => r.label === 'spam' && r.answer === 'ham'],
  ['falseAlarm', 'negative', r => r.label === 'ham' && r.answer === 'spam'],
  ['review', 'all', r => r.answer === 'review'],
  ['benignReview', 'negative', r => r.label === 'ham' && r.answer === 'review']
];
const pct = v => Number((100 * v).toFixed(4));
function generator(seed) {
  let s = seed >>> 0;
  return () => {
    s ^= s << 13; s ^= s >>> 17; s ^= s << 5;
    return (s >>> 0) / 4294967296;
  };
}
function pairedInterval(rows, group) {
  // Each cluster vector holds four paired numerator changes followed by four denominators.
  const groups = new Map();
  for (const r of rows) {
    let vector = groups.get(r[group]);
    if (!vector) groups.set(r[group], vector = Array(8).fill(0));
    OUTCOMES.forEach(([, den, event], k) => {
      vector[k] += Number(event({ label: r.label, answer: r.candidate })) -
        Number(event({ label: r.label, answer: r.baseline }));
      vector[4 + k] += Number(den === 'all' || (den === 'positive' ? r.label === 'spam' : r.label === 'ham'));
    });
  }
  const clusters = [...groups.values()];
  const distributions = OUTCOMES.map(() => []);
  const possible = OUTCOMES.map((_, i) => clusters.filter(c => c[4 + i]).length >= 2);
  const variesFromZero = OUTCOMES.map((_, i) => clusters.some(c => c[i] !== 0));
  if (possible.some((ok, i) => ok && variesFromZero[i])) {
    const rand = generator(SEED);
    for (let draw = 0; draw < DRAWS; draw++) {
      const sum = Array(8).fill(0);
      for (let j = 0; j < clusters.length; j++) {
        const v = clusters[Math.floor(rand() * clusters.length)];
        for (let i = 0; i < sum.length; i++) sum[i] += v[i];
      }
      for (let i = 0; i < OUTCOMES.length; i++) {
        if (possible[i] && variesFromZero[i] && sum[i + 4]) distributions[i].push(sum[i] / sum[i + 4]);
      }
    }
  }
  const intervals = {};
  OUTCOMES.forEach(([metric], i) => {
    const a = distributions[i].sort((x, y) => x - y);
    const quantile = p => pct(a[Math.floor((a.length - 1) * p)]);
    if (possible[i] && !variesFromZero[i]) intervals[metric] = [0, 0];
    else intervals[metric] = a.length ? [quantile(0.025), quantile(0.975)] : null;
  });
  return { clusters: clusters.length, intervalPP: intervals };
}

function summarize(rows, byRecipient = false) {
  const baseline = {}, candidate = {}, deltaPP = {};
  const positive = rows.filter(r => r.label === 'spam').length;
  const denominators = { all: rows.length, positive, negative: rows.length - positive };
  for (const [metric, den, event] of OUTCOMES) {
    const count = name => rows.reduce((n, r) => n + Number(event({ label: r.label, answer: r[name] })), 0);
    baseline[metric] = count('baseline');
    candidate[metric] = count('candidate');
    deltaPP[metric] = denominators[den] ? pct((candidate[metric] - baseline[metric]) / denominators[den]) : null;
  }
  for (const arm of [baseline, candidate]) {
    arm.positiveReview = arm.review - arm.benignReview;
    arm.positiveFlagged = positive - arm.missed - arm.positiveReview;
    arm.negativeAllowed = denominators.negative - arm.falseAlarm - arm.benignReview;
  }
  // A label can become an abstention without becoming a correct classification.
  const transitions = { wrongToCorrect: 0, correctToWrong: 0, wrongToReview: 0, correctToReview: 0,
    reviewToCorrect: 0, reviewToWrong: 0 };
  const state = (answer, label) => answer === 'review' ? 'review' : answer === label ? 'correct' : 'wrong';
  for (const r of rows) {
    const a = state(r.baseline, r.label), b = state(r.candidate, r.label);
    if (a !== b) transitions[a + 'To' + b[0].toUpperCase() + b.slice(1)]++;
  }
  const result = { denominators, recipients: new Set(rows.map(r => r.user)).size, baseline, candidate, deltaPP, transitions,
    familyBootstrap: pairedInterval(rows, 'family') };
  if (byRecipient) result.recipientBootstrap = pairedInterval(rows, 'user');
  return result;
}

function validate(row) {
  if (!row || !['ham', 'spam'].includes(row.label) ||
      !['cohort','user','time','text','family'].every(k => typeof row[k] === 'string' && row[k].length) ||
      !row.text.trim() || row.text.length > 5000 || !/^\d{4}-\d\d-\d\d(?:T\d\d:\d\d.*)?$/.test(row.time)) {
    throw Error('Invalid replay record or unsupported SMS length/time; inspect the source preparation.');
  }
}
function newRecipient() {
  return { corrections: new Map(), texts: new Set(), families: new Set(), warm: false };
}

export function replay(input, model = MODEL, profile = PROTECT, observeLater) {
  if (input.length < 2) throw Error('The cohort needs at least two observations.');
  for (const row of input) validate(row);
  const rows = [...input].sort((a,b) => a.time < b.time ? -1 : a.time > b.time ? 1 : 0);
  const cutoff = rows[Math.floor(rows.length * WARMUP_FRACTION)].time;
  const users = new Map(), warmFamilies = new Set(), outcomes = [];
  let warmRows = 0, correctionsApplied = 0, eligibleSignatures = 0;
  for (let from = 0; from < rows.length;) {
    let end = from + 1;
    while (end < rows.length && rows[end].time === rows[from].time) end++;
    const batch = rows.slice(from, end);
    const warm = rows[from].time < cutoff;
    const pending = [];
    for (const row of batch) {
      const { text, user, family, label } = row;
      let history = users.get(user);
      if (!history) users.set(user, history = newRecipient());
      const identity = row.exact || text;
      const corrected = history.corrections.get(identity);
      const overrides = corrected ? { [text]: corrected.label } : {};
      const verdict = decide(text, profile, model, overrides);
      const baseline = verdict.label;
      const candidate = applyHint(verdict, text, history.corrections);
      if (warm) {
        warmRows++;
        history.warm = true;
        if (label === 'spam' && baseline === 'ham' && !corrected) pending.push(row);
      } else {
        const outcome = { user, family, label, baseline, candidate, time: row.time,
          exactCorrection: Boolean(corrected),
          matchWithoutExactOverride: !corrected && matchesCorrection(text, history.corrections),
          repeat: history.texts.has(identity), familiar: history.families.has(family),
          globallyNew: !warmFamilies.has(family), cold: !history.warm };
        outcomes.push(outcome);
        // Optional local case inspection. The study CLI only serializes aggregates.
        if (observeLater) observeLater(row, outcome);
      }
    }
    // Release feedback only after every prediction at this source timestamp. A stable
    // source order breaks ties within the (limited) warmup correction budget.
    for (const row of pending) {
      const memory = users.get(row.user).corrections, id = row.exact || row.text;
      if (memory.size < BUDGET && !memory.has(id)) {
        const key = signature(row.text);
        memory.set(id, { label: 'spam', signature: key });
        if (key) eligibleSignatures++;
        correctionsApplied++;
      }
    }
    for (const row of batch) {
      const h = users.get(row.user);
      h.texts.add(row.exact || row.text); h.families.add(row.family);
      if (warm) warmFamilies.add(row.family);
    }
    from = end;
  }
  const distinct = outcomes.filter(r => !r.repeat);
  const countMatches = subset => {
    const matched = subset.filter(r => r.matchWithoutExactOverride);
    return { rows: matched.length, recipients: new Set(matched.map(r => r.user)).size,
      previouslyCalledLegitimate: matched.filter(r => r.baseline === 'ham').length };
  };
  return {
    rows: rows.length, recipients: users.size, timeCutoff: cutoff,
    warmRows, laterRows: outcomes.length, correctionsPerArm: correctionsApplied,
    recipientsWithACorrection: [...users.values()].filter(h => h.corrections.size).length,
    mechanism: { earlierCorrectionsWithEligibleSignatures: eligibleSignatures,
      laterRowsUsingAnExactCorrection: outcomes.filter(r => r.exactCorrection).length,
      laterMatchesWithNoExactOverride: countMatches(outcomes), distinctLaterMatches: countMatches(distinct) },
    allLater: summarize(outcomes, true), distinctLater: summarize(distinct, true),
    exactRepeats: summarize(outcomes.filter(r => r.repeat)),
    variantsFromFamiliarFamilies: summarize(distinct.filter(r => r.familiar)),
    firstInFamilyForRecipient: summarize(distinct.filter(r => !r.familiar)),
    familiesAbsentFromAllWarmup: summarize(outcomes.filter(r => r.globallyNew)),
    coldStartRecipientRows: summarize(outcomes.filter(r => r.cold))
  };
}

export function study(rows) {
  const groups = new Map();
  for (const row of rows) {
    validate(row);
    if (!groups.has(row.cohort)) groups.set(row.cohort, []);
    groups.get(row.cohort).push(row);
  }
  return { baseline: '24d6070e58ed1e73b6fbabaf7911c91720d5947a', profile: PROTECT.profile_id,
    threshold: PROTECT.threshold, warmupFraction: WARMUP_FRACTION, maximumCorrectionsPerRecipient: BUDGET,
    bootstrap: { draws: DRAWS, seed: SEED, confidence: 0.95, units: 'candidate minus baseline, percentage points' },
    cohorts: Object.fromEntries([...groups].map(([name, records]) => [name, replay(records)])) };
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv.length !== 3) throw Error('Usage: node evaluation/feedback_replay.mjs /outside/repo/events.ndjson');
  const lines = readFileSync(process.argv[2], 'utf8').trim().split('\n');
  console.log(JSON.stringify(study(lines.map(line => JSON.parse(line))), null, 2));
}
