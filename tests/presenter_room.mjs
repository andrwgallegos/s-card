// Run against a local showcase server configured with the same test-only password.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium} from 'playwright';
import {checkPresenterEvidence} from './presenter_evidence.mjs';

const base = process.env.APP_URL || 'http://localhost:8680';
const password = process.env.SCARD_PRESENTER_PASSWORD;
if (!password) throw new Error('Set SCARD_PRESENTER_PASSWORD for the local test server and browser check.');

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_EXECUTABLE_PATH,
  headless: true
});
const context = await browser.newContext({viewport: {width: 320, height: 640}});
const page = await context.newPage();
const room = page.locator('#presenter-panel');
const field = room.getByLabel('Team password');
const notes = room.locator('#pr-visit-heading');
const jumps = room.getByRole('navigation', {name: 'Presenter notes sections'}).getByRole('link');
const sectionKeys = ['demo', 'roles', 'evidence', 'questions'];
const roomURL = new URL('/#presentation/team', base).href;
const errors = [];
page.on('pageerror', error => errors.push(error.name));

async function enter() {
  await field.fill(password);
  await room.getByRole('button', {name: 'Sign in'}).click();
  await notes.waitFor();
}

async function fits() {
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  assert.ok(fits, 'Presenter view must fit within the viewport');
}

function logoutResponse(response) {
  return new URL(response.url()).pathname === '/api/presenter/logout' &&
    response.request().method() === 'POST' && response.status() === 204;
}

// Headless Chromium keeps popup windows visible. Exercise the room's tab-hide
// handler explicitly, including its real reauthentication request on return.
async function setNotesHidden(hidden) {
  await page.evaluate(isHidden => {
    if (isHidden) Object.defineProperty(document, 'hidden', {configurable: true, value: true});
    else delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
}

try {
  await page.goto(roomURL);
  await field.waitFor();
  assert.equal(await jumps.count(), 0);
  await fits();

  // Exercise the rate-limit UI without issuing failed sign-in attempts.
  await page.route('**/api/presenter/login', route => route.fulfill({
    status: 429, headers: {'Retry-After': '70'}, body: ''
  }));
  await field.fill('test-input');
  await room.getByRole('button', {name: 'Sign in'}).click();
  await room.getByText('Too many attempts. Try again in 2 min.').waitFor();
  assert.equal(await field.inputValue(), '');
  await page.unroute('**/api/presenter/login');

  const [privateResponse] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/presenter/notes' && response.status() === 200),
    enter()
  ]);
  const {topics} = await privateResponse.json();
  const topicById = Object.fromEntries(topics.map(topic => [topic.id, topic]));
  const roleRows = room.locator('#pr-roles > details');
  const visit = room.locator('#pr-visit');
  const qa = room.locator('#pr-questions');
  const demoSection = visit.getByRole('region', {name: 'Live demo'});
  const demo = demoSection.getByRole('link', {name: 'Run ringtone demo', exact: true});
  const demoJump = room.getByRole('navigation', {name: 'Presenter notes sections'}).getByRole('link', {name: 'Live demo'});
  assert.deepEqual(await room.locator('.pr-manual > section').evaluateAll(nodes => nodes.map(n => n.id)),
    ['pr-visit', 'pr-roles', 'pr-evidence', 'pr-questions']);
  assert.equal(await jumps.count(), sectionKeys.length);
  assert.equal(await room.getByRole('tablist').count(), 0);
  assert.equal(await room.getByRole('combobox').count(), 0);
  assert.equal(await roleRows.count(), topicById.roles.entries.length);
  assert.equal(await room.locator('.pr-manual a:visible[href="#explorer/ringtones"]').count(), 1);
  assert.equal(await room.locator('#pr-topic-pitch p').count(), topicById.pitch.entries.length);
  assert.equal(await room.locator('#pr-topic-demo .pr-steps > li').count(), topicById.demo.entries.length);
  assert.equal(await room.locator('.pr-materials a:visible').count(), 0, 'Secondary files start closed');
  await page.setViewportSize({width:320, height:640});
  assert.equal(await page.evaluate(() => window.scrollY), 0, 'Fresh sign-in starts with the whole site heading visible');
  assert.ok(await demoJump.evaluate(link => link.getBoundingClientRect().bottom <= innerHeight));
  assert.equal(await demo.evaluate(link => link.previousElementSibling.id), 'pr-demo-heading');
  assert.ok(await room.locator('.pr-speech p').first().evaluate(p => p.getBoundingClientRect().top < innerHeight));
  assert.equal(await room.locator('#pr-proof-spark').count(), 0, 'Signing in for the pitch does not download result tables');
  assert.equal(await room.locator('.pr-top a').count(), 0, 'Public Presentation link lives in the main header');
  await demoJump.click();
  await page.waitForFunction(() => document.activeElement.id === 'pr-demo-heading');
  const [publicDemo] = await Promise.all([page.waitForEvent('popup'), demo.click()]);
  assert.equal(new URL(publicDemo.url()).hash, '#explorer/ringtones');
  const publicTopic = publicDemo.locator('#explorer-query');
  await publicDemo.locator('#explorer-summary-title').waitFor();
  assert.match(await publicTopic.inputValue(), /ringtone/i);
  assert.ok(await publicTopic.isEditable());
  await publicDemo.close();
  await page.bringToFront();
  await demo.waitFor();
  assert.equal(new URL(page.url()).hash, '#presentation/team/demo');
  await demo.focus();
  const readingTop = await page.evaluate(() => window.scrollY);
  await setNotesHidden(true);
  assert.equal(await room.textContent(), '', 'Private notes clear while the tab is hidden');
  await setNotesHidden(false);
  await demo.waitFor();
  assert.ok(await demo.evaluate(link => link === document.activeElement), 'Focus returns to the demo launcher');
  assert.equal(await page.evaluate(() => window.scrollY), readingTop);
  await page.keyboard.press('Tab');
  assert.ok(await visit.locator('.pr-materials > summary').evaluate(summary => summary === document.activeElement),
    'Tab continues to the backup materials after the launcher');

  await demo.focus();
  await setNotesHidden(true);
  let receiveRequest;
  const nextRequest = new Promise(resolve => { receiveRequest = resolve; });
  await page.route('**/api/presenter/notes', receiveRequest, {times: 1});
  await setNotesHidden(false);
  const held = await nextRequest;
  const mainPresentation = page.getByRole('navigation', {name: 'Main navigation'}).getByRole('link', {name: 'Presentation'});
  await mainPresentation.focus();
  const headerTop = await page.evaluate(() => window.scrollY);
  await held.continue();
  await demo.waitFor();
  assert.ok(await mainPresentation.evaluate(link => link === document.activeElement),
    'A delayed response respects the control the user moved to');
  assert.equal(await page.evaluate(() => window.scrollY), headerTop);
  await page.goBack();
  await page.waitForFunction(() => document.activeElement.matches('.pr-top h1'));
  assert.equal(page.url(), roomURL);
  await checkPresenterEvidence(page, enter);
  await page.goto(roomURL + '/evidence/workflow');
  await page.waitForFunction(() => document.activeElement.id === 'pr-proof-cases');
  await room.locator('#pr-proof-cases tbody').waitFor();
  assert.equal(await room.locator('#pr-proof-workflow').count(), 0);
  assert.equal(await room.locator('#pr-proof-cases details').evaluate(row => row.open), true);
  await page.goto(roomURL);
  const opening = topicById.roles.entries[0].guide.responsibility;
  const storage = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  assert.ok(!storage.includes(opening) && !storage.includes(password), 'Private content must stay out of web storage');
  for (const width of [1280, 768, 390, 320]) {
    await page.setViewportSize({width, height: 750});
    for (const key of sectionKeys) {
      await room.locator('.pr-contents a[href$="/' + key + '"]').click();
      await page.waitForFunction(id => document.activeElement.id === 'pr-' + id + '-heading', key);
      if (key === 'demo') {
        assert.ok(await demo.evaluate(link => {
          const rect = link.getBoundingClientRect();
          const nav = document.querySelector('.pr-contents').getBoundingClientRect();
          return rect.top >= nav.bottom && rect.bottom <= innerHeight && rect.height >= 44;
        }), 'The demo launch is visible below the private navigation after one tap');
      }
      await fits();
    }
  }
  await room.locator('.pr-contents a[href$="/roles"]').click();
  for (let i = 0; i < topicById.roles.entries.length; i++) {
    const sourceRole = topicById.roles.entries[i];
    const row = roleRows.nth(i);
    await row.locator('summary').click();
    await page.waitForFunction(id => document.querySelector('#pr-role-' + id).open, i + 1);
    assert.equal(new URL(page.url()).hash, '#presentation/team/role-' + (i + 1));
    assert.equal(await row.getByText(sourceRole.guide.responsibility, {exact: true}).isVisible(), true);
    assert.equal(await row.locator('.pr-example > li').count(), sourceRole.guide.walkthrough.length);
    assert.equal(await row.getByRole('link').count(), 1, 'One direct result link per role');
    assert.equal(await row.getByText(sourceRole.guide.answer, {exact: true}).isVisible(), true);
    const internalSource = sourceRole.guide.evidence.find(link => link.href.includes('/team/evidence/'));
    const link = row.getByRole('link', {name: internalSource.label, exact:true});
    const target = internalSource.href.split('/').pop();
    await link.click();
    const table = room.locator('#pr-proof-' + target + ' table');
    await table.waitFor();
    await page.waitForFunction(key => document.activeElement.id === 'pr-proof-' + key, target);
    assert.equal(context.pages().length, 1, 'Role evidence opens on this phone in this room');
    await page.goBack();
    await page.waitForFunction(id => document.querySelector('#pr-role-' + id).open &&
      document.activeElement === document.querySelector('#pr-role-' + id + ' > summary'), i + 1);
    assert.equal(await rolesOpen(), 1);
  }
  async function rolesOpen() { return room.locator('#pr-roles > details[open]').count(); }
  await room.locator('.pr-contents a[href$="/questions"]').click();
  const search = qa.getByRole('searchbox', {name: 'Find a question'});
  const visibleQuestions = qa.locator('.pr-answers > details:visible');
  const allQuestions = topicById.questions.questions.length;
  assert.equal(await visibleQuestions.count(), Math.min(allQuestions, 6));
  if (allQuestions > 6) await qa.getByRole('button', {name: /^Show all .+ questions/}).click();
  assert.equal(await visibleQuestions.count(), allQuestions);
  await search.fill('nothingshouldmatchthis');
  await qa.getByText('No questions match.', {exact: false}).waitFor();
  await search.fill(topicById.questions.questions[0].question);
  assert.ok(await visibleQuestions.count() > 0);
  await search.fill('ExAIS');
  const trainingQuestion = topicById.questions.questions.find(item => item.source?.href.endsWith('/evidence/training'));
  const trainingAnswer = visibleQuestions.filter({hasText: trainingQuestion.question});
  await trainingAnswer.locator('summary').click();
  assert.ok(await trainingAnswer.getByText(trainingQuestion.answer, {exact: true}).isVisible());
  await trainingAnswer.getByRole('link').click();
  const training = room.locator('#pr-proof-training');
  await page.waitForFunction(() => document.activeElement.id === 'pr-proof-training');
  await training.locator('tbody').waitFor();
  const modelRows = await training.locator('tbody tr').evaluateAll(rows => rows.map(row =>
    Array.from(row.cells, cell => cell.textContent)));
  assert.deepEqual(modelRows, [['Current second opinion', '731', '442'], ['Offline candidate', '800', '574']]);
  assert.match(await training.innerText(), /2,050 ordinary texts/);
  const raw = training.getByRole('link', {name:'Download the recorded test (JSON)'});
  const stored = await readFile(new URL('../evidence/showcase/character-transfer-exais-v2.json', import.meta.url));
  const record = await context.request.get(new URL(await raw.getAttribute('href'), base).href);
  assert.ok(record.ok() && (await record.body()).equals(stored), 'The downloadable record matches the canonical evaluation file.');
  await fits();
  await page.goBack();
  await page.waitForFunction(() => document.activeElement.id === 'pr-questions-heading');
  await qa.getByRole('button', {name: 'Clear search'}).click();
  assert.equal(await visibleQuestions.count(), allQuestions);
  const deeper = topicById.questions.questions.find(item => item.detail && item.source);
  await search.fill(deeper.question);
  const answer = visibleQuestions.filter({has: page.getByText(deeper.question, {exact: true})});
  await answer.locator(':scope > summary').click();
  assert.equal(await answer.getByText(deeper.answer, {exact:true}).isVisible(), true);
  assert.equal(await answer.getByText(deeper.detail, {exact:true}).isVisible(), true);
  assert.equal(await answer.getByRole('link').count(), 1);
  await search.fill(deeper.detail.split(/\s+/).slice(-4).join(' '));
  assert.equal(await answer.isVisible(), true);
  const sourceRole = topicById.roles.entries[0];
  await search.fill(sourceRole.title);
  await qa.locator('.pr-related').getByRole('link', {name: sourceRole.title}).click();
  await roleRows.first().locator('.pr-role-body').getByText(sourceRole.guide.responsibility, {exact: true}).waitFor();
  await fits();
  for (const key of ['story', 'architecture', 'setup'].filter(id => topicById[id])) {
    const practice = qa.locator('#pr-topic-' + key);
    await practice.locator('summary').click();
    assert.equal(await practice.getByText(topicById[key].opening, {exact:true}).isVisible(), true);
    await practice.locator('summary').click();
  }
  await demoJump.click();
  assert.equal(await demo.getAttribute('href'), '#explorer/ringtones');
  assert.equal(await demo.getAttribute('target'), '_blank');
  await visit.locator('.pr-materials > summary').click();
  const poster = await context.request.get(await visit.getByRole('link', {name: 'Open poster (PDF)'}).getAttribute('href'));
  assert.ok(poster.ok() && poster.headers()['content-type'] === 'application/pdf');
  for (const link of await visit.locator('a[download]').all()) {
    const file = await context.request.get(new URL(await link.getAttribute('href'), base).href);
    assert.ok(file.ok(), 'The named backup is included in the running site');
    assert.ok(['video/mp4', 'image/png'].includes(file.headers()['content-type']));
    assert.ok((await file.body()).byteLength > 1000);
  }
  await Promise.all([page.waitForResponse(logoutResponse), page.getByRole('navigation', {name: 'Main navigation'}).getByRole('link', {name:'Presentation'}).click()]);
  assert.equal(new URL(page.url()).hash, '#presentation');
  assert.equal(await room.textContent(), '');
  await page.goBack();
  await field.waitFor();
  assert.equal(await jumps.count(), 0, 'Returning from the visitor screen must require sign-in');

  await page.goto(roomURL + '/role-1');
  await enter();
  await roleRows.first().locator('.pr-role-body').waitFor();
  await page.reload();
  await field.or(notes).waitFor();
  if (await field.isVisible()) await enter();
  await roleRows.first().locator('.pr-role-body').waitFor();
  const second = await context.newPage();
  await second.goto(roomURL);
  await second.locator('#pr-visit-heading').waitFor();
  await Promise.all([page.waitForResponse(logoutResponse), room.getByRole('button', {name: 'Lock', exact:true}).click()]);
  await field.waitFor();
  await second.getByLabel('Team password').waitFor();
  await second.close();
  assert.equal(await jumps.count(), 0);

  // The server owns the actual session lifetime. Shorten its response for the UI test.
  await page.route('**/api/presenter/notes', async route => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({response});
    const data = await response.json();
    await route.fulfill({response, json: {...data, expires_in: 1}});
  });
  await enter();
  await field.waitFor();
  assert.equal(await jumps.count(), 0, 'An expired presenter window must remove all notes');
  assert.deepEqual(errors, [], 'Presenter actions must not raise browser exceptions');
  console.log('Presenter notes passed the pitch-first phone opening, live steps, role-to-result navigation, same-room records, direct sign-in and Back, search, backup downloads, lock and expiry at phone and desktop widths.');
} finally {
  await browser.close();
}
