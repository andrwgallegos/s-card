const byId = id => document.getElementById(id);
const dialog = byId('help-dialog');
const search = byId('help-search');
const reset = byId('help-reset');
const topics = [...byId('help-topics').querySelectorAll('details')].filter(topic =>
  !topic.hasAttribute('data-spark-feature') || document.documentElement.dataset.spark === 'true'
);
let returnTo;

function filterTopics() {
  const query = search.value.trim().toLowerCase();
  let count = 0;
  for (const topic of topics) {
    topic.hidden = !topic.textContent.toLowerCase().includes(query);
    if (!topic.hidden) count++;
  }
  reset.hidden = !query;
  byId('help-empty').hidden = count > 0;
  byId('help-count').textContent = query ? count + (count === 1 ? ' matching topic.' : ' matching topics.') : '';
}

function openHelp() {
  if (document.querySelector('dialog[open]')) return;
  returnTo = document.activeElement === document.body ? byId('open-help') : document.activeElement;
  search.value = '';
  for (const topic of topics) topic.open = false;
  filterTopics();
  dialog.showModal();
  search.focus();
}

byId('open-help').addEventListener('click', openHelp);
search.addEventListener('input', filterTopics);
reset.addEventListener('click', () => {
  search.value = '';
  filterTopics();
  search.focus();
});
dialog.addEventListener('close', () => {
  if (returnTo?.isConnected) returnTo.focus();
});
document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.isComposing || event.repeat || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (event.code !== 'Slash' && event.key !== '/') return;
  event.preventDefault();
  openHelp();
});
