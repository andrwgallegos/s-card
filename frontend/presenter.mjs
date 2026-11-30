import {mountPresenterEvidence} from './presenter-evidence.mjs?v=9';

const roomRoute = '#presentation/team';

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(label, className = 'pr-button') {
  const node = element('button', className, label);
  node.type = 'button';
  return node;
}

function notesAreComplete(data) {
  const text = value => typeof value === 'string' && value.trim().length > 0;
  const source = item => item && text(item.label) && text(item.href);
  const guide = item => item && ['responsibility', 'show', 'practice', 'answer', 'limit'].every(key => text(item[key])) &&
    Array.isArray(item.walkthrough) && item.walkthrough.length > 0 && item.walkthrough.every(text) &&
    Array.isArray(item.evidence) && item.evidence.length > 0 && item.evidence.every(source);
  const pairs = (items, first, second) => Array.isArray(items) && items.every(item =>
    item && text(item[first]) && text(item[second]) &&
    (item.detail === undefined || text(item.detail)) &&
    (item.source === undefined || source(item.source)) && (item.guide === undefined || guide(item.guide)));
  return Number.isFinite(data?.expires_in) && data.expires_in > 0 &&
    Array.isArray(data.topics) && data.topics.length > 0 &&
    data.topics.every(topic => topic && ['id', 'title', 'opening', 'demonstrate'].every(key => text(topic[key]))
      && pairs(topic.questions, 'question', 'answer')
      && topic.questions.every(item => item.tags === undefined || (Array.isArray(item.tags) && item.tags.every(text)))
      && (topic.entries === undefined || pairs(topic.entries, 'title', 'body'))
      && (topic.reference === undefined || pairs(topic.reference, 'title', 'body'))
      && (topic.cue === undefined || text(topic.cue))
      && (topic.demonstrate_label === undefined || text(topic.demonstrate_label)));
}

function sourceLink(source) {
  const fallback = element('span', '', source.label);
  let url;
  try { url = new URL(source.href, location.href); }
  catch { return fallback; }
  const site = url.origin === location.origin &&
    ((url.pathname === location.pathname && url.hash) || url.pathname.startsWith('/public/'));
  const project = url.origin === 'https://github.com' && url.pathname.toLowerCase().startsWith(
    '/uncc-itcs-ai-db-cloud-fall2026/itai-databases-and-cloud-for-ai-team-project-spring-3-group-6/');
  if ((!site && !project) || url.username || url.password) return fallback;
  const link = element('a', 'pr-source', source.label);
  if (site && url.pathname === location.pathname && url.hash.startsWith(roomRoute + '/')) {
    link.href = url.hash;
  } else {
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
  }
  return link;
}

function roomLink(label, route) {
  const link = element('a', 'pr-link', label);
  link.href = roomRoute + (route ? '/' + route : '');
  return link;
}

function noteCard(item, title, body, collapsible) {
  const note = element(collapsible ? 'details' : 'section', collapsible ? 'pr-detail' : 'pr-entry');
  note.append(element(collapsible ? 'summary' : 'h3', collapsible ? '' : 'pr-entry-title', item[title]),
    element('p', 'pr-summary', item[body]));
  if (item.detail) note.append(element('p', 'pr-context', item.detail));
  if (item.source) note.append(sourceLink(item.source));
  return note;
}

function roleGuide(entry) {
  const guide = entry.guide;
  const body = element('div', 'pr-role-body');
  if (!guide) {
    body.append(noteCard(entry, 'title', 'body', false));
    return body;
  }
  body.append(element('p', 'pr-role-lead', guide.responsibility));
  const example = element('ol', 'pr-example');
  for (const step of guide.walkthrough) example.append(element('li', '', step));
  const show = element('section', 'pr-role-action');
  show.append(element('h3', '', 'What to show'), element('p', '', guide.show));
  const evidence = guide.evidence.find(source => source.href.includes('/team/evidence/')) || guide.evidence[0];
  show.append(sourceLink(evidence));
  body.append(show, element('h3', '', 'Walk through an example'), example, element('h3', '', 'Practice question'), element('p', 'pr-practice', guide.practice),
    element('p', '', guide.answer), element('h3', '', 'Where the evidence stops'), element('p', '', guide.limit));
  if (entry.detail) body.append(element('h3', '', 'Handoff'), element('p', '', entry.detail));
  return body;
}

function questionsFor(items, searchable, topics) {
  const section = element('section', 'pr-questions');
  const list = element('div', 'pr-answers');
  for (const item of items) list.append(noteCard(item, 'question', 'answer', true));
  const firstPage = 6;
  if (searchable) {
    const related = element('section', 'pr-related');
    const referenceIndex = topics.flatMap(topic => {
      const general = (topic.reference || []).map(note => ({note, route: topic.id === 'questions' ? 'questions' : topic.id}));
      const roles = topic.id === 'roles' ? topic.entries.map((note, index) => ({note, route: 'role-' + (index + 1)})) : [];
      return [...roles, ...general].map(({note, route}) => ({
        note, route,
        searchText: [note.title, note.body, note.detail, note.source?.label, topic.title, note.guide?.responsibility,
          ...(note.guide?.walkthrough || []), note.guide?.practice, note.guide?.answer, note.guide?.limit].filter(Boolean).join(' ').toLowerCase()
      }));
    });
    const searchTexts = items.map(item => [item.question, item.answer, item.detail, item.source?.label, ...(item.tags || [])]
      .filter(Boolean).join(' ').toLowerCase());
    const label = element('label', 'pr-label', 'Find a question');
    label.htmlFor = 'pr-find-question';
    const search = element('input', 'pr-input');
    search.id = label.htmlFor;
    search.type = 'search';
    search.autocomplete = 'off';
    search.placeholder = 'Name, topic or term';
    const status = element('p', 'pr-match-count');
    status.setAttribute('role', 'status');
    const clear = button('Clear search', 'pr-clear');
    const more = button('Show all questions', 'pr-more');
    const control = element('div', 'pr-search-control');
    control.append(search, clear);
    let showAll = false;
    function filter() {
      const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      let matches = 0;
      for (const [index, row] of Array.from(list.children).entries()) {
        const match = words.every(word => searchTexts[index].includes(word));
        const withinLimit = words.length || showAll || index < firstPage;
        row.hidden = !(match && withinLimit);
        if (!row.hidden) matches++;
      }
      clear.hidden = !search.value;
      const relatedMatches = words.length ? referenceIndex.filter(item => words.every(word => item.searchText.includes(word))) : [];
      related.hidden = !relatedMatches.length;
      related.replaceChildren();
      if (relatedMatches.length) {
        related.append(element('h3', 'pr-caption', 'Related team notes'));
        for (const {note, route} of relatedMatches) {
          if (/^role-/.test(route)) related.append(roomLink(note.title, route));
          else related.append(noteCard(note, 'title', 'body', true));
        }
      }
      if (words.length) {
        status.textContent = matches || relatedMatches.length
          ? matches + (matches === 1 ? ' matching question' : ' matching questions') +
            (relatedMatches.length ? ' and ' + relatedMatches.length + (relatedMatches.length === 1 ? ' team note.' : ' team notes.') : '.')
          : 'No questions match. Try another name or topic.';
      } else {
        status.textContent = 'Showing ' + matches + ' of ' + items.length + ' questions.';
      }
      more.hidden = Boolean(words.length) || items.length <= firstPage;
      more.textContent = showAll ? 'Show fewer questions' : 'Show all ' + items.length + ' questions';
      more.setAttribute('aria-expanded', String(showAll));
    }
    search.addEventListener('input', filter);
    clear.addEventListener('click', () => { search.value = ''; filter(); search.focus(); });
    more.addEventListener('click', () => {
      showAll = !showAll;
      filter();
      if (showAll) list.children[firstPage].querySelector('summary').focus();
    });
    filter();
    section.append(label, control, status, list, more, related);
  } else {
    section.append(element('h3', 'pr-caption', 'Questions from the floor'), list);
  }
  return section;
}

function sectionEntries(entries) {
  const group = element('div', 'pr-entries');
  for (const entry of entries) group.append(noteCard(entry, 'title', 'body', false));
  return group;
}

function posterMaterials() {
  const row = element('details', 'pr-topic pr-materials');
  row.append(element('summary', '', 'Poster and demo backups'));
  const files = element('div', 'pr-demo-actions');
  files.append(sourceLink({label: 'Open poster (PDF)', href: '/public/release/Team7_Poster.pdf'}));
  for (const [label, filename] of [['Save demo video', 'ringtone-demo.mp4'], ['Save source screenshot', 'source-comparison.png']]) {
    const link = element('a', 'pr-file', label);
    link.href = '/public/demo-backup/' + filename;
    link.download = filename;
    files.append(link);
  }
  row.append(files);
  return row;
}

function problem(response) {
  if (response.status === 403) return 'Open the HTTPS showcase link or use localhost on the host laptop.';
  if (response.status === 503) return 'The team room is unavailable. Ask the host to check the presenter password and notes file.';
  if (response.status === 429) {
    const seconds = Number(response.headers.get('Retry-After'));
    return Number.isFinite(seconds) && seconds > 0
      ? 'Too many attempts. Try again in ' + Math.ceil(seconds / 60) + ' min.'
      : 'Too many attempts. Wait a minute, then try again.';
  }
  return 'The team room could not connect. Check your connection and try again.';
}

export function mountPresenter(root) {
  let active = false;
  let authenticated = false;
  let readingSession = false;
  let request;
  let timer;
  let loginTask;
  let lockTask;
  let lockNeeded = false;
  let showDestination;
  let saveReading;
  let readingPlace;
  let navObserver, evidenceObserver;
  let resume = false;
  const sessions = typeof BroadcastChannel === 'function' ? new BroadcastChannel('scard-team-session') : null;
  sessions?.addEventListener('message', event => {
    if (event.data !== 'locked' || !active || (!authenticated && !readingSession)) return;
    start();
    resume = false;
    readingSession = false;
    gate('Room locked.');
  });

  function clear() {
    clearTimeout(timer);
    navObserver?.disconnect();
    navObserver = undefined;
    evidenceObserver?.disconnect();
    evidenceObserver = undefined;
    request?.abort();
    request = null;
    root.replaceChildren();
    showDestination = undefined;
    saveReading = undefined;
  }

  function start() {
    clear();
    request = new AbortController();
    return request.signal;
  }

  function api(path, options = {}) {
    return fetch('/api/presenter/' + path, {cache: 'no-store', credentials: 'same-origin', ...options});
  }

  function frame(title, action) {
    const shell = element('div', 'pr-shell');
    const top = element('div', 'pr-top');
    const heading = element('h1', 'pr-title', title);
    top.append(heading);
    if (action) top.append(action);
    shell.append(top);
    root.replaceChildren(shell);
    return shell;
  }

  function waiting(text) {
    const shell = frame('Presenter notes');
    const status = element('p', 'pr-status', text);
    status.setAttribute('role', 'status');
    shell.append(status);
  }

  function recovery(message, retry) {
    const shell = frame('Presenter notes');
    const status = element('p', 'pr-status', message);
    status.setAttribute('role', 'alert');
    const again = button('Try again');
    again.addEventListener('click', retry);
    shell.append(status, again);
  }

  // Finish any submitted login before revoking its cookie, even if the route
  // changed while the server was setting it. Leave private text blank throughout.
  function revoke() {
    if (lockTask) return lockTask;
    if (!lockNeeded) return Promise.resolve(true);
    const submitted = loginTask;
    lockTask = (async () => {
      try {
        if (submitted) await submitted.catch(() => {});
        const response = await api('logout', {method: 'POST', keepalive: true});
        if (response.ok || response.status === 401) {
          lockNeeded = false;
          sessions?.postMessage('locked');
        }
      } catch { /* Keep sign-out pending until the server is reachable. */ }
      return !lockNeeded;
    })().finally(() => { lockTask = null; });
    return lockTask;
  }

  async function lock() {
    authenticated = false;
    resume = false;
    readingPlace = undefined;
    lockNeeded = true;
    const signal = start();
    waiting('Locking the room…');
    const locked = await revoke();
    if (signal.aborted) return;
    if (locked) gate('Room locked.', true);
    else recovery('The notes are hidden. Reconnect and try again to finish locking the room.', lock);
  }

  function gate(feedback = '', focusPassword = false) {
    authenticated = false;
    readingPlace = undefined;
    const shell = frame('Presenter notes');
    const form = element('form', 'pr-gate');
    form.method = 'post';
    const description = element('p', 'pr-description', 'Sign in with the team password to open the pitch and demo notes.');
    const label = element('label', 'pr-label', 'Team password');
    label.htmlFor = 'pr-password';
    const password = element('input', 'pr-input');
    password.id = 'pr-password';
    password.name = 'password';
    password.type = 'password';
    password.required = true;
    password.autocomplete = 'current-password';
    const submit = button('Sign in');
    submit.type = 'submit';
    const status = element('p', 'pr-feedback', feedback);
    status.id = 'pr-login-status';
    status.setAttribute('role', 'status');
    password.setAttribute('aria-describedby', status.id);
    form.append(description, label, password, submit, status);
    shell.append(form);
    if (focusPassword) password.focus();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled || !password.value) return;
      const signal = request.signal;
      const body = JSON.stringify({password: password.value});
      password.value = '';
      password.disabled = true;
      submit.disabled = true;
      status.textContent = 'Opening the room…';
      loginTask = api('login', {method: 'POST', headers: {'Content-Type': 'application/json'}, body});
      try {
        const response = await loginTask;
        if (signal.aborted) return;
        if (!response.ok) {
          status.textContent = response.status === 401 ? 'That password did not match. Try again.' : problem(response);
          return;
        }
        authenticated = true;
        await load(true);
      } catch {
        if (!signal.aborted) status.textContent = 'Check your connection and enter the password again.';
      } finally {
        loginTask = null;
        if (!signal.aborted) {
          password.disabled = false;
          submit.disabled = false;
          password.focus();
        }
      }
    });
  }

  function display(topics, focusHeading) {
    const signOut = button('Lock', 'pr-secondary');
    signOut.addEventListener('click', lock);
    const shell = frame('Presenter notes', signOut);
    shell.querySelector('h1').tabIndex = -1;
    const byId = new Map(topics.map(topic => [topic.id, topic]));
    const jumps = element('nav', 'pr-contents');
    jumps.setAttribute('aria-label', 'Presenter notes sections');
    for (const [id, label] of [['demo', 'Live demo'], ['roles', 'Roles'], ['evidence', 'Results'], ['questions', 'Q&A']]) {
      jumps.append(roomLink(label, id));
    }
    const manual = element('div', 'pr-manual');
    shell.append(jumps, manual);
    if (window.ResizeObserver) {
      navObserver = new ResizeObserver(() => {
        shell.style.setProperty('--pr-jump-height', jumps.offsetHeight + 'px');
      });
      navObserver.observe(jumps);
    }
    const destinations = new Map();
    const roleRows = [];
    function section(id, title) {
      const block = element('section', 'pr-section pr-' + id);
      block.id = 'pr-' + id;
      const heading = element('h2', 'pr-topic-title', title);
      heading.id = block.id + '-heading';
      heading.tabIndex = -1;
      block.setAttribute('aria-labelledby', heading.id);
      destinations.set(id, heading);
      block.append(heading);
      manual.append(block);
      return block;
    }

    const visit = section('visit', 'Poster pitch');
    const intro = element('div', 'pr-pitch');
    intro.append(destinations.get('visit'));
    visit.append(intro);
    const pitch = byId.get('pitch');
    const speech = element('div', 'pr-speech');
    speech.id = 'pr-topic-pitch';
    destinations.set('pitch', destinations.get('visit'));
    for (const beat of pitch?.entries || []) speech.append(element('p', '', beat.body));
    if (!speech.childElementCount && pitch) speech.append(element('p', '', pitch.opening));
    intro.append(speech);

    const demo = byId.get('demo');
    const walkthrough = element('section', 'pr-walkthrough');
    walkthrough.id = 'pr-topic-demo';
    const demoHeading = element('h2', 'pr-topic-title', 'Live demo');
    demoHeading.id = 'pr-demo-heading';
    demoHeading.tabIndex = -1;
    walkthrough.setAttribute('aria-labelledby', demoHeading.id);
    destinations.set('demo', demoHeading);
    walkthrough.append(demoHeading);
    const launch = element('a', 'pr-launch', 'Run ringtone demo');
    launch.href = '#explorer/ringtones';
    launch.target = '_blank';
    launch.rel = 'noopener noreferrer';
    launch.setAttribute('aria-description', 'Opens in a new tab.');
    walkthrough.append(launch);
    const steps = element('ol', 'pr-steps');
    for (const step of demo?.entries || []) {
      const item = element('li');
      item.append(element('strong', '', step.title), element('p', '', step.body));
      steps.append(item);
    }
    walkthrough.append(steps);
    visit.append(walkthrough, posterMaterials());

    const roles = section('roles', 'Your role');
    (byId.get('roles')?.entries || []).forEach((entry, index) => {
      const suffix = 'role-' + (index + 1);
      const row = element('details', 'pr-role');
      row.id = 'pr-' + suffix;
      const summary = element('summary');
      const [name, job] = entry.title.split(' · ');
      summary.append(element('span', 'pr-person', name));
      if (job) summary.append(element('span', 'pr-job', job));
      row.append(summary, roleGuide(entry));
      roles.append(row);
      destinations.set(suffix, summary);
      roleRows.push(row);
      summary.addEventListener('click', event => {
        event.preventDefault();
        const hash = row.open ? roomRoute + '/roles' : roomRoute + '/' + suffix;
        if (location.hash === hash) showDestination?.();
        else location.hash = hash;
      });
    });

    const evidence = section('evidence', 'Recorded results');
    const evidenceData = element('div', 'pr-data');
    evidence.append(evidenceData);
    function loadEvidence() {
      if (evidenceData.childElementCount) return;
      evidenceObserver?.disconnect();
      evidenceObserver = undefined;
      mountPresenterEvidence(evidenceData);
    }
    if (window.IntersectionObserver) {
      evidenceObserver = new IntersectionObserver(entries => {
        if (evidenceData.isConnected && entries.some(entry => entry.isIntersecting)) loadEvidence();
      }, {rootMargin: '160px 0px'});
      evidenceObserver.observe(evidence);
    } else loadEvidence();

    const qa = section('questions', 'Questions');
    const questions = byId.get('questions');
    if (questions) qa.append(questionsFor(questions.questions, true, topics));
    for (const id of ['story', 'architecture', 'setup']) {
      const topic = byId.get(id);
      if (!topic) continue;
      const row = element('details', 'pr-topic');
      row.id = 'pr-topic-' + topic.id;
      const summary = element('summary', '', topic.title);
      destinations.set(topic.id, summary);
      row.append(summary, element('p', 'pr-opening', topic.opening));
      if (topic.entries?.length) row.append(sectionEntries(topic.entries));
      if (topic.reference?.length) row.append(sectionEntries(topic.reference));
      qa.append(row);
    }

    function focusAt(target) {
      if (!target) return;
      if (!target.matches('a, button, summary, input, [tabindex]')) target.tabIndex = -1;
      target.focus({preventScroll: true});
      target.scrollIntoView({block: 'start'});
    }
    let pendingProof;
    function stopPending() { pendingProof = undefined; }
    for (const event of ['pointerdown', 'keydown', 'wheel', 'touchstart']) {
      shell.addEventListener(event, stopPending, {passive: true});
    }
    evidenceData.addEventListener('presenter-evidence-ready', () => {
      if (pendingProof?.isConnected && active && !document.hidden) {
        pendingProof.scrollIntoView({block: 'start'});
        stopPending();
      }
    }, {once: true});
    showDestination = () => {
      pendingProof = undefined;
      const suffix = location.hash.startsWith(roomRoute + '/') ? location.hash.slice(roomRoute.length + 1) : '';
      if (!suffix) {
        shell.querySelector('h1').focus({preventScroll: true});
        window.scrollTo(0, 0);
        return;
      }
      if (suffix === 'evidence' || suffix.startsWith('evidence/')) loadEvidence();
      if (suffix.startsWith('evidence/')) {
        const key = suffix === 'evidence/workflow' ? 'cases' : suffix.slice('evidence/'.length);
        const target = document.getElementById('pr-proof-' + key);
        if (target && evidence.contains(target)) {
          const detail = target.querySelector('details');
          if (detail) detail.open = true;
          pendingProof = target;
          focusAt(target);
          return;
        }
      }
      const target = destinations.get(suffix) || destinations.get('visit');
      if (target.matches('summary')) {
        if (roleRows.includes(target.parentElement)) {
          for (const role of roleRows) role.open = role === target.parentElement;
        } else target.parentElement.open = true;
      } else if (suffix === 'roles') {
        for (const role of roleRows) role.open = false;
      }
      focusAt(target);
    };
    shell.addEventListener('click', event => {
      const link = event.target.closest('a[href]');
      if (link && link.hash.startsWith(roomRoute + '/') && link.hash === location.hash) {
        event.preventDefault();
        showDestination();
      }
    });
    saveReading = () => ({
      route: location.hash,
      launcherFocused: document.activeElement === launch,
      search: shell.querySelector('#pr-find-question')?.value || '',
      evidenceLoaded: Boolean(evidenceData.childElementCount),
      expanded: [...shell.querySelectorAll('details')].map(item => item.open),
      top: window.scrollY
    });
    const saved = readingPlace;
    readingPlace = undefined;
    if (saved?.route === location.hash) {
      if (saved.evidenceLoaded) loadEvidence();
      const search = shell.querySelector('#pr-find-question');
      if (search && saved.search) { search.value = saved.search; search.dispatchEvent(new Event('input')); }
      shell.querySelectorAll('details').forEach((item, i) => { if (saved.expanded[i] !== undefined) item.open = saved.expanded[i]; });
      if (document.activeElement === document.body) {
        window.scrollTo(0, saved.top);
        if (saved.launcherFocused) launch.focus({preventScroll: true});
      }
    } else if (focusHeading || location.hash !== roomRoute) showDestination();
  }

  async function load(focusHeading = false) {
    const signal = start();
    waiting('Checking team access…');
    if (lockNeeded && !await revoke()) {
      if (!signal.aborted) recovery('Reconnect to finish locking the previous session.', load);
      return;
    }
    if (signal.aborted) return;
    try {
      readingSession = true;
      const response = await api('notes', {signal});
      if (signal.aborted) return;
      if (response.status === 401) { gate(); return; }
      if (!response.ok) { recovery(problem(response), load); return; }
      const data = await response.json();
      if (signal.aborted) return;
      if (!notesAreComplete(data)) {
        recovery('The notes could not be opened. Try again or ask the host to check the server.', load);
        return;
      }
      authenticated = true;
      if (document.hidden) {
        resume = true;
        clear();
        return;
      }
      display(data.topics, focusHeading === true);
      timer = setTimeout(() => {
        clear();
        request = new AbortController();
        gate('Your session ended. Enter the team password to reopen it.');
      }, data.expires_in * 1000);
    } catch {
      if (!signal.aborted) recovery('The team room could not connect. Check your connection and try again.', load);
    } finally {
      if (!signal.aborted) readingSession = false;
    }
  }

  function close() {
    if (!active) return;
    active = false;
    resume = false;
    readingPlace = undefined;
    const shouldLock = Boolean(authenticated || loginTask || lockNeeded || readingSession);
    authenticated = false;
    readingSession = false;
    clear();
    if (shouldLock) {
      lockNeeded = true;
      void revoke();
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (!active) return;
    if (document.hidden && authenticated) {
      resume = true;
      readingPlace = saveReading?.();
      clear();
    } else if (!document.hidden && resume) {
      resume = false;
      void load();
    }
  });

  return {
    open() {
      if (active) { showDestination?.(); return; }
      active = true;
      void load();
    },
    close
  };
}
