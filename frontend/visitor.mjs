// The public station keeps a guest's input and verdict only in this view.
import {compareReadings, decide, loadCharacterReader} from './scorer.mjs?v=5';
import {wordEvidence} from './word-evidence.mjs';

const examples = [
  ['Prize offer', "Congratulations! You've won a FREE cash prize. Call now to claim your reward."],
  ['Lunch plans', 'Meet me at the library after lunch. I have your book.'],
  ['Number only', '645']
];
const narrowScreen = matchMedia('(max-width: 720px)');
const verdicts = {spam: 'Likely spam', ham: 'Looks legitimate', review: 'Needs a closer look'};
const reviewReasons = {
  digits: 'A number by itself gives the model too little context. Check the surrounding conversation.',
  unknown: 'The checker found no words from its training vocabulary. It needs more context to read this message.',
  service: 'This reads like a service notice. The words alone cannot verify who sent it.'
};

async function fetchModel() {
  const response = await fetch('/public/model.json', {signal: AbortSignal.timeout(12000)});
  if (!response.ok) throw new Error('Could not load the checker');
  return response.json();
}

function element(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

export function mountVisitor(parent, getModel = fetchModel, pickupExample = false) {
  const form = element('form', undefined, 'visit-input');
  form.noValidate = true;
  form.autocomplete = 'off';
  form.innerHTML = `
    <label class="visit-field-label" for="visit-message">Text message</label>
    <p id="visit-hint" class="visit-intro">Your text stays in this browser.</p>
    <div class="visit-field">
      <textarea id="visit-message" rows="3" maxlength="5000" aria-describedby="visit-hint visit-status" placeholder="Type or paste a text message…" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea>
    </div>
    <div class="visit-actions">
      <button type="submit" class="visit-run">Check message</button>
      <button type="button" class="visit-clear" hidden>Clear</button>
    </div>
    <p id="visit-status" class="visit-status" role="status"></p>
    <div class="visit-examples"><span id="visit-samples-label">Try a sample</span>
      <div class="visit-samples" role="group" aria-labelledby="visit-samples-label"></div>
    </div>`;
  const output = element('section', undefined, 'visit-output');
  output.setAttribute('aria-labelledby', 'visit-verdict');
  output.tabIndex = -1;
  parent.className = 'visit-station';
  parent.append(form, output);

  const input = form.querySelector('textarea');
  const status = form.querySelector('.visit-status');
  const samples = form.querySelector('.visit-samples');
  const clear = form.querySelector('.visit-clear');
  const submit = form.querySelector('.visit-run');
  let model, profileId, modelAttempt, checkId = 0, disposed = false;

  let compareOnCheck = false;
  let optionsOpen = !narrowScreen.matches;
  let sampleName;

  function hideReading() {
    output.hidden = true;
    output.removeAttribute('data-verdict');
    output.replaceChildren();
    parent.dataset.view = 'editor';
  }

  function buttonsState() {
    [...samples.children].forEach((button, i) => {
      button.setAttribute('aria-pressed', String(sampleName === examples[i][0]));
    });
    clear.hidden = !input.value.length;
  }

  function changed() {
    compareOnCheck = false;
    checkId++;
    status.textContent = '';
    input.removeAttribute('aria-invalid');
    submit.disabled = false;
    buttonsState();
    hideReading();
  }

  async function load() {
    if (!modelAttempt) {
      modelAttempt = Promise.resolve().then(getModel).then(candidate => {
        if (!candidate?.features || !Number.isFinite(candidate.intercept) || !candidate.profiles?.length) {
          throw new Error('Invalid model');
        }
        return candidate;
      }).catch(error => {modelAttempt = undefined; throw error;});
    }
    return modelAttempt;
  }

  function settings(text, result, profile) {
    const options = element('details', undefined, 'visit-options');
    options.open = optionsOpen;
    options.addEventListener('toggle', () => {
      if (options.isConnected) optionsOpen = options.open;
    });
    const group = element('fieldset', undefined, 'visit-settings');
    group.append(element('legend', 'Filtering preference'));
    const choices = element('div', undefined, 'visit-prefs');
    model.profiles.forEach(p => {
      const label = element('label');
      const option = element('input');
      option.type = 'radio';
      option.name = 'visitor-filter';
      option.value = p.profile_id;
      option.checked = p.profile_id === profileId;
      option.addEventListener('change', () => {
        profileId = p.profile_id;
        checkId++;
        draw(text, decide(text, p, model), p);
        output.querySelector('.visit-prefs :checked').focus({preventScroll: true});
      });
      label.append(option, document.createTextNode(p.name));
      choices.append(label);
    });
    group.append(choices);
    const other = model.profiles.find(p => p.profile_id !== profileId);
    if (other) {
      const alternative = decide(text, other, model);
      group.append(element('p', alternative.label === result.label ? 'Same reading with either preference.'
        : other.name + ' would read this as “' + verdicts[alternative.label] + '.”'));
    }
    const detail = element('details', undefined, 'visit-detail');
    detail.append(element('summary', 'Score details'),
      element('p', 'Word-model score ' + result.score.toFixed(3) + '. This setting flags scores at or above ' + profile.threshold.toFixed(3) + '. A score measures how the wording fits the training examples. It cannot tell you the chance that a sender is genuine.'));
    options.append(element('summary', 'Filtering and score'), group, detail);
    return options;
  }

  function secondReading(text, result, profile) {
    const compare = element('button', 'Get a second opinion', 'visit-compare');
    compare.type = 'button';
    compare.setAttribute('aria-controls', 'visit-comparison');
    compare.setAttribute('aria-expanded', 'false');
    const response = element('p', undefined, 'visit-second-result');
    response.id = 'visit-comparison';
    response.setAttribute('role', 'status');
    let revision = 0;
    compare.addEventListener('click', async () => {
      const version = ++revision;
      if (compare.getAttribute('aria-expanded') === 'true') {
        compareOnCheck = false;
        compare.setAttribute('aria-expanded', 'false');
        compare.textContent = 'Get a second opinion';
        response.replaceChildren();
        return;
      }
      compareOnCheck = true;
      const attempt = checkId;
      compare.setAttribute('aria-expanded', 'true');
      compare.textContent = 'Hide second opinion';
      response.textContent = 'Loading the character model…';
      const scrollAtRequest = window.scrollY;
      try {
        const {loadCharacterModel, scoreCharacterModel} = await loadCharacterReader();
        const weights = await loadCharacterModel();
        if (disposed || attempt !== checkId || version !== revision) return;
        const second = scoreCharacterModel(text, weights, profile.profile_id);
        if (!Object.hasOwn(verdicts, second.decision)) throw new Error('Unknown reading');
        const evidence = (second.signals || []).slice(0, 2).map(word => '“' + word + '”');
        const words = evidence.length ? ' Patterns in ' + evidence.join(' and ') + ' contributed to this reading.' : '';
        const joint = compareReadings(result, second);
        status.textContent = '';
        response.replaceChildren(element('strong', 'Second opinion · ' + verdicts[joint.decision]), ' ' + joint.explanation +
          ' Word model · ' + verdicts[result.label] + '. Character model · ' + verdicts[second.decision] + '.' + words);
        if (narrowScreen.matches && document.activeElement === compare && window.scrollY === scrollAtRequest) {
          const fitsWithButton = response.getBoundingClientRect().bottom - compare.getBoundingClientRect().top <= document.documentElement.clientHeight;
          (fitsWithButton ? response : response.firstElementChild).scrollIntoView({block: 'nearest'});
        }
      } catch {
        if (!disposed && attempt === checkId && version === revision) {
          response.textContent = 'The character model could not load. Check your connection and try again.';
          compare.setAttribute('aria-expanded', 'false');
          compare.textContent = 'Get a second opinion';
        }
      }
    });
    return {compare, response};
  }

  function markedMessage(text, evidence) {
    const words = new Set([...evidence.querySelectorAll('mark')].map(mark => mark.textContent.toLowerCase()));
    const quote = element('blockquote', undefined, 'visit-signals visit-quote');
    for (const part of text.split(/([\p{L}\p{N}_]+)/u)) {
      quote.append(words.delete(part.toLowerCase()) ? element('mark', part) : part);
    }
    return quote;
  }

  function draw(text, result, profile) {
    parent.dataset.view = 'reading';
    output.hidden = false;
    output.dataset.verdict = result.label;
    const heading = element('h3', verdicts[result.label]);
    heading.id = 'visit-verdict';
    heading.tabIndex = -1;
    output.replaceChildren(element('p', sampleName ? sampleName + ' · example' : 'Your result', 'visit-kicker'), heading);
    if (result.label === 'review') {
      output.append(element('p', reviewReasons[result.review] || 'The message needs more context.', 'visit-why'));
    } else {
      const list = wordEvidence(text, result.label === 'spam' ? result.signals : result.legitimateSignals);
      list.className = 'visit-signals';
      if (list.children.length) {
        const wording = text.length <= 180 ? markedMessage(text, list) : list;
        output.append(element('p', result.label === 'spam' ? 'Wording that raised a flag' : 'Wording that looked familiar', 'visit-why'), wording);
      } else {
        output.append(element('p', 'The model used the wording as a whole. It found no individual word to highlight.', 'visit-why'));
      }
    }
    const {compare, response} = secondReading(text, result, profile);
    const actions = element('div', undefined, 'visit-result-actions');
    const edit = element('button', 'Edit this text', 'visit-edit');
    edit.type = 'button';
    edit.addEventListener('click', () => input.focus());
    actions.append(edit, compare);
    output.append(actions, response, settings(text, result, profile));
    if (compareOnCheck) compare.click();
  }

  async function check() {
    const text = input.value;
    const attempt = ++checkId;
    if (!text.trim() || text.length > 5000) {
      hideReading();
      status.textContent = !text.trim() ? 'Enter a message or choose an example.' : 'Shorten the message to 5,000 characters and try again.';
      input.setAttribute('aria-invalid', 'true');
      input.focus();
      return;
    }
    input.removeAttribute('aria-invalid');
    if (!model) status.textContent = 'Loading the local checker…';
    submit.disabled = true;
    const previousFocus = document.activeElement;
    const previousScroll = window.scrollY;
    const interaction = new AbortController();
    let interrupted = false;
    const keepPlace = () => { interrupted = true; };
    for (const event of ['pointerdown', 'keydown', 'wheel']) {
      window.addEventListener(event, keepPlace, {capture: true, passive: true, signal: interaction.signal});
    }
    try {
      model = await load();
      if (disposed || attempt !== checkId) return;
      const profile = model.profiles.find(p => p.profile_id === (profileId || 'protect')) || model.profiles[0];
      profileId = profile.profile_id;
      const result = decide(text, profile, model);
      const scrolled = Math.abs(window.scrollY - previousScroll) >= 1;
      const pageActive = !document.hidden && !document.querySelector('dialog[open]');
      const followResult = pageActive && !interrupted && !scrolled && document.activeElement === previousFocus;
      // A new reading can push a public article down even if we leave the keyboard focus alone.
      const following = pageActive && scrolled ? parent.nextElementSibling : null;
      const followingTop = following?.getBoundingClientRect().top;
      draw(text, result, profile);
      status.textContent = '';
      if (followResult) {
        const heading = output.querySelector('#visit-verdict');
        heading.focus({preventScroll: true});
        if (narrowScreen.matches) {
          const reason = output.querySelector('.visit-signals') || output.querySelector('.visit-why');
          reason.scrollIntoView({block: 'nearest'});
        }
        heading.scrollIntoView({block: 'nearest'});
      } else if (following && followingTop < window.innerHeight / 2) {
        window.scrollBy(0, following.getBoundingClientRect().top - followingTop);
      }
    } catch {
      if (disposed || attempt !== checkId) return;
      hideReading();
      status.textContent = 'The checker could not load. Check your connection and select Check message to retry.';
    } finally {
      interaction.abort();
      if (!disposed && attempt === checkId) submit.disabled = false;
    }
  }

  form.addEventListener('submit', event => {event.preventDefault(); check();});
  input.addEventListener('input', () => {
    sampleName = undefined;
    changed();
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      check();
    }
  });
  for (const [name, text] of examples) {
    const button = element('button', name);
    button.type = 'button';
    button.addEventListener('click', () => {
      sampleName = name;
      input.value = text;
      changed();
      check();
    });
    samples.append(button);
  }
  function resetMessage() {
    sampleName = undefined;
    input.value = '';
    profileId = undefined;
    optionsOpen = !narrowScreen.matches;
    changed();
    status.textContent = 'Message and result cleared.';
    input.focus();
  }
  clear.addEventListener('click', resetMessage);
  hideReading();
  if (pickupExample) {
    sampleName = 'Pickup notice';
    input.value = 'Your order is ready for pickup.';
    buttonsState();
    compareOnCheck = true;
    queueMicrotask(() => { if (!disposed) check(); });
  }
  return () => {
    disposed = true;
    checkId++;
    input.value = '';
    output.replaceChildren();
    form.reset();
  };
}
