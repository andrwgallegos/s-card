import { compareReadings, decide, loadCharacterReader } from './scorer.mjs?v=5';
import { wordEvidence } from './word-evidence.mjs';
import * as store from './store.mjs';
import { initExplorer } from './explorer.mjs?v=10';

const $ = id => document.getElementById(id);
const examples = [
  'Congratulations! You have won a FREE cash prize. Call now to claim your reward!',
  'Can we meet at the library after class? I will be there at 3.',
  'Your verification code is 482901. Do not share this code with anyone.'
];
const queryHelp = {
  distribution: 'Count the messages used to teach the model, choose its settings, and test it.',
  metrics: 'Compare how much spam each setting caught and how many ordinary texts it flagged.',
  false_positives: 'Read ordinary test messages that the protective setting flagged as spam.',
  model_registry: 'Look up the checker’s training data, model version and file fingerprint.'
};
let model, selected, latest;
let editUndo, deletedItem;
let profiles = [], corrections = Object.create(null), saved = [];
let storageReady = false, preferencesAvailable = true, initializing = true;

function status(message, error = false) {
  $('status').textContent = message;
  $('status').classList.toggle('error', error);
}
function modelStatus(message, state = '') {
  $('model-status-text').textContent = message;
  $('model-status').className = 'model-status' + (state ? ' ' + state : '');
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function updateCount() {
  const n = $('message').value.length;
  $('char-count').textContent = n.toLocaleString() + ' / 5,000';
  $('clear-message').hidden = n === 0;
  $('char-count').classList.toggle('at-limit', n >= 5000);
  for (const button of document.querySelectorAll('[data-example]')) {
    const matches = $('message').value === examples[Number(button.dataset.example)];
    button.setAttribute('aria-pressed', String(matches));
  }
}
function updateSaveButtons() {
  $('mark-ham').hidden = !latest || latest.overridden || latest.label === 'ham';
  $('mark-spam').hidden = !latest || latest.overridden || latest.label === 'spam';
  for (const id of ['quarantine', 'mark-ham', 'mark-spam']) $(id).disabled = !latest || !storageReady;
  $('quarantine').disabled ||= saved.some(item => item.text === latest?.text);
  $('reset-correction').hidden = !latest?.overridden;
  $('reset-correction').disabled = !latest || !storageReady;
}
function resetResult() {
  latest = undefined;
  $('save-status').textContent = '';
  $('result-options').hidden = true;
  $('profile-effect').hidden = true;
  $('profile-description').hidden = false;
  $('result').hidden = true;
  $('review-column').hidden = true;
  document.querySelector('.word-model-details').open = false;
  clearComparison();
  $('result-announcement').textContent = '';
  updateSaveButtons();
}
function updateCorrectionCount() {
  const n = Object.keys(corrections).length;
  $('correction-count').hidden = n === 0;
  $('correction-count').textContent = n + ' saved correction' + (n === 1 ? '' : 's') + '. Corrections apply the next time you check the same text.';
}
function showProfile(persist = true) {
  const checked = document.querySelector('input[name="filtering"]:checked');
  selected = profiles.find(p => p.profile_id === checked?.value) || profiles[0];
  if (!selected) return;
  $('profile-description').hidden = Boolean(latest);
  $('profile-description').textContent = selected.profile_id === 'protect'
    ? 'Flags fewer legitimate messages. Some spam slips through.'
    : 'Flags more possible spam, including more legitimate messages.';
  if (persist) {
    try {
      localStorage.setItem('scard-profile', selected.profile_id);
      preferencesAvailable = true;
    } catch {
      preferencesAvailable = false;
    }
  }
  if (latest && $('message').value === latest.text) analyze();
  if (!preferencesAvailable) status('This profile works in this tab, but the browser could not save your preference.');
}
const verdicts = {spam: 'Likely spam', ham: 'Looks legitimate', review: 'Needs a closer look'};

function showSignals(text, result) {
  const container = $('signals');
  container.replaceChildren();
  if (result.overridden || result.label === 'review') {
    const message = result.overridden ? 'You previously chose this label for the exact same text.'
      : result.review === 'digits' ? 'The message contains digits only. A number on its own gives the checker too little context.'
      : result.review === 'service' ? 'The text claims to be a service notice. Its wording alone cannot verify who sent it.'
      : 'The checker found no words in its training vocabulary.';
    container.append(element('p', message));
    return;
  }
  const signals = result.label === 'spam' ? result.signals : result.legitimateSignals;
  const list = wordEvidence(text, signals);
  if (list.children.length) {
    container.append(list);
  } else {
    container.append(element('p', 'No individual word contributed in the direction of this verdict. The overall score includes the model’s starting score.'));
  }
}

function clearComparison() {
  $('compare-character').disabled = false;
  $('character-verdict').textContent = '';
}
$('compare-character').addEventListener('click', async () => {
  const checked = latest;
  if (!checked) return;
  const profileId = selected.profile_id;
  $('compare-character').disabled = true;
  $('character-verdict').textContent = 'Loading the pattern model…';
  try {
    const {loadCharacterModel, scoreCharacterModel} = await loadCharacterReader();
    const reader = await loadCharacterModel();
    if (latest !== checked) return;
    const result = scoreCharacterModel(checked.text, reader, profileId);
    const evidence = result.signals?.length ? ' Contributing words: ' + result.signals.map(word => '“' + word + '”').join(', ') + '.' : '';
    const joint = compareReadings(checked, result);
    $('character-verdict').replaceChildren(
      element('strong', joint.decision === 'review' ? 'Human review recommended. ' : 'Combined reading: ' + verdicts[joint.decision] + '. '),
      joint.explanation + ' Character model: ' + verdicts[result.decision] + '.' + evidence
    );
  } catch {
    if (latest === checked) $('character-verdict').textContent = 'The second model could not load. Check your connection and try again.';
  } finally {
    if (latest === checked) $('compare-character').disabled = false;
  }
});
function analyze() {
  const text = $('message').value;
  if (!text.trim()) {
    resetResult();
    status('Enter a message to check, or choose an example.', true);
    $('message').focus();
    return;
  }
  if (text.length > 5000) {
    resetResult();
    status('Keep the message within 5,000 characters.', true);
    return;
  }
  if (!model || !selected) {
    status('The model has not loaded. Use Retry model download.', true);
    return;
  }
  const start = performance.now();
  const result = decide(text, selected, model, corrections);
  const elapsed = performance.now() - start;
  clearComparison();
  latest = { text, ...result };
  $('result').hidden = false;
  $('review-column').hidden = false;
  $('result-options').hidden = false;
  $('save-status').textContent = '';
  $('result').className = 'result ' + result.label;
  $('verdict').textContent = verdicts[result.label];
  $('result-announcement').textContent = verdicts[result.label] + '. ' + selected.name + '.';
  $('latency').textContent = 'Check time in this tab: ' + (elapsed < .01 ? '<0.01' : elapsed.toFixed(2)) + ' ms.';
  $('result-source').textContent = 'Browser classifier · ' + selected.name;
  const distance = Math.abs(result.score - selected.threshold);
  const direction = result.score >= selected.threshold ? 'above' : 'below';
  $('result-explanation').textContent = result.overridden ? 'Your saved correction determines this verdict.'
    : result.label === 'review' ? 'Check the sender and the surrounding conversation before acting.'
    : (distance > .25 ? 'Well ' + direction : direction === 'above' ? 'Above' : 'Below') + ' your spam line.';
  $('score-label').textContent = 'Model score ' + result.score.toFixed(3) + ' · filtering threshold ' + selected.threshold.toFixed(3) + '.';
  showSignals(text, result);
  const other = profiles.find(p => p.profile_id !== selected.profile_id);
  $('profile-effect').hidden = !other;
  $('profile-description').hidden = Boolean(other);
  if (other) {
    const alternative = decide(text, other, model, corrections).label;
    $('profile-effect').textContent = alternative === result.label ? 'Both preferences give this text the same verdict.'
      : other.name + ' would give this text a different verdict: ' + verdicts[alternative] + '.';
  }
  updateSaveButtons();
  status(storageReady ? '' : 'Browser storage is unavailable. You can still check messages.');

}
function revealResult() {
  if (!latest) return;
  if (window.matchMedia('(max-width: 740px)').matches) {
    $('result').focus({ preventScroll: true });
    $('result').scrollIntoView({ block: 'start' });
  } else if ($('signals').getBoundingClientRect().bottom > innerHeight) {
    $('signals').scrollIntoView({ block: 'nearest' });
  }
}
function replaceEditor(value, feedback, restoredItem) {
  const previous = $('message').value;
  if (value !== previous || restoredItem) {
    editUndo = previous || restoredItem ? { previous, replacement: value, restoredItem } : undefined;
    $('undo-edit').hidden = !editUndo;
    $('undo-edit').disabled = false;
    $('undo-edit').textContent = restoredItem ? 'Undo restore' : value ? 'Undo sample' : 'Undo clear';
  }
  $('message').value = value;
  updateCount();
  resetResult();
  status(feedback);
}
function loadExample(index) {
  replaceEditor(examples[index], 'Example loaded. Choose Check message.');
}
async function undoEditorChange() {
  const change = editUndo;
  if (!change || $('message').value !== change.replacement) return;
  $('undo-edit').disabled = true;
  try {
    if (change.restoredItem) {
      // A new save of the same text may have happened after Restore.
      if (!saved.some(item => item.text === change.restoredItem.text)) {
        await store.quarantine(change.restoredItem);
        await refreshSaved();
      }
    }
    if (editUndo === change && $('message').value === change.replacement) {
      editUndo = undefined;
      $('undo-edit').hidden = true;
      $('message').value = change.previous;
      updateCount();
      resetResult();
      status(change.restoredItem ? 'Restore undone. The message is set aside.' : 'Previous text restored.');
      $('message').focus();
    }
  } catch (error) {
    status(error.message, true);
  } finally {
    $('undo-edit').disabled = false;
  }
}
function renderSaved() {
  $('quarantine-count').textContent = String(saved.length);
  $('quarantine-tools').hidden = saved.length < 5;
  if (saved.length < 5) $('quarantine-search').value = '';
  const search = $('quarantine-search').value.trim().toLocaleLowerCase();
  const items = [...saved].sort((a, b) => b.created - a.created)
    .filter(item => String(item.text).toLocaleLowerCase().includes(search));
  $('quarantine-list').replaceChildren();
  if (!items.length) {
    $('quarantine-list').append(element('p',
      saved.length ? 'No saved messages match that search.' : 'You haven’t set aside any messages.',
      'empty'));
    return;
  }
  for (const item of items) {
    const row = element('div', undefined, 'quarantine-row');
    const detail = element('div');
    const text = element('p', String(item.text), 'quarantine-text');
    const date = new Date(item.created);
    const day = date.toDateString() === new Date().toDateString() ? 'Today' : date.toLocaleDateString(undefined, {month:'short', day:'numeric', year:'numeric'});
    const time = date.toLocaleTimeString(undefined, {hour:'numeric', minute:'2-digit'});
    const meta = element('p', day + ', ' + time, 'quarantine-meta');
    detail.append(text, meta);
    const button = element('button', 'Restore', 'secondary');
    button.type = 'button';
    button.addEventListener('click', async () => {
      button.disabled = remove.disabled = true;
      try {
        await store.restore(item.id);
        replaceEditor(String(item.text), 'Restored to the editor.', item);
        await refreshSaved();
        $('message').focus();
        const editor = $('message').getBoundingClientRect();
        if (editor.top < 0 || editor.bottom > window.innerHeight) $('message').scrollIntoView({ block: 'center' });
      } catch (error) {
        button.disabled = remove.disabled = false;
        $('tray-status').textContent = error.message;
      }
    });
    const remove = element('button', 'Delete', 'text-button');
    remove.type = 'button';
    remove.addEventListener('click', async () => {
      remove.disabled = button.disabled = true;
      try {
        await store.restore(item.id);
        deletedItem = item;
        await refreshSaved();
        updateSaveButtons();
        $('tray-status').textContent = 'Message deleted.';
        $('undo-delete').hidden = false;
        $('undo-delete').focus({preventScroll:true});
      } catch (error) {
        $('tray-status').textContent = error.message;
        remove.disabled = button.disabled = false;
      }
    });
    const actions = element('div', undefined, 'row-actions');
    actions.append(button, remove);
    row.append(detail, actions);
    $('quarantine-list').append(row);
  }
}
async function undoDeletedMessage() {
  const item = deletedItem;
  if (!item) return;
  $('undo-delete').disabled = true;
  try {
    if (!saved.some(savedItem => savedItem.text === item.text)) await store.quarantine(item);
    await refreshSaved();
    updateSaveButtons();
    if (deletedItem === item) {
      deletedItem = undefined;
      $('undo-delete').hidden = true;
      $('tray-status').textContent = 'Message returned to the set-aside list.';
      $('quarantine-panel').focus({preventScroll:true});
    }
  } catch (error) {
    $('tray-status').textContent = error.message;
  } finally {
    $('undo-delete').disabled = false;
  }
}
async function refreshSaved() {
  saved = await store.savedMessages();
  renderSaved();
}
async function quarantineCurrent() {
  if (!latest || !storageReady) return;
  const snapshot = latest;
  $('quarantine').disabled = true;
  try {
    await store.quarantine({
      id: crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-'), text: snapshot.text, score: snapshot.score,
      profile: selected.profile_id, created: Date.now()
    });
    await refreshSaved();
    if (latest === snapshot) $('quarantine').disabled = true;
    if (latest?.text === snapshot.text) $('save-status').textContent = 'Message set aside. Use Restore to bring it back.';
  } catch (error) {
    updateSaveButtons();
    status(error.message, true);
  }
}
async function remember(label) {
  if (!latest || !storageReady) return;
  const text = latest.text;
  $('mark-ham').disabled = $('mark-spam').disabled = true;
  try {
    await store.correct({ text, label });
    corrections[text] = label;
    updateCorrectionCount();
    if ($('message').value === text) analyze();
    const n = Object.keys(corrections).length;
    if (latest?.text === text) $('save-status').textContent = 'Saved. ' + n + ' correction' + (n === 1 ? '.' : 's.');
  } catch (error) {
    status(error.message, true);
  } finally {
    updateSaveButtons();
  }
}
async function removeCurrentCorrection() {
  if (!latest?.overridden || !storageReady) return;
  const text = latest.text;
  const triggeredFromButton = document.activeElement === $('reset-correction');
  $('reset-correction').disabled = true;
  try {
    await store.forgetCorrection(text);
    delete corrections[text];
    updateCorrectionCount();
    if ($('message').value === text) {
      const returnFocus = triggeredFromButton && (document.activeElement === $('reset-correction') || document.activeElement === document.body);
      analyze();
      if (returnFocus) $('result').focus({ preventScroll: true });
    }
    status('Correction removed for this exact message. The selected model profile is in use.');
  } catch (error) {
    status(error.message, true);
  } finally {
    updateSaveButtons();
  }
}

function clearQueryResults() {
  $('query-output').replaceChildren();
  $('query-rows').hidden = true;
  $('query-rows').open = false;
  $('metrics-summary').replaceChildren();
  $('metrics-summary').hidden = true;
  $('sql').textContent = '';
  $('sql-details').hidden = true;
  $('sql-details').open = false;
}
function queryAnswer(name, rows) {
  if (name === 'false_positives') {
    return rows.length === 1 ? 'The protective setting flagged one ordinary test message.' :
      'The protective setting flagged ' + rows.length + ' ordinary test messages.';
  }
  if (name === 'model_registry' && rows.length === 1 && rows[0].algorithm && rows[0].training_source) {
    return 'The checker uses ' + rows[0].algorithm + ', trained on the ' + rows[0].training_source + '.';
  }
  if (name === 'distribution') {
    const counts = {train: 0, validation: 0, test: 0};
    const seen = new Set();
    for (const row of rows) {
      if (!Object.hasOwn(counts, row.split) || !Number.isSafeInteger(row.messages) || row.messages < 0) return;
      counts[row.split] += row.messages;
      seen.add(row.split);
    }
    if (seen.size === 3) return counts.train.toLocaleString('en-US') + ' messages trained the model. ' +
      counts.validation.toLocaleString('en-US') + ' helped choose its settings, and ' +
      counts.test.toLocaleString('en-US') + ' were held back for the final test.';
  }
}
function metricSummary(rows) {
  if (rows.length !== 2 || !rows.every(r => ['tp', 'fn', 'fp', 'tn', 'recall', 'false_positive_rate'].every(k => Number.isFinite(Number(r[k]))))) return;
  for (const row of rows) {
    const card = element('article', undefined, 'metric-card');
    card.append(element('h3', String(row.profile)));
    const recall = element('p');
    recall.append(element('strong', row.tp + ' / ' + (Number(row.tp) + Number(row.fn)) + ' spam caught'));
    recall.append(document.createTextNode(' · ' + (Number(row.recall) * 100).toFixed(2) + '% recall'));
    const errors = element('p');
    errors.append(element('strong', row.fp + ' / ' + (Number(row.fp) + Number(row.tn)) + ' legitimate flagged'));
    errors.append(document.createTextNode(' · ' + (Number(row.false_positive_rate) * 100).toFixed(2) + '%'));
    card.append(recall, errors);
    $('metrics-summary').append(card);
  }
  $('metrics-summary').hidden = false;
}
let queryRequest;
async function runQuery(replacePending = false) {
  if (queryRequest && !replacePending) return;
  const name = $('query').value;
  if (!Object.hasOwn(queryHelp, name)) return;
  queryRequest?.abort();
  const controller = new AbortController();
  queryRequest = controller;
  $('run-query').disabled = $('query').disabled = true;
  $('run-query').textContent = 'Running…';
  $('database-panel').setAttribute('aria-busy', 'true');
  clearQueryResults();
  $('db-status').classList.remove('error');
  $('db-status').textContent = 'Reading public records…';
  const timeout = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch('/api/demo/' + encodeURIComponent(name), { cache: 'no-store', signal: controller.signal });
    if (!response.ok) throw new Error('The public database is unavailable. Wait a moment and run the query again.');
    const data = await response.json();
    if (queryRequest !== controller) return;
    if (!Array.isArray(data.rows) || typeof data.sql !== 'string') throw new Error('The response could not be read. Run the query again.');
    $('sql').textContent = data.sql;
    $('sql-details').hidden = false;

    const table = element('table'), head = element('thead'), body = element('tbody'), header = element('tr');
    table.append(element('caption', (data.engine || 'Public database') + ' · ' + data.rows.length + ' row' + (data.rows.length === 1 ? '' : 's')));
    const keys = Object.keys(data.rows[0] || {});
    for (const key of keys) {
      const th = element('th', key);
      th.scope = 'col';
      header.append(th);
    }
    head.append(header);
    for (const row of data.rows) {
      const tr = element('tr');
      for (const key of keys) tr.append(element('td', String(row[key] ?? '')));
      body.append(tr);
    }
    table.append(head, body);
    $('query-output').append(table);
    if (name === 'metrics') metricSummary(data.rows);
    else {
      const answer = queryAnswer(name, data.rows);
      if (answer) {
        $('metrics-summary').append(element('p', answer, 'query-answer'));
        $('metrics-summary').hidden = false;
      }
    }
    $('query-rows').hidden = false;
    $('query-rows').open = $('metrics-summary').hidden;
    $('db-status').textContent = (data.engine || 'Public database') + ' · ' + data.rows.length + (data.rows.length === 1 ? ' row returned.' : ' rows returned.');
  } catch (error) {
    if (queryRequest !== controller) return;
    $('db-status').classList.add('error');
    $('db-status').textContent = error.name === 'AbortError'
      ? 'The query timed out. Check your connection, then choose Run database query again.'
      : 'Could not run query. ' + (navigator.onLine ? error.message : 'You are offline. Reconnect and run the query again.');
  } finally {
    clearTimeout(timeout);
    if (queryRequest === controller) {
      queryRequest = undefined;
      $('run-query').disabled = $('query').disabled = false;
      $('run-query').textContent = 'Run database query';
      $('database-panel').setAttribute('aria-busy', 'false');
    }
  }
}
const hasSpark = document.documentElement.dataset.spark !== 'false';
const publicResearch = ['explorer', 'database', ...(hasSpark ? ['spark'] : [])];
if (!hasSpark) document.querySelectorAll('[data-spark-feature]').forEach(node => { node.hidden = true; });
let sparkView, sparkLoadAttempts = 0;
async function showSparkPanel() {
  if (!hasSpark) return;
  $('spark-retry').hidden = true;
  try {
    if (!sparkView) {
      const attempt = sparkLoadAttempts++;
      sparkView = import(attempt ? './spark.mjs?v=7&retry=' + attempt : './spark.mjs?v=7');
    }
    const {loadSpark} = await sparkView;
    await loadSpark();
  } catch {
    sparkView = undefined;
    $('spark-status').textContent = 'The Spark view could not be opened. Reload the results to try again.';
    $('spark-retry').hidden = false;
  }
}
if (hasSpark) $('spark-retry').addEventListener('click', showSparkPanel);
let presentationTopic = '', presentationView, presentationLoad, presentationAttempts = 0;
async function openPresentation() {
  if (!presentationView) {
    try {
      if (!presentationLoad) {
        const attempt = presentationAttempts++;
        presentationLoad = import(attempt ? './showcase.mjs?v=11&retry=' + attempt : './showcase.mjs?v=11')
          .then(({mountShowcase}) => mountShowcase($('public-presentation'), getCheckerModel));
      }
      presentationView = await presentationLoad;
    } catch {
      presentationLoad = undefined;
      $('showcase-status').textContent = 'The presentation could not load. Check the connection and try again.';
      $('showcase-retry').hidden = false;
      return;
    }
  }
  if (!$('showcase-panel').hidden && !$('public-presentation').hidden) presentationView(presentationTopic);
}
$('showcase-retry').addEventListener('click', openPresentation);
let presenterView, presenterLoad, presenterAttempts = 0;
async function openPresenter() {
  try {
    if (!presenterLoad) {
      const attempt = presenterAttempts++;
      presenterLoad = import(attempt ? './presenter.mjs?v=11&retry=' + attempt : './presenter.mjs?v=11')
        .then(({mountPresenter}) => mountPresenter($('presenter-panel')));
    }
    presenterView = await presenterLoad;
    if (!$('showcase-panel').hidden && !$('presenter-panel').hidden) presenterView.open();
  } catch {
    presenterLoad = undefined;
    $('presenter-status').textContent = 'Presenter notes could not open. Check your connection and try again.';
    $('presenter-retry').hidden = false;
  }
}
$('presenter-retry').addEventListener('click', openPresenter);
let activePath, activePage;
const pageTitles = {
  check: 'Message checker', explorer: 'Public examples', spark: 'Spark test results',
  database: 'Public data', showcase: 'Presentation', team: 'Presenter notes'
};
function followLocation(force = false) {
  const path = location.hash.slice(1) || 'check';
  if (path === 'main' || (path === activePath && !force)) return;
  const [route, detail] = path.split('/');
  const team = route === 'team' || (route === 'presentation' && detail === 'team');
  let page = route === 'research' ? 'explorer' : route;
  if (route === 'presentation') page = team ? 'team' : 'showcase';
  if (page === 'spark' && !hasSpark) page = 'explorer';
  if (!Object.hasOwn(pageTitles, page)) page = 'check';
  const previousPage = activePage;
  activePath = path;
  activePage = page;
  const isResearch = publicResearch.includes(page);

  if (previousPage === 'showcase' && page !== 'showcase') {
    presentationView?.exitFocus();
    presentationView?.leave?.();
  }
  if (previousPage === 'team' && !team) presenterView?.close();
  $('check-panel').hidden = page !== 'check';
  $('research-panel').hidden = !isResearch;
  for (const name of publicResearch) $(name + '-panel').hidden = name !== page;
  $('showcase-panel').hidden = page !== 'showcase' && !team;
  $('public-presentation').hidden = page !== 'showcase';
  $('presenter-panel').hidden = !team;

  const currentLink = {check: 'tab-check', explorer: 'tab-research', showcase: 'tab-showcase', team: 'tab-showcase'}[page];
  for (const link of document.querySelectorAll('.main-nav a')) {
    if (link.id === currentLink) link.setAttribute('aria-current', team ? 'true' : 'page');
    else link.removeAttribute('aria-current');
  }
  document.title = 'S-Card | ' + pageTitles[page];
  if (previousPage && page !== previousPage) {
    const heading = page === 'check' ? $('checker-title') : $(page + '-title');
    (heading || $('main')).focus({preventScroll:true});
    window.scrollTo(0, 0);
  }
  if (page === 'check') initializeChecker();
  else if (team) openPresenter();
  else if (page === 'showcase') {
    presentationTopic = path.slice('presentation/'.length);
    openPresentation();
  } else if (page === 'spark') showSparkPanel();
  else if (page === 'explorer') explorer.openRoute(detail);
  else if (page === 'database' && Object.hasOwn(queryHelp, detail)) {
    $('query').value = detail;
    $('query-help').textContent = queryHelp[detail];
    runQuery(true);
  }
}
function updateNetworkState() {
  $('offline-notice').hidden = navigator.onLine;
}
let modelLoad;
function loadModel() {
  if (!modelLoad) modelLoad = downloadModel().finally(() => { modelLoad = undefined; });
  return modelLoad;
}
async function getCheckerModel() {
  if (!model) await loadModel();
  if (!model) throw new Error('The local model could not load.');
  return model;
}
async function downloadModel() {
  $('analyze').disabled = $('profile').disabled = true;
  $('retry-model').hidden = true;
  modelStatus('Loading local model');
  status('Loading the local model...');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch('/public/model.json', { signal: controller.signal });
    if (!response.ok) throw new Error('Model download failed.');
    const candidate = await response.json();
    if (!candidate.features || !Number.isFinite(candidate.intercept) || !Array.isArray(candidate.profiles) || !candidate.profiles.length
      || !candidate.profiles.every(p => typeof p.name === 'string' && typeof p.profile_id === 'string' && Number.isFinite(p.threshold) && p.threshold >= 0 && p.threshold <= 1)) {
      throw new Error('The local model is not in the expected format.');
    }
    model = candidate;
    if (!initializing) {
      configureChecker();
      enableChecks();
    }
    return true;
  } catch (error) {
    model = undefined;
    resetResult();
    modelStatus('Model unavailable', 'failed');
    status((error.name === 'AbortError' ? 'Model download timed out.' : error.message) + ' Check your connection, then choose Retry model download.', true);
    $('retry-model').hidden = false;
    return false;
  } finally {
    clearTimeout(timeout);
  }
}
function configureChecker() {
  profiles = model.profiles;
  $('profile-options').replaceChildren(...profiles.map(p => {
    const label = element('label'), input = element('input');
    input.type = 'radio'; input.name = 'filtering'; input.value = p.profile_id;
    label.append(input, document.createTextNode(p.name));
    return label;
  }));
  let preferred;
  try { preferred = localStorage.getItem('scard-profile'); }
  catch { preferencesAvailable = false; }
  const radios = [...$('profile-options').querySelectorAll('input')];
  (radios.find(input => input.value === preferred) || radios[0]).checked = true;
  showProfile(false);
  modelStatus('Ready', 'ready');
}

let checkerStarted = false;
async function initializeChecker() {
  if (checkerStarted) return;
  checkerStarted = true;
  await Promise.all([model || loadModel(), loadSavedData()]);
  initializing = false;
  if (model) {
    configureChecker();
    enableChecks();
  }
}
function enableChecks() {
  $('analyze').disabled = $('profile').disabled = !model;
  if (!model) return;
  status(!storageReady
    ? 'Browser storage is unavailable. You can still check messages.'
    : !preferencesAvailable
      ? 'Ready for local checks. This browser could not load your saved profile preference.'
      : '');
}
async function loadSavedData() {
  try {
    const [messages, existing] = await Promise.all([store.savedMessages(), store.savedCorrections()]);
    saved = messages;
    for (const correction of existing) corrections[correction.text] = correction.label;
    storageReady = true;
    renderSaved();
    updateCorrectionCount();
  } catch (error) {
    $('quarantine-list').replaceChildren(element('p', error.message, 'empty'));
    $('correction-count').textContent = 'Browser storage is unavailable.';
    $('clear-local').disabled = true;
  }
  updateSaveButtons();
}
async function clearSavedData() {
  $('confirm-clear').disabled = $('cancel-clear').disabled = true;
  $('clear-error').hidden = true;
  try {
    const { preferencesCleared } = await store.clearAll();
    preferencesAvailable = preferencesCleared;
    corrections = Object.create(null);
    $('quarantine-search').value = '';
    $('tray-status').textContent = '';
    deletedItem = undefined;
    $('undo-delete').hidden = true;
    if (editUndo?.restoredItem) {
      editUndo = undefined;
      $('undo-edit').hidden = true;
    }
    if (profiles.length) {
      $('profile-options').querySelector('input').checked = true;
      showProfile(false);
    }
    updateCorrectionCount();
    await refreshSaved();
    if (latest && $('message').value === latest.text) analyze();
    $('tray-status').textContent = preferencesCleared
      ? 'Saved messages and corrections cleared. Filtering preference reset.'
      : 'Saved messages and corrections cleared. The filtering preference could not be reset.';
    if (!preferencesCleared) status('This tab uses the default profile, but the browser could not remove its saved profile preference.');
    $('clear-dialog').close();
  } catch (error) {
    $('clear-error').textContent = 'Could not finish clearing browser data. ' + error.message;
    $('clear-error').hidden = false;
  } finally {
    $('confirm-clear').disabled = $('cancel-clear').disabled = false;
  }
}

$('message').addEventListener('input', () => {
  editUndo = undefined;
  $('undo-edit').hidden = true;
  updateCount(); resetResult();
  if (model && storageReady && preferencesAvailable) status('');
});
$('message').addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); if (!$('analyze').disabled) { analyze(); revealResult(); } }
});
$('analyze').addEventListener('click', () => { analyze(); revealResult(); });
$('profile').addEventListener('change', () => showProfile());
for (const button of document.querySelectorAll('[data-example]')) {
  button.addEventListener('click', () => loadExample(Number(button.dataset.example)));
}
$('clear-message').addEventListener('click', () => {
  replaceEditor('', 'Text cleared.');
  $('message').focus();
});
$('undo-edit').addEventListener('click', undoEditorChange);
$('undo-delete').addEventListener('click', undoDeletedMessage);
$('quarantine').addEventListener('click', quarantineCurrent);
$('quarantine-search').addEventListener('input', renderSaved);
$('mark-ham').addEventListener('click', () => remember('ham'));
$('mark-spam').addEventListener('click', () => remember('spam'));
$('reset-correction').addEventListener('click', removeCurrentCorrection);
$('saved-drawer').addEventListener('toggle', () => {
  if ($('saved-drawer').open && document.activeElement === $('view-quarantine')) {
    $('quarantine-panel').focus({ preventScroll: true });
    $('quarantine-panel').scrollIntoView({ block: 'start' });
  }
});
$('clear-local').addEventListener('click', () => { $('clear-error').hidden = true; $('clear-dialog').showModal(); });
$('cancel-clear').addEventListener('click', () => $('clear-dialog').close());
$('confirm-clear').addEventListener('click', clearSavedData);
$('clear-dialog').addEventListener('cancel', event => { if ($('confirm-clear').disabled) event.preventDefault(); });
$('clear-dialog').addEventListener('keydown', event => {
  if (event.key !== 'Tab') return;
  const buttons = [...$('clear-dialog').querySelectorAll('button')].filter(button => !button.disabled);
  const first = buttons[0], last = buttons.at(-1);
  if (!first) { event.preventDefault(); return; }
  if (event.shiftKey && (document.activeElement === first || !buttons.includes(document.activeElement))) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (document.activeElement === last || !buttons.includes(document.activeElement))) {
    event.preventDefault(); first.focus();
  }
});
$('retry-model').addEventListener('click', loadModel);
$('query').addEventListener('change', () => {
  clearQueryResults();
  $('query-help').textContent = queryHelp[$('query').value] || '';
  $('db-status').classList.remove('error');
  $('db-status').textContent = '';
});
$('run-query').addEventListener('click', () => {
  if (queryRequest) return;
  const path = 'database/' + $('query').value;
  if (activePath === path) runQuery();
  else {
    history.pushState(null, '', '#' + path);
    followLocation();
  }
});
for (const link of document.querySelectorAll('.main-nav a, .brand, .checker-research a, .research-next a')) {
  link.addEventListener('click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, '', link.hash);
    followLocation();
  });
}
document.querySelector('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  $('main').focus();
});
window.addEventListener('hashchange', () => followLocation());
window.addEventListener('pagehide', () => {
  presenterView?.close();
  presentationView?.leave?.();
});
window.addEventListener('pageshow', event => { if (event.persisted) followLocation(true); });
const explorer = initExplorer();
followLocation();
window.addEventListener('online', updateNetworkState);
window.addEventListener('offline', updateNetworkState);
updateNetworkState();
$('query-help').textContent = queryHelp[$('query').value];
updateCount();
resetResult();
