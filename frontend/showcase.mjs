import {mountVisitor} from './visitor.mjs?v=11';

function make(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function anchor([label, href], cls) {
  const a = make('a', label, cls);
  a.href = href;
  return a;
}

function disclosure(title, ...content) {
  const detail = make('details', undefined, 'ex-disclosure');
  detail.append(make('summary', title), ...content);
  return detail;
}

async function renderComparison(section) {
  section.replaceChildren();
  const header = make('div');
  header.append(make('h3', 'The historical test'));
  const status = make('p', 'Loading the recorded browser comparison…');
  status.setAttribute('role', 'status');
  section.append(header, status);
  const url = '/public/character-evaluation-v1.json';
  try {
    const response = await fetch(url, {signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error('Evaluation unavailable');
    const record = await response.json();
    const {spam, ham} = record.test;
    const {word, character} = record.profiles.protect;
    const valid = (n, limit) => Number.isSafeInteger(n) && n >= 0 && n <= limit;
    if (record.model_id !== 'sms-char-lr-v1' || !Number.isSafeInteger(spam) || spam < 1 ||
        !Number.isSafeInteger(ham) || ham < 1 || !valid(character.legitimate_review, ham - character.legitimate_flagged) ||
        ![word, character].every(r => valid(r.spam_flagged, spam) && valid(r.legitimate_flagged, ham))) {
      throw new Error('Unexpected evaluation record');
    }
    header.append(make('p', 'Both browser readers used the “Protect important messages” preference on the same held-out set of ' + spam + ' spam and ' + ham + ' legitimate messages.'));
    const table = make('table');
    table.setAttribute('aria-label', 'Browser readings on historical messages');
    const head = table.createTHead().insertRow();
    for (const label of ['Browser reader', 'Spam flagged', 'False alarms']) {
      const cell = make('th', label);
      cell.scope = 'col';
      head.append(cell);
    }
    const body = table.createTBody();
    for (const [name, counts] of [['Word', word], ['Character', character]]) {
      const row = body.insertRow();
      const label = make('th', name);
      label.scope = 'row';
      row.append(label, make('td', counts.spam_flagged + ' of ' + spam), make('td', counts.legitimate_flagged + ' of ' + ham));
    }
    status.remove();
    const reviews = character.legitimate_review;
    section.append(table, make('p', 'The character reader also sent ' + reviews + ' legitimate ' + (reviews === 1 ? 'message' : 'messages') + ' for review.'));
  } catch {
    status.textContent = 'The browser comparison could not load.';
    const retry = make('button', 'Retry comparison', 'secondary');
    retry.type = 'button';
    retry.addEventListener('click', () => renderComparison(section));
    status.append(' ', retry);
  }
  const gateway = make('p', undefined, 'ex-gateway');
  gateway.append(make('strong', '2022–23 phishing sample. '),
    'Of 1,024 known phishing messages, the word reader flagged 531 with “Protect important messages” and 945 with “Catch more spam.” The character reader flagged 948 at either setting. This sample contained no legitimate messages, so it cannot measure false alarms.');
  section.append(gateway);
}

let releaseResults;
function loadReleases() {
  if (releaseResults) return releaseResults;
  releaseResults = fetch('/public/spark-results.json', {signal: AbortSignal.timeout(10000)})
    .then(async response => {
      if (!response.ok) throw new Error('Recorded results unavailable.');
      const run = await response.json();
      // The surrounding copy describes these two frozen November 2026 runs.
      if (run.run_id !== 'showcase-local-v2' || run.baseline?.run_id !== '20261115T023204Z') {
        throw new Error('Recorded release mismatch.');
      }
      return [run.baseline.default_metrics, run.default_metrics].map(fit => {
        if (![fit?.tp, fit?.fp, fit?.tn, fit?.fn].every(n => Number.isSafeInteger(n) && n >= 0)
            || fit.tp + fit.fn !== 128 || fit.fp + fit.tn !== 904) {
          throw new Error('Incompatible historical test split.');
        }
        return fit;
      });
    }).catch(error => {
      releaseResults = undefined;
      throw error;
    });
  return releaseResults;
}

async function renderProgress(container) {
  const status = make('p', 'Loading the Spark test results…');
  status.setAttribute('role', 'status');
  container.replaceChildren(status);
  try {
    const fits = await loadReleases();
    const table = make('table');
    table.setAttribute('aria-label', 'Two Spark versions on the same test messages');
    const head = table.createTHead().insertRow();
    for (const title of ['Spark version', 'Spam caught', 'False alarms']) {
      const cell = make('th', title);
      cell.scope = 'col';
      head.append(cell);
    }
    const body = table.createTBody();
    for (const [i, fit] of fits.entries()) {
      const row = body.insertRow();
      const label = make('th', i === 0 ? 'Earlier version' : 'Showcase version');
      label.scope = 'row';
      row.append(label, make('td', fit.tp + ' of ' + (fit.tp + fit.fn)), make('td', fit.fp + ' of ' + (fit.tn + fit.fp)));
    }
    container.replaceChildren(table);
  } catch {
    status.textContent = 'The saved Spark results could not load.';
    const retry = make('button', 'Retry test results', 'secondary');
    retry.type = 'button';
    retry.addEventListener('click', () => renderProgress(container));
    container.append(retry);
  }
}

function onFirstOpen(details, render) {
  details.addEventListener('toggle', function opened() {
    if (!details.open) return;
    details.removeEventListener('toggle', opened);
    render();
  });
}

function mountEvidence(sheet) {
  const source = make('section', undefined, 'ex-source-trail');
  const sourceLink = anchor(['Run ringtone demo', '#explorer/ringtones'], 'ex-action');
  source.setAttribute('aria-label', 'Public dataset demo');
  source.append(sourceLink, make('p', 'Follow a public ringtone offer to its source and see how Spark classified it.'));
  const reference = make('section', undefined, 'ex-reference');
  const model = disclosure('What do the two models read?',
    make('p', 'The first model weighs words it learned from labeled texts. “Get a second opinion” also checks groups of three to five letters and digits. A variation in spelling can change one reading more than the other.'));
  const agreement = disclosure('When the readers disagree',
    make('p', 'The two models disagree on “Your order is ready for pickup.” The word model reads it as legitimate. The character model flags it. S-Card asks for a closer look.'),
    anchor(['Compare a pickup notice', '#presentation/decision/pickup']),
    make('p', 'With the protective setting, the combined reading sent 19 of 1,032 historical test messages to review. It made 13 mistakes on the 1,013 it labeled. The word reader alone made 22 mistakes on 1,030 labeled messages.'),
    make('p', 'In a later sample of 1,024 known phishing texts, the same combined check flagged 525, sent 430 to review and labeled 69 as legitimate.'));
  const privacy = disclosure('Where does my text go?',
    make('p', 'Your browser checks the text on this page. Clear it or leave the visitor demo to erase the message and its result. In the recorded prize-offer check, zero network requests contained the sample text.'),
    make('p', 'Public example searches send the search topic to the server. The ringtone demo uses a prepared public topic. In the personal checker you can choose to save a text or correct its label on your own device.'));
  const browserRecord = make('div', undefined, 'ex-comparison');
  const browserResults = disclosure('Compare the test results', browserRecord);
  onFirstOpen(browserResults, () => renderComparison(browserRecord));
  const sparkRecord = make('div', undefined, 'ex-spark-record');
  const progress = disclosure('How did the Spark model change?',
    make('p', 'Both releases used a cutoff of 0.5 on the same 128 spam and 904 legitimate texts. A false alarm is an ordinary text the model flagged.'),
    sparkRecord, make('p', 'On a later set of 1,024 known phishing texts, the showcase version flagged 353. The kinds of texts in a test affect its results.'),
    anchor(['Try the Spark model', '#spark']));
  onFirstOpen(progress, () => renderProgress(sparkRecord));
  reference.append(make('h2', 'About this demo'), model, agreement, privacy, browserResults, progress);
  sheet.append(source, reference);
  return {models: model, sources: source, privacy, progress};
}

const mounted = new WeakMap();

export function mountShowcase(root, getModel) {
  if (mounted.has(root)) return mounted.get(root);
  let station, sections, stopVisitor, focusButton, current;
  function setFocus(active) {
    document.body.classList.toggle('scard-focus-view', active);
    if (!focusButton) return;
    focusButton.setAttribute('aria-pressed', String(active));
    focusButton.textContent = active ? 'Exit focus view' : 'Focus view';
    if (active) root.scrollIntoView({block: 'start'});
  }
  function startVisitor(pickup = false) {
    stopVisitor?.();
    station.replaceChildren();
    stopVisitor = mountVisitor(station, getModel, pickup);
  }
  function build(pickup) {
    const header = make('div', undefined, 'ex-heading');
    const controls = make('div', undefined, 'ex-tools');
    focusButton = make('button', 'Focus view', 'ex-focus');
    focusButton.type = 'button';
    focusButton.setAttribute('aria-pressed', 'false');
    focusButton.addEventListener('click', () => setFocus(!document.body.classList.contains('scard-focus-view')));
    controls.append(anchor(['Presenter notes', '#presentation/team'], 'ex-team'), focusButton);
    const title = make('h1', 'Demonstration');
    title.id = 'showcase-title';
    title.tabIndex = -1;
    header.append(title, controls);
    const sheet = make('div', undefined, 'ex-topic');
    sheet.id = 'ex-current-topic';
    station = make('div');
    root.replaceChildren(header, sheet);
    if (document.activeElement === document.getElementById('main')) title.focus({preventScroll: true});
    sections = mountEvidence(sheet);
    sections.sources.before(station);
    startVisitor(pickup);
  }
  function showTopic(slug = '') {
    if (slug === current && station) return;
    const pickup = slug === 'decision/pickup';
    if (!station) build(pickup);
    else if (pickup || slug === '' || slug === 'decision') startVisitor(pickup);
    const target = sections[slug];
    if (Object.hasOwn(sections, slug)) {
      if (target.tagName === 'DETAILS') target.open = true;
      const focus = target.querySelector('summary, a') || target;
      focus.focus({preventScroll: true});
      focus.scrollIntoView({block: 'start'});
    } else if (pickup || slug === 'decision' || current !== undefined) {
      const title = root.querySelector('h1');
      title.focus({preventScroll: true});
      root.scrollIntoView({block: 'start'});
    }
    current = slug;
  }
  root.addEventListener('click', event => {
    const pickupLink = event.target.closest('a[href="#presentation/decision/pickup"]');
    if (pickupLink && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey &&
        event.button === 0 && location.hash === pickupLink.hash) {
      event.preventDefault();
      current = undefined;
      showTopic('decision/pickup');
    }
  });
  showTopic.exitFocus = () => setFocus(false);
  showTopic.leave = () => {
    if (!station) return;
    setFocus(false);
    stopVisitor?.();
    stopVisitor = station = sections = focusButton = current = undefined;
    root.replaceChildren();
  };
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !document.querySelector('dialog[open]') && document.body.classList.contains('scard-focus-view')) {
      setFocus(false);
      focusButton.focus();
    }
  });
  window.addEventListener('pagehide', showTopic.leave);
  window.addEventListener('pageshow', event => {
    if (event.persisted && !root.closest('[hidden]') && !station) showTopic(location.hash.slice('#presentation/'.length));
  });
  mounted.set(root, showTopic);
  return showTopic;
}
