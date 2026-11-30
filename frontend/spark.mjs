// This view reads the exported Spark evidence. No training job or shared database is required.
const $ = id => document.getElementById(id);
const percentage = value => (value * 100).toFixed(1) + '%';
let state = 'idle';

function element(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}

function table(caption, columns, rows) {
  const wrapper = element('div', undefined, 'table-scroll');
  wrapper.tabIndex = 0;
  wrapper.setAttribute('aria-label', caption);
  const table = element('table'), head = element('thead'), body = element('tbody');
  const headings = element('tr');
  for (const column of columns) {
    const th = element('th', column);
    th.scope = 'col';
    headings.append(th);
  }
  head.append(headings);
  for (const row of rows) {
    const tr = element('tr');
    row.forEach(value => tr.append(element('td', String(value))));
    body.append(tr);
  }
  table.append(element('caption', caption), head, body);
  wrapper.append(table);
  return wrapper;
}

const demoExamples = {
  numeric: '645',
  notice: 'You have an important customer service announcement from PREMIER.',
  prize: 'Congratulations! You have won a FREE cash prize. Call now to claim your reward!'
};
function mountDemo(output) {
  output.append($('spark-demo-template').content.cloneNode(true));
  const editor = $('spark-message'), button = $('spark-run'), result = $('spark-demo-result');
  const samples = [...output.querySelectorAll('[data-spark-example]')];
  function update() {
    result.textContent = '';
    $('spark-demo-technical').hidden = true;
    $('spark-demo-technical').open = false;
    for (const sample of samples) sample.setAttribute('aria-pressed', String(editor.value === demoExamples[sample.dataset.sparkExample]));
  }
  for (const sample of samples) sample.addEventListener('click', () => {
    editor.value = demoExamples[sample.dataset.sparkExample];
    update();
    result.textContent = 'Example selected. Choose Run Spark model.';
  });
  editor.addEventListener('input', update);
  editor.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      button.click();
    }
  });
  button.addEventListener('click', async () => {
    const message = editor.value;
    if (!message.trim()) {
      result.textContent = 'Enter a message or select an example.';
      editor.focus();
      return;
    }
    button.disabled = true;
    $('spark-demo-technical').hidden = true;
    $('spark-demo-technical').open = false;
    result.textContent = 'Checking with the Spark classifier…';
    try {
      const {loadSparkModel, scoreSpark} = await import('./spark-scorer.mjs');
      const model = await loadSparkModel();
      const score = scoreSpark(message, model);
      if (editor.value !== message) return;
      const names = {spam:'Spam', ham:'Legitimate', review:'Review'};
      const reviewReasons = {
        numeric: 'Digits alone give too little context.',
        service: 'Check who sent this service notice before acting on it.'
      };
      result.textContent = score.decision === 'review' ? 'Review. ' + (reviewReasons[score.reviewReason] || 'Check the sender.')
        : 'The model classified this message as ' + names[score.decision].toLowerCase() + '.';
      $('spark-raw-result').textContent = 'Raw model verdict: ' + names[score.modelLabel].toLowerCase() + ' (' + score.score.toFixed(3) + '). The model’s spam cutoff is 0.5.';
      $('spark-demo-technical').hidden = false;
    } catch {
      if (editor.value === message) result.textContent = 'The exported classifier could not be loaded. Try again.';
    } finally {
      button.disabled = false;
    }
  });
}

function showResults(data) {
  const metrics = data.default_metrics;
  if (!metrics || !['tp', 'fp', 'tn', 'fn'].every(key => Number.isInteger(metrics[key]) && metrics[key] >= 0)
    || !Number.isFinite(data.auc_roc) || !Array.isArray(data.profiles) || !Array.isArray(data.slices)) {
    throw new Error('Incomplete recorded results.');
  }
  const output = $('spark-output'), figures = element('div', undefined, 'spark-figures');
  const figuresData = [
    [metrics.tp + ' / ' + (metrics.tp + metrics.fn), 'spam messages caught'],
    [metrics.fp + ' / ' + (metrics.tn + metrics.fp), 'legitimate messages flagged by mistake']
  ];
  for (const [value, label] of figuresData) {
    const figure = element('div', undefined, 'spark-figure');
    figure.append(element('strong', value), element('p', label));
    figures.append(figure);
  }
  output.replaceChildren();
  mountDemo(output);
  output.append(element('h2', 'Historical test results'), element('p', 'These messages come from the 2011 UCI collection. They were set aside before training.', 'meta'), figures);
  const errors = element('details', undefined, 'research-disclosure');
  errors.id = 'spark-errors';
  errors.append(element('summary', 'Errors and messages sent for review'),
    element('p', 'The counts above use the model’s spam cutoff of 0.5. The last column shows which messages the review policy passes to a person.'),
    table('Held-out test groups (groups may overlap)', ['Message group', 'Messages', 'Spam missed', 'Legitimate flagged', 'Sent for review'],
      data.slices.map(row => [row.name, row.n, row.metrics.fn, row.metrics.fp, row.reviewed])));
  output.append(errors);
  const policy = data.policy;
  if (policy && Number.isInteger(policy.reviewed) && Number.isInteger(policy.total)) {
    errors.append(element('p', policy.reviewed + ' of ' + policy.total + ' test messages were sent for human review at the default threshold. Reviewed messages receive no automatic label.'));
  }
  const examples = data.sample_predictions?.filter(row => row.review_decision === 'review');
  if (examples?.length) errors.append(table('Reviewed examples from the test set', ['Masked message', 'Corpus label', 'Raw prediction', 'Policy decision'],
    examples.map(row => [row.text_masked, row.label === 'ham' ? 'Legitimate' : 'Spam', row.predicted === 'ham' ? 'Legitimate' : 'Spam', 'Review'])));
  const profiles = element('details', undefined, 'research-disclosure');
  profiles.append(element('summary', 'How changing the cutoff affects errors'),
    element('p', 'We chose each cutoff using a validation set, then tried it on a separate test set. With few spam messages in each set, changing even one prediction affects the rate.'),
    table('Validation and held-out error rates', ['Profile', 'Threshold', 'Validation false alarms', 'Test false alarms', 'Test spam recall'],
      data.profiles.map(p => [p.name, p.threshold.toFixed(3), percentage(p.validation.false_positive_rate), percentage(p.test.false_positive_rate), percentage(p.test.recall)])));
  output.append(profiles);
  const details = element('details', undefined, 'research-disclosure');
  const artifact = element('a', 'Open recorded results (JSON)');
  artifact.href = '/public/spark-results.json';
  details.append(element('summary', 'Run details and source'), element('p', 'Run ' + data.run_id + ' · Spark ' + data.spark_version + ' · ' + data.execution_mode),
    element('p', 'Test accuracy ' + percentage(metrics.accuracy) + ' · ROC AUC ' + data.auc_roc.toFixed(3) + ' · PR AUC ' + data.auc_pr.toFixed(3)),
    element('p', 'Training ' + data.split_sizes.train.toLocaleString() + ' · validation ' + data.split_sizes.validation.toLocaleString() + ' · test ' + data.split_sizes.test.toLocaleString()), artifact);
  output.append(details);
}
async function showGatewayHoldout() {
  const section = element('section', undefined, 'spark-holdout');
  section.setAttribute('aria-label', 'Test on later phishing messages');
  $('spark-errors').before(section);
  try {
    const response = await fetch('/public/gateway-holdout.json', {cache:'no-cache', signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error('Gateway evidence unavailable.');
    const data = await response.json();
    const flagged = data.spark_at_0_5_with_review?.spam;
    if (!Number.isInteger(flagged) || !Number.isInteger(data.sample_n) || data.sample_n < 1 || flagged < 0 || flagged > data.sample_n || !Array.isArray(data.observed_years_utc)) throw new Error('Invalid sample.');
    const years = data.observed_years_utc.join('–');
    const artifact = element('a', 'Open gateway sample results (JSON)');
    artifact.href = '/public/gateway-holdout.json';
    const summary = element('p');
    summary.append(element('strong', 'Later phishing messages. '), 'Spark flagged ' + flagged.toLocaleString() + ' of ' + data.sample_n.toLocaleString() + ' known phishing texts from public SMS gateways in ' + years + '.');
    const details = element('details', undefined, 'research-disclosure');
    details.append(element('summary', 'About the later sample'), element('p', percentage(flagged / data.sample_n) + ' of this sample received a spam decision with the review policy enabled. Measuring false alarms requires legitimate messages too.'), artifact);
    section.append(summary, details);
  } catch {
    section.append(element('p', 'The later gateway sample results are unavailable. The historical test results above use the 2011 UCI corpus.'));
  }
}

export async function loadSpark() {
  if (state === 'loading' || state === 'ready') return;
  state = 'loading';
  $('spark-retry').hidden = true;
  $('spark-status').textContent = 'Loading recorded Spark results…';
  try {
    const response = await fetch('/public/spark-results.json', {cache:'no-cache', signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error('Evidence unavailable.');
    showResults(await response.json());
    $('spark-status').textContent = '';
    state = 'ready';
    await showGatewayHoldout();
  } catch {
    $('spark-output').replaceChildren();
    $('spark-status').textContent = 'The recorded Spark results could not be read. Reload the evidence to try again.';
    $('spark-retry').hidden = false;
    state = 'idle';
  }
}
