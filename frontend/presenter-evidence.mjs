// Read the same public release artifacts as the poster. The team room supplies its own private notes.
const format = value => value.toLocaleString('en-US');
const count = value => Number.isSafeInteger(value) && value >= 0;

function requireRecord(condition) {
  if (!condition) throw new Error('Incomplete evidence record');
}

function spark(record) {
  const {tp, fp, fn, tn} = record.default_metrics;
  requireRecord([tp, fp, fn, tn].every(count) && tp + fn > 0 && fp + tn > 0 &&
    tp + fp + fn + tn === record.split_sizes.test && record.run_id);
  return {
    headline: format(tp) + ' of ' + format(tp + fn) + ' spam texts caught',
    meaning: 'Spark missed ' + format(fn) + ' spam texts and flagged ' + format(fp) + ' of ' +
      format(fp + tn) + ' ordinary texts. These are the historical test results at the default 0.50 cutoff.',
    caption: 'Held-out UCI messages, before the human-review rules',
    columns: ['Actual label', 'Flagged spam', 'Read as ordinary'],
    rows: [['Spam', tp, fn], ['Ordinary', fp, tn]],
    context: 'Read across each row. A missed spam text is in the top-right cell. A false alarm is in the bottom-left cell. The private word checker uses a separate model.',
    source: 'Spark run ' + record.run_id
  };
}

function later(record) {
  const results = record.spark_at_0_5_with_review;
  const review = results.review ?? 0;
  requireRecord([results.spam, results.ham, review, record.sample_n].every(count) &&
    record.sample_n > 0 && results.spam + results.ham + review === record.sample_n &&
    Array.isArray(record.observed_years_utc) && record.observed_years_utc.length === 2);
  return {
    headline: format(results.spam) + ' of ' + format(record.sample_n) + ' phishing texts flagged',
    meaning: 'Every message in this ' + record.observed_years_utc.join('–') +
      ' public gateway sample was known phishing. It shows what Spark missed on newer wording. An ordinary-text false-alarm rate would require ordinary texts.',
    caption: 'Spark decisions on known phishing at the 0.50 cutoff',
    columns: ['Decision', 'Messages'],
    rows: [['Flagged spam', results.spam], ['Read as ordinary', results.ham], ['Sent for review', review]],
    context: 'The sample was selected by a hash of unique wording, with no language filter. The results apply to these sampled messages.',
    source: 'Public gateway holdout'
  };
}

function corpus(record) {
  const {train, validation, test} = record.split_counts;
  requireRecord([train, validation, test, record.clean_rows, record.raw_rows, record.duplicate_rows].every(count) &&
    train + validation + test === record.clean_rows && typeof record.dataset === 'string');
  return {
    headline: format(record.clean_rows) + ' unique messages',
    meaning: 'The release removed ' + format(record.duplicate_rows) + ' duplicates from ' + format(record.raw_rows) +
      ' source rows. Training, choosing settings and the final test each used a separate group.',
    caption: 'Where the cleaned messages went',
    columns: ['Use', 'Messages'],
    rows: [['Learn model weights', train], ['Choose operating settings', validation], ['Evaluate the frozen model', test]],
    context: 'The 2011 collection contains historical English SMS. Searching its examples cannot tell us how common a scam is today.',
    source: record.dataset + ' release manifest'
  };
}

function cases(record) {
  const outcomes = record.cases;
  requireRecord(Array.isArray(outcomes) && outcomes.length > 0 && count(record.cases_passed) && record.cases_passed <= outcomes.length);
  const rows = outcomes.map(result => {
    requireRecord(typeof result.case === 'string');
    let observation;
    if (typeof result.message_seen_in_request === 'boolean') {
      observation = result.verdict + ', ' + result.displayed_reasons + ' visible reasons. Message text ' +
        (result.message_seen_in_request ? 'appeared' : 'did not appear') + ' in the recorded requests.';
    } else if (result.comparison && count(result.row)) {
      observation = 'Row ' + result.row + '. ' + result.comparison + '.';
    } else if (count(result.citations)) {
      observation = result.verdict + ', ' + result.citations + ' citations.';
    } else if (result.decision && result.raw) {
      observation = result.decision + '. Raw model reading: ' + result.raw + '.';
    } else if (count(result.injected_status) && typeof result.quote_preserved === 'boolean' && result.retry) {
      observation = 'Simulated HTTP ' + result.injected_status + '. Quotation ' +
        (result.quote_preserved ? 'remained available' : 'was lost') + '. Retry ' + result.retry + '.';
    }
    requireRecord(typeof observation === 'string');
    return [result.case, observation];
  });
  return {
    headline: format(record.cases_passed) + ' of ' + format(rows.length) + ' scenarios passed',
    meaning: 'The browser run followed a private text, a public citation, an unsupported question, two ambiguous texts and a failed lookup.',
    caption: 'Observed in one automated browser session',
    columns: ['Scenario', 'What the browser showed'],
    rows,
    context: 'For the two ambiguous texts the raw number is a spam score. A review decision sends the judgment back to the user. The private-text check recorded the network requests in this session.',
    source: 'Recorded Sprint 5 browser workflow'
  };
}

function readers(record) {
  const models = record.splits.test.protect;
  const rows = [['Words', models.word], ['Characters', models.character], ['Combined', models.combined]];
  for (const [, model] of rows) {
    const t = model.totals;
    requireRecord([t.messages, t.review, t.resolved, t.wrong_among_resolved].every(count) &&
      t.messages === t.review + t.resolved && t.wrong_among_resolved <= t.resolved &&
      t.messages === models.word.totals.messages);
  }
  const t = models.combined.totals;
  const words = models.word, chars = models.character;
  requireRecord([words.spam.spam, words.spam.ham, words.spam.review, words.ham.spam, words.ham.ham, words.ham.review,
    chars.spam.spam, chars.ham.spam].every(count));
  const actualSpam = words.spam.spam + words.spam.ham + words.spam.review;
  const actualOrdinary = words.ham.spam + words.ham.ham + words.ham.review;
  return {
    headline: format(t.review) + ' of ' + format(t.messages) + ' sent for review',
    meaning: 'When both browser readers were used with “Protect important messages,” they returned a decision for ' +
      format(t.resolved) + ' texts. Of those decisions, ' + format(t.wrong_among_resolved) + ' were wrong.',
    caption: 'Same held-out texts, same protective setting',
    columns: ['Reader', 'For review', 'Wrong / decided'],
    rows: rows.map(([name, m]) => [name, m.totals.review, format(m.totals.wrong_among_resolved) + ' / ' + format(m.totals.resolved)]),
    context: 'Of ' + format(actualSpam) + ' spam texts, the word reader flagged ' + format(words.spam.spam) +
      ' and the character reader flagged ' + format(chars.spam.spam) + '. Of ' + format(actualOrdinary) +
      ' ordinary texts, they flagged ' + format(words.ham.spam) + ' and ' + format(chars.ham.spam) +
      ', respectively. A review counts separately from correct and incorrect decisions.',
    source: 'Browser reader agreement evaluation'
  };
}

function transfer(record) {
  const {spam, ham} = record.by_original_label;
  requireRecord(record.incumbent.model_id === 'sms-char-lr-v1' && record.candidate.model_id === 'sms-char-transfer-v2' &&
    [spam, ham].every(group => count(group.n) && group.n > 0) && spam.n + ham.n === record.sample_n);
  for (const group of [spam, ham]) {
    for (const variant of ['incumbent', 'candidate']) {
      const result = group.profiles.protect[variant];
      requireRecord([result.spam, result.ham, result.review].every(count) && result.spam + result.ham + result.review === group.n);
    }
  }
  const flagged = spam.profiles.protect;
  const alarms = ham.profiles.protect;
  return {
    headline: format(flagged.candidate.spam) + ' of ' + format(spam.n) + ' spam texts caught by the candidate',
    meaning: 'The current character reader caught ' + format(flagged.incumbent.spam) + '. Of ' + format(ham.n) +
      ' ordinary texts, the current reader flagged ' + format(alarms.incumbent.spam) + ' and the candidate flagged ' +
      format(alarms.candidate.spam) + '. We kept the current reader as the optional second opinion.',
    caption: 'Both character models on the same messages, using “Protect important messages”',
    columns: ['Reader', 'Caught spam', 'False alarms'],
    rows: [['Current second opinion', flagged.incumbent.spam, alarms.incumbent.spam],
      ['Offline candidate', flagged.candidate.spam, alarms.candidate.spam]],
    context: 'The ExAIS collection covers 20 contributors in one Nigerian university community from 2010 to 2016. Both totals include messages sent for review. A wider test would need more communities and more recent ordinary texts.',
    source: 'ExAIS SMS comparison'
  };
}

// The keys also identify direct links from the role guides and question bank.
const exhibits = [
  {key: 'spark', title: 'Historical spam detection', url: '/public/spark-results.json', read: spark,
    inspect: 'Show the four test counts'},
  {key: 'later', title: 'Newer phishing messages', url: '/public/gateway-holdout.json', read: later,
    inspect: 'Show the three outcomes'},
  {key: 'corpus', title: 'Training data', url: '/public/release/manifest.json', read: corpus,
    inspect: 'Show the data split'},
  {key: 'cases', title: 'What happened in the demo', url: '/public/release/browser-run.json', read: cases,
    inspect: 'Show the six scenarios'},
  {key: 'readers', title: 'When the browser asks for review', url: '/public/agreement-evaluation-v1.json', read: readers,
    inspect: 'Compare the three readings'},
  {key: 'training', title: 'Why we kept the current second opinion', url: '/public/release/character-transfer-exais-v2.json',
    read: transfer, inspect: 'Compare current and candidate results', download: 'Download the recorded test (JSON)'}
];

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function resultTable(data) {
  const table = element('table');
  table.createCaption().textContent = data.caption;
  const header = table.createTHead().insertRow();
  for (const name of data.columns) {
    const th = element('th', name);
    th.scope = 'col';
    header.append(th);
  }
  const body = table.createTBody();
  for (const values of data.rows) {
    const tr = body.insertRow();
    const label = element('th', values[0]);
    label.scope = 'row';
    tr.append(label);
    for (const value of values.slice(1)) tr.insertCell().textContent = typeof value === 'number' ? format(value) : value;
  }
  return table;
}

function mountResult(list, exhibit) {
  const item = element('article', undefined, 'pr-proof');
  item.id = 'pr-proof-' + exhibit.key;
  item.tabIndex = -1;
  const title = element('h3', exhibit.title);
  const headline = element('p', 'Loading recorded result…', 'pr-proof-number');
  const meaning = element('p', undefined, 'pr-proof-meaning');
  const details = element('details');
  const summary = element('summary', exhibit.inspect);
  const record = element('div', undefined, 'pr-proof-record');
  details.append(summary, record);
  details.hidden = true;
  const retry = element('button', 'Retry evidence', 'pr-secondary');
  retry.type = 'button';
  retry.hidden = true;
  item.append(title, headline, meaning, retry, details);
  list.append(item);
  async function load() {
    retry.disabled = true;
    const recovering = !retry.hidden;
    headline.textContent = 'Loading recorded result…';
    item.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(exhibit.url, {signal: AbortSignal.timeout(10000)});
      if (!response.ok) throw new Error('Evidence unavailable');
      const data = exhibit.read(await response.json());
      record.replaceChildren(resultTable(data), element('p', data.context), element('p', data.source, 'pr-proof-source'));
      if (exhibit.download) {
        const file = element('a', exhibit.download, 'pr-source');
        file.href = exhibit.url;
        file.download = '';
        record.append(file);
      }
      headline.textContent = data.headline;
      meaning.textContent = data.meaning;
      details.hidden = false;
      retry.hidden = true;
      if (recovering && (document.activeElement === retry || document.activeElement === document.body)) summary.focus({preventScroll: true});
    } catch {
      headline.textContent = 'This result could not be loaded.';
      meaning.textContent = 'Check the connection and retry this result.';
      retry.hidden = false;
    } finally {
      retry.disabled = false;
      item.setAttribute('aria-busy', 'false');
    }
  }
  retry.addEventListener('click', load);
  return load();
}

export function mountPresenterEvidence(parent) {
  const list = element('div', undefined, 'pr-proof-list');
  parent.append(list);
  const loads = exhibits.map(exhibit => mountResult(list, exhibit));
  Promise.all(loads).then(() => parent.dispatchEvent(new Event('presenter-evidence-ready', {bubbles: true})));
  return list;
}
