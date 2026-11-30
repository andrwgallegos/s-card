// Public research search. This module never reads the private checker or browser stores.
const $ = id => document.getElementById(id);

export function displayText(value) {
  // Display protection is additional to the prepared corpus, not a complete PII detector.
  return String(value ?? '')
    .replace(/\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi, '[email removed]')
    .replace(/\b(?:https?:\/\/|www\.)[^\s<>]+/gi, '[link removed]')
    .replace(/(?:\+?\d[\d ().-]{5,}\d)/g, value =>
      value.replace(/\D/g, '').length >= 7 ? '[phone removed]' : value);
}

function node(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}

export function publicCards(rows, label = 'all') {
  const seen = new Set();
  return (Array.isArray(rows) ? rows : []).filter(row => {
    if (!row || row.source_type !== 'public_message' || row.split !== 'train'
      || !['ham', 'spam'].includes(row.label) || typeof row.chunk_id !== 'string'
      || !row.chunk_id || typeof row.content !== 'string' || !row.content.trim() || (label !== 'all' && row.label !== label)) return false;
    const identity = row.message_id || row.chunk_id;
    if (seen.has(identity)) return false;
    seen.add(identity);
    return true;
  }).slice(0, 3);
}

function setStatus(message, error = false) {
  $('explorer-status').textContent = message;
  $('explorer-status').classList.toggle('error', error);
}

async function post(path, body, signal) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    cache: 'no-store', body: JSON.stringify(body), signal
  });
  if (!response.ok) {
    const error = new Error('Explorer request failed');
    error.status = response.status;
    throw error;
  }
  return response.json();
}

export async function fetchPublicRecord(source, signal) {
  if (!source || typeof source.message_id !== 'string' || !/^[0-9a-f]{64}$/.test(source.message_id) ||
      !Number.isSafeInteger(source.source_row) || source.source_row < 1 ||
      source.split !== 'train' || !['ham', 'spam'].includes(source.label)) {
    throw new Error('Invalid public source');
  }
  const response = await fetch('/api/explorer/messages/' + source.message_id, {signal});
  if (!response.ok) throw new Error('Lookup unavailable');
  const record = await response.json();
  if (record.message_id !== source.message_id || record.source_row !== source.source_row ||
      record.label !== source.label || record.split !== 'train' ||
      typeof record.display_text !== 'string' || !record.display_text.trim()) {
    throw new Error('Source mismatch');
  }
  return record;
}

// Keep an asynchronous update from moving a reader who has continued elsewhere.
function watchReadingPosition() {
  const moved = new AbortController();
  for (const type of ['focusin', 'keydown', 'pointerdown', 'wheel', 'touchstart', 'hashchange']) {
    window.addEventListener(type, () => moved.abort(), {signal: moved.signal, passive: true});
  }
  return moved;
}

function focusAtStart(target) {
  target.focus({preventScroll:true});
  target.scrollIntoView({block:'start'});
}

function addSparkComparison(card, source, guided) {
  if (document.documentElement.dataset.spark !== 'true' || !/^[0-9a-f]{64}$/.test(source.message_id)) return;
  const button = node('button', 'Compare with Spark', 'text-button');
  button.type = 'button';
  const result = node('div', undefined, 'source-comparison');
  result.setAttribute('role', 'status');
  result.tabIndex = -1;
  button.addEventListener('click', async () => {
    const reader = guided ? watchReadingPosition() : null;
    const stillReading = () => reader && !reader.signal.aborted && card.isConnected &&
      location.hash === '#explorer/ringtones' && document.visibilityState === 'visible' && !card.closest('[hidden]');
    button.disabled = true;
    result.textContent = 'Opening the full public message…';
    try {
      const {loadSparkModel, scoreSpark} = await import('./spark-scorer.mjs');
      const [record, model] = await Promise.all([
        fetchPublicRecord(source, AbortSignal.timeout(12000)),
        loadSparkModel()
      ]);
      const score = scoreSpark(record.display_text, model);
      const labels = {spam:'Spam', ham:'Legitimate', review:'Review'};
      const heading = node('p', 'Corpus label: ' + labels[record.label] + ' · Spark decision: ' + labels[score.decision]);
      const details = node('details');
      details.append(node('summary', 'What Spark scored'), node('p', record.display_text),
        node('p', 'Public row ' + record.source_row + ' · ' + record.database + ' · ' + model.run_id +
          ' · raw spam score ' + score.score.toFixed(3) + ' at cutoff ' + model.threshold + '.'));
      details.append(node('p', 'Spark scored the full message with contact details masked. This record belongs to the training set.'));
      const reading = score.decision === 'review' ? 'The model leaves this decision to a person.'
        : score.decision === record.label ? 'The model agrees with the original label for this message.'
        : 'The model gave this message a different label from the original collection.';
      result.replaceChildren(heading, node('p', reading), details);
      button.textContent = 'Comparison complete';
      if (stillReading()) focusAtStart(result);
    } catch {
      result.textContent = 'The comparison could not be verified. The source is still available. Try again.';
      button.disabled = false;
      if (stillReading()) button.focus({preventScroll:true});
    } finally {
      reader?.abort();
    }
  });
  card.append(button, result);
}

function showSources(cards, method, guided) {
  $('explorer-results').replaceChildren();
  $('explorer-sources').hidden = !cards.length;
  $('explorer-sources').open = false;
  $('explorer-result-count').textContent = cards.length + (cards.length === 1 ? ' record' : ' records');
  for (const [index, row] of cards.entries()) {
    const card = node('article', undefined, 'explorer-card');
    card.tabIndex = -1;
    card.id = 'public-source-' + (index + 1);
    card.dataset.chunkId = row.chunk_id;
    const heading = node('div', undefined, 'explorer-card-heading');
    const rowNumber = Number.isInteger(row.source_row) && row.source_row > 0 ? ' · row ' + row.source_row : '';
    heading.append(node('h3', 'Source ' + (index + 1) + rowNumber), node('span', row.label === 'spam' ? 'Labeled spam' : 'Labeled legitimate'));
    card.append(heading, node('p', displayText(row.content), 'explorer-excerpt'));
    addSparkComparison(card, row, guided);
    const reference = node('details', undefined, 'source-record-info');
    const id = node('p', undefined, 'explorer-reference');
    id.append('Excerpt ID ', node('code', row.chunk_id));
    reference.append(node('summary', 'Record details'), id);
    if (method === 'pgvector' && Number.isFinite(row.similarity)) {
      reference.append(node('p', 'Cosine similarity ' + row.similarity.toFixed(3), 'explorer-card-meta'));
    }
    card.append(reference);
    $('explorer-results').append(card);
  }
}

const methodDescriptions = {
  bundled_bm25: 'The bundled keyword index ranks public excerpts by matching words (BM25).',
  pgvector: 'The server ranks public excerpts by how close their numerical representations are to the topic (vector search with pgvector).',
  none: 'The search returned no source passages.'
};
function renderResponse(data, label, mode, guided, isRingtoneTopic) {
  if (!Array.isArray(data?.sources)) throw new Error('Unexpected public search response.');
  const cards = publicCards(data.sources, label);
  showSources(cards, data.retrieval_method, guided);
  const sourceById = new Map(cards.map((row, index) => [row.chunk_id, {row, index}]));
  const answer = data.response;
  const evidence = data.evidence;
  const ids = data.cited_ids;
  const header = $('explorer-summary-status');
  $('explorer-summary').hidden = false;
  const method = methodDescriptions[data.retrieval_method];
  $('explorer-summary-meta').textContent = method || '';
  const methodDisclosure = $('explorer-method');
  if (methodDisclosure) {
    methodDisclosure.open = false;
    methodDisclosure.hidden = !method;
  }
  const valid = data.json_valid === true && data.grounded === true && data.response_valid !== false
    && data.generation_status !== 'invalid' && !(data.unsupported_citations?.length)
    && typeof answer?.insufficient_context === 'boolean' && Array.isArray(ids)
    && ids.every(id => sourceById.has(id));
  if (valid && answer.insufficient_context && !ids.length && !(evidence?.length)) {
    $('explorer-summary-title').textContent = 'Insufficient evidence';
    header.textContent = typeof answer.answer === 'string' && answer.answer.trim()
      ? displayText(answer.answer) : 'The available messages cannot establish an answer to this question.';
    setStatus(cards.length ? 'Related public examples are available below.' : '');
    return;
  }
  const quotesValid = valid && !answer.insufficient_context && ids.length && Array.isArray(evidence) && evidence.length
    && evidence.every(item => sourceById.has(item?.chunk_id) && ids.includes(item.chunk_id)
      && typeof item.quote === 'string' && item.quote.trim() && item.quote === sourceById.get(item.chunk_id).row.content)
    && ids.every(id => evidence.some(item => item.chunk_id === id));
  if (!quotesValid) {
    $('explorer-summary-title').textContent = 'Evidence unavailable';
    header.textContent = 'The response did not match its source messages. Its summary has been withheld.';
    setStatus('Review the available source records or try another topic.', true);
    return;
  }
  const llm = data.summary_method === 'llm_selected_quotes' && data.model_status === 'used';
  $('explorer-summary-title').textContent = llm ? 'Model-selected quotations' : 'Direct quotations';
  if (llm) {
    header.textContent = 'The language model chose these passages. Each quotation opens its source.';
    $('explorer-summary-meta').append(' The model chose passages using a ' +
      (data.strategy === 'few_shot' ? 'few-shot prompt with examples.' : 'zero-shot prompt without examples.'));
  } else if (mode === 'llm') {
    const reason = {timeout:'The model timed out.', busy:'The model was busy.', invalid:'The model selection failed source validation.', abstained:'The model did not select evidence.'}[data.model_status] || 'Model selection was unavailable.';
    header.textContent = reason + ' Showing direct quotations from the search results.';
  } else {
    header.textContent = 'Open a source to see where its quotation came from.';
  }
  if (guided) {
    $('explorer-sources').hidden = true;
    if (isRingtoneTopic && mode === 'extractive') $('explorer-summary-title').textContent = 'Ringtone search result';
  }
  const otherQuotes = guided && evidence.length > 1 ? node('details', undefined, 'demo-alternatives') : null;
  if (otherQuotes) otherQuotes.append(node('summary', 'Other quotations from this search (' + (evidence.length - 1) + ')'));
  for (const [position, {chunk_id, quote}] of evidence.entries()) {
    const {row, index} = sourceById.get(chunk_id);
    const item = node('blockquote', undefined, 'evidence-quote');
    const reference = Number.isInteger(row.source_row) ? ' · row ' + row.source_row : '';
    const button = node('button', (guided ? 'Open source' : 'View source ' + (index + 1)) + reference, 'text-button explorer-citation');
    button.type = 'button';
    button.dataset.citationId = chunk_id;
    button.setAttribute('aria-controls', 'public-source-' + (index + 1));
    button.addEventListener('click', () => {
      const sources = $('explorer-sources');
      if (guided) {
        $('explorer-summary').hidden = true;
        sources.hidden = false;
      }
      sources.open = true;
      const previousReturn = $('return-to-quotation');
      if (previousReturn) previousReturn.remove();
      for (const card of $('explorer-results').children) {
        const match = card.dataset.chunkId === chunk_id;
        card.classList.toggle('citation-selected', match);
        if (guided) card.hidden = !match;
        if (match) {
          const back = node('button', 'Back to quotation', 'text-button');
          back.type = 'button';
          back.id = 'return-to-quotation';
          back.addEventListener('click', () => {
            if (guided) {
              sources.hidden = true;
              sources.open = false;
              $('explorer-summary').hidden = false;
            }
            const additional = button.closest('details');
            if (additional) additional.open = true;
            focusAtStart(button);
          });
          card.append(back);
          focusAtStart(card);
        }
      }
    });
    item.append(node('p', displayText(quote)), button);
    (otherQuotes && position > 0 ? otherQuotes : $('explorer-answer')).append(item);
  }
  if (otherQuotes) $('explorer-answer').append(otherQuotes);
  setStatus('Search complete.');
}

export function initExplorer() {
  const form = $('explorer-form');
  const query = $('explorer-query'), search = $('explorer-search'), cancel = $('explorer-cancel');
  const controls = [...form.querySelectorAll('textarea, select, button')].filter(control => control !== cancel);
  const topics = [...form.querySelectorAll('[data-explorer-topic]')];
  const panel = $('explorer-panel'), title = $('explorer-title');
  const introduction = title.nextElementSibling, normalIntro = introduction.textContent, normalTitle = title.textContent;
  const ringtoneTopic = form.querySelector('[data-explorer-preset="ringtones"]').dataset.explorerTopic;
  const viewResult = node('button', 'View result', 'text-button');
  viewResult.type = 'button';
  viewResult.hidden = true;
  viewResult.addEventListener('click', () => {
    const target = $('explorer-summary').hidden ? $('explorer-results').querySelector('.citation-selected') : $('explorer-summary-title');
    if (target) focusAtStart(target);
  });
  form.querySelector('.actions').append(viewResult);
  const back = node('a', 'Back to presentation', 'demo-return');
  back.href = '#presentation';
  let request;
  let guided = false;
  let previousSearch;

  function clearEvidence() {
    const hadResult = !$('explorer-summary').hidden || !$('explorer-sources').hidden;
    viewResult.hidden = true;
    $('explorer-answer').replaceChildren();
    $('explorer-summary').hidden = true;
    showSources([]);
    return hadResult;
  }
  function updateOptions() {
    const llm = $('explorer-mode').value === 'llm';
    $('strategy-control').hidden = !llm;
    const label = $('explorer-label').selectedOptions[0].textContent;
    const prompt = $('explorer-strategy').selectedOptions[0].textContent;
    const selections = [llm ? 'AI-selected quotations' : 'Direct quotations'];
    if ($('explorer-label').value !== 'all') selections.push(label);
    if (llm) selections.push(prompt);
    $('explorer-settings-current').textContent = selections.join(' · ');
    for (const topic of topics) topic.setAttribute('aria-pressed', String(topic.dataset.explorerTopic === query.value));
  }
  function resetSearchControls() {
    panel.setAttribute('aria-busy', 'false');
    for (const control of controls) control.disabled = false;
    if (document.activeElement === cancel) search.focus({preventScroll:true});
    cancel.hidden = true;
    search.textContent = 'Search public examples';
  }
  function invalidate() {
    if (guided && request) {
      request.abort();
      request = undefined;
      resetSearchControls();
    }
    if (guided) title.textContent = query.value.trim() === ringtoneTopic ? 'Ringtone demo' : normalTitle;
    const changed = clearEvidence();
    query.removeAttribute('aria-invalid');
    updateOptions();
    setStatus(changed ? 'Search again to see results for these choices.' : '');
  }
  form.addEventListener('change', event => { if (event.target.tagName === 'SELECT') invalidate(); });
  query.addEventListener('input', invalidate);
  query.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      if (!request) form.requestSubmit(search);
    }
  });
  updateOptions();
  for (const button of topics) {
    button.addEventListener('click', () => {
      query.value = button.dataset.explorerTopic;
      invalidate();
      query.focus();
      setStatus('Topic selected. Choose Search public examples.');
    });
  }
  query.addEventListener('invalid', () => {
    query.setAttribute('aria-invalid', 'true');
    setStatus('Enter a public topic between 3 and 500 characters, or choose a sample topic.', true);
  });
  cancel.addEventListener('click', () => request?.abort());
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!request) runSearch();
  });
  async function runSearch() {
    const question = query.value.trim();
    if (question.length < 3 || question.length > 500) {
      query.setAttribute('aria-invalid', 'true');
      setStatus('Enter a public topic between 3 and 500 characters, or choose a sample topic.', true);
      query.focus();
      return;
    }
    const label = $('explorer-label').value, mode = $('explorer-mode').value;
    const strategy = $('explorer-strategy').value;
    clearEvidence();
    const current = new AbortController();
    request = current;
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; current.abort(); }, mode === 'llm' ? 55000 : 20000);
    if (guided) panel.querySelector('.explorer-output').after(back);
    panel.setAttribute('aria-busy', 'true');
    cancel.hidden = false;
    // Guided searches stay editable. Changing an input cancels this request, so
    // a late response cannot replace the result for the user's new topic.
    if (document.activeElement === search || (!guided && controls.includes(document.activeElement))) {
      cancel.focus({preventScroll:true});
    }
    for (const control of controls) control.disabled = !guided || control === search;
    search.textContent = 'Searching…';
    setStatus(mode === 'llm' ? 'Finding source messages and asking the language model…' : 'Searching public messages…');
    try {
      const data = await post('/api/explorer/ask', {question, mode:'ask', strategy, k:3, use_retrieval:true, source:'public_message', label, summary_mode:mode}, current.signal);
      if (request !== current) return;
      renderResponse(data, label, mode, guided, question === ringtoneTopic);
      viewResult.hidden = !guided;
    } catch (error) {
      if (request !== current) return;
      const canceled = current.signal.aborted && !timedOut;
      const message = canceled ? 'Search canceled. Your topic is ready to edit or search again.'
        : !navigator.onLine ? 'Reconnect to the internet, then choose Search public examples.'
        : timedOut || error.status === 504 ? 'The search timed out. Try again or choose Direct quotations.'
        : error.status === 429 ? 'The search service is busy. Wait a moment and search again.'
        : 'Public search is unavailable. Keep your topic and try again when the service is running.';
      setStatus(message, !canceled);
    } finally {
      clearTimeout(timer);
      if (request === current) {
        request = undefined;
        resetSearchControls();
      }
    }
  }
  return {
    openRoute(detail) {
      if (detail !== 'ringtones' && !guided) return;
      request?.abort();
      request = undefined;
      if (!guided) {
        previousSearch = {question:query.value, label:$('explorer-label').value, mode:$('explorer-mode').value,
          strategy:$('explorer-strategy').value, settingsOpen:$('explorer-settings').open};
      }
      guided = detail === 'ringtones';
      panel.classList.toggle('ringtone-walkthrough', guided);
      title.textContent = guided ? 'Ringtone demo' : normalTitle;
      introduction.textContent = guided ? 'Edit the public topic or follow a quotation back to its source.' : normalIntro;
      if (!guided) {
        back.remove();
        query.value = previousSearch.question;
        $('explorer-label').value = previousSearch.label;
        $('explorer-mode').value = previousSearch.mode;
        $('explorer-strategy').value = previousSearch.strategy;
        $('explorer-settings').open = previousSearch.settingsOpen;
        previousSearch = undefined;
        clearEvidence();
        updateOptions();
        setStatus('');
        resetSearchControls();
        return;
      }
      // A bookmarked demo always uses a public sample, even after a custom search.
      // Land at the editor even when entering from a scrolled search on the same panel.
      if (panel.contains(document.activeElement) && document.activeElement !== title) title.focus({preventScroll:true});
      window.scrollTo(0, 0);
      query.value = ringtoneTopic;
      $('explorer-settings').open = false;
      $('explorer-label').value = 'all';
      $('explorer-mode').value = 'extractive';
      updateOptions();
      query.removeAttribute('aria-invalid');
      runSearch();
    }
  };
}
