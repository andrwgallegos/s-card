// The short poster demonstration must work on a fresh phone and on the booth laptop.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium} from 'playwright';

const base = process.env.APP_URL || 'http://localhost:8680';
const fixedQuestion = 'Show public messages that advertise ringtones.';
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE_PATH});

async function checkEmptyDemo(page) {
  await page.getByRole('heading', {level:1, name:'Demonstration', exact:true}).waitFor();
  const field = page.getByRole('textbox', {name:'Text message', exact:true});
  await field.waitFor();
  assert.equal(await field.inputValue(), '');
  assert.equal(await page.locator('.visit-output[data-verdict]:visible').count(), 0);
}

async function checkRingtoneEditor(page) {
  const query = page.locator('#explorer-query');
  assert.equal(await query.inputValue(), fixedQuestion);
  assert.ok(await query.isEditable());
  assert.equal(await page.getByRole('button', {name:'Ringtone offers', exact:true}).getAttribute('aria-pressed'), 'true');
  assert.ok(await query.evaluate(input => {
    const box = input.getBoundingClientRect();
    return box.top >= 0 && box.bottom <= innerHeight && !document.querySelector('#explorer-summary').contains(document.activeElement);
  }), 'The public query remains on screen after its first result arrives.');
}

// A teammate looks up the evidence on their phone while a visitor keeps a
// distinct message and result open on the showcase laptop.
async function checkTwoDeviceRound(password) {
  const laptop = await browser.newContext({viewport: {width: 1280, height: 800}});
  const phone = await browser.newContext({viewport: {width: 320, height: 640}});
  try {
    const visitor = await laptop.newPage();
    const presenter = await phone.newPage();
    const guestDraft = 'Can we meet at the library? This is visitor practice line 0241.';
    const leaked = [];
    laptop.on('request', request => {
      if ((request.url() + (request.postData() || '')).includes('0241')) leaked.push(request.url());
    });
    await visitor.goto(base);
    await visitor.getByRole('navigation', {name:'Main navigation'}).getByRole('link', {name:'Presentation', exact:true}).click();
    await checkEmptyDemo(visitor);
    await visitor.getByRole('button', {name:'Prize offer', exact:true}).click();
    await visitor.locator('#visit-verdict').filter({hasText:'Likely spam'}).waitFor();
    assert.match(await visitor.locator('#visit-message').inputValue(), /prize/i);
    assert.ok(await visitor.locator('.visit-signals mark').count() > 0, 'The sample shows why the words were flagged.');
    assert.equal(await visitor.locator('a[href="#explorer/ringtones"]:visible').count(), 1);
    assert.equal(await visitor.getByRole('link', {name:'Presenter notes', exact:true}).count(), 1);
    await visitor.getByRole('button', {name:'Clear', exact:true}).click();
    await visitor.locator('#visit-message').fill(guestDraft);
    await visitor.locator('.visit-run').click();
    await visitor.locator('.visit-output[data-verdict]').waitFor();
    const originalVerdict = await visitor.locator('#visit-verdict').innerText();

    await presenter.goto(base + '/#presentation');
    await presenter.getByRole('link', {name:'Presenter notes', exact:true}).click();
    await presenter.getByLabel('Team password').fill(password);
    await presenter.locator('#presenter-panel form button[type="submit"]').click();
    await presenter.locator('#pr-visit').waitFor();
    assert.deepEqual(await presenter.locator('#pr-visit, #pr-roles, #pr-evidence').evaluateAll(items => items.map(item => item.id)),
      ['pr-visit','pr-roles','pr-evidence'], 'The speaking workflow comes first on a phone.');
    const [publicDemo] = await Promise.all([
      phone.waitForEvent('page'), presenter.locator('#pr-visit a[href="#explorer/ringtones"]').click()
    ]);
    await publicDemo.locator('.explorer-citation').first().waitFor();
    await checkRingtoneEditor(publicDemo);
    await publicDemo.getByRole('link', {name:'Back to presentation', exact:true}).click();
    await checkEmptyDemo(publicDemo);
    await publicDemo.close();
    await presenter.locator('#pr-visit').waitFor();
    assert.equal((await phone.request.get(base + '/api/presenter/notes')).status(), 200);
    await presenter.goto(base + '/#presentation/team/evidence/spark');
    const proof = presenter.locator('#pr-proof-spark');
    await proof.locator('details > summary').waitFor();
    const stats = (await (await phone.request.get(base + '/public/spark-results.json')).json()).default_metrics;
    const headline = await proof.locator('.pr-proof-number').innerText();
    assert.ok(headline.includes(String(stats.tp)) && headline.includes(String(stats.tp + stats.fn)),
      'The phone shows the same caught/total result as the released test.');
    const raw = proof.locator('details').first();
    if (!await raw.evaluate(details => details.open)) await raw.locator('summary').click();
    assert.ok((await raw.innerText()).includes(String(stats.fn)), 'Show the underlying missed spam count directly in the room.');
    assert.equal(phone.pages().length, 1, 'Evidence must be inspectable without leaving the room.');
    assert.equal((await phone.request.get(base + '/api/presenter/notes')).status(), 200);
    assert.equal((await laptop.request.get(base + '/api/presenter/notes')).status(), 401);
    await presenter.goto(base + '/#presentation/team/evidence/workflow');
    await presenter.locator('#pr-proof-cases details[open] table').waitFor();
    assert.equal(await presenter.locator('#pr-proof-workflow').count(), 0, 'A previous workflow bookmark opens the recorded outcomes.');
    await presenter.getByRole('button', {name:'Lock', exact:true}).click();
    await presenter.getByLabel('Team password').waitFor();
    assert.equal((await phone.request.get(base + '/api/presenter/notes')).status(), 401);
    assert.equal(await visitor.locator('#visit-message').inputValue(), guestDraft);
    assert.equal(await visitor.locator('#visit-verdict').innerText(), originalVerdict);
    assert.equal(new URL(visitor.url()).hash, '#presentation');
    assert.deepEqual(leaked, []);
  } finally {
    await Promise.all([phone.close(), laptop.close()]);
  }
}

// Page scroll width alone cannot detect a child pushed outside an overflow-hidden
// panel. Check the box, the painted words and the center hit target for each option.
async function checkFilterLayout(page, width) {
  await page.setViewportSize({width, height: 844});
  const settings = page.locator('.visit-options');
  if (!await settings.evaluate(details => details.open)) {
    await settings.locator('summary').click();
  }
  const options = page.locator('.visit-settings label');
  assert.equal(await options.count(), 2);
  for (const option of await options.all()) {
    await option.scrollIntoViewIfNeeded();
    const result = await option.evaluate(label => {
      const output = label.closest('.visit-output').getBoundingClientRect();
      const box = label.getBoundingClientRect();
      const lineHeight = parseFloat(getComputedStyle(label).lineHeight);
      const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
      const painted = [];
      while (walker.nextNode()) {
        if (!walker.currentNode.textContent.trim()) continue;
        const words = document.createRange();
        words.selectNodeContents(walker.currentNode);
        painted.push(...words.getClientRects());
      }
      const inside = (child, parent) =>
        child.width > 0 && child.height > 0 && child.left >= parent.left - 1 &&
        child.right <= parent.right + 1 && child.top >= parent.top - 1 && child.bottom <= parent.bottom + 1;
      const visibleText = painted.length > 0 && painted.every(rect => {
        const center = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
        return inside(rect, box) && inside(rect, output) && label.contains(center);
      });
      const radio = label.querySelector('input').getBoundingClientRect();
      return {name: label.textContent.trim(), visibleText, fits: inside(box, output) && inside(radio, box),
        compact: box.height > 0 && box.height <= lineHeight * 4};
    });
    assert.ok(result.visibleText && result.fits && result.compact,
      width + 'px filtering choice must remain readable and clickable: ' + JSON.stringify(result));
    await option.click();
  }
}

try {
  const page = await browser.newPage({viewport: {width: 320, height: 640}});
  page.setDefaultTimeout(10000);
  const posts = [];
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/api/explorer/ask') posts.push(request.postDataJSON());
  });

  await page.goto(base + '/#check');
  const draft = 'A private practice draft, kept on the device.';
  await page.locator('#message').fill(draft);
  await page.getByRole('navigation', {name:'Main navigation'}).getByRole('link', {name:'Presentation', exact:true}).click();
  await checkEmptyDemo(page);
  await page.getByRole('button', {name:'Prize offer', exact:true}).click();
  await page.locator('#visit-verdict').filter({hasText:'Likely spam'}).waitFor();
  assert.ok(await page.locator('.visit-signals mark').count() > 0);
  await page.getByRole('button', {name:'Get a second opinion', exact:true}).click();
  await page.locator('.visit-second-result').filter({hasText:/Character model ·/i}).waitFor();
  assert.equal(await page.locator('#visit-verdict').innerText(), 'Likely spam');
  await page.locator('#visit-message').fill(draft);
  await page.locator('.visit-run').click();
  await page.locator('.visit-output[data-verdict]').waitFor();
  await page.locator('#public-presentation a[href="#explorer/ringtones"]').click();
  const cite = page.locator('.explorer-citation').first();
  await cite.waitFor();
  await checkRingtoneEditor(page);
  assert.equal(posts.length, 1, 'One preset navigation submits one public request.');
  assert.equal(posts[0].question, fixedQuestion);
  assert.equal(posts[0].summary_mode, 'extractive');
  assert.equal(posts[0].label, 'all');
  assert.equal(await page.locator('#explorer-query').inputValue(), fixedQuestion);
  assert.equal(await page.locator('.explorer-citation:visible').count(), 1, 'The guided example starts with one quotation.');
  await cite.click();
  const card = page.locator('.explorer-card').first();
  assert.ok(await card.evaluate(source => {
    const action = source.querySelector('button').getBoundingClientRect();
    return document.activeElement === source && action.top >= 0 && action.bottom <= innerHeight;
  }), 'Opening the citation focuses the correct card with its next action visible.');
  const [resolved] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname.startsWith('/api/explorer/messages/')),
    card.getByRole('button', {name:'Compare with Spark'}).click()
  ]);
  const record = await resolved.json();
  assert.equal(record.source_row, 2549);
  assert.equal(record.label, 'spam');
  await card.getByText('Corpus label: Spam · Spark decision: Spam').waitFor();
  assert.ok(await card.locator('.source-comparison').evaluate(result => {
    const reading = result.firstElementChild.getBoundingClientRect();
    return document.activeElement === result && reading.top >= 0 && reading.bottom <= innerHeight;
  }), 'After comparison the reader can immediately see and hear the two labels.');
  assert.equal(await page.getByRole('link', {name:'Back to presentation', exact:true}).getAttribute('href'), '#presentation');
  await card.getByText('What Spark scored').click();
  assert.ok((await card.innerText()).includes('0.859'), 'Inspect the score for the displayed SQL row.');

  for (const [width, height] of [[320,640], [375,667], [390,844], [844,390], [1280,800]]) {
    await page.setViewportSize({width,height});
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 1, 'Source comparison overflows at ' + width + 'px.');
  }

  // The poster shortcut must keep the personal checker draft out of public requests.
  assert.ok(posts.every(post => post.question === fixedQuestion && !JSON.stringify(post).includes(draft)));
  await card.getByRole('button', {name:'Back to quotation'}).click();
  const revised = 'Show public texts about meeting for lunch.';
  await page.locator('#explorer-query').fill(revised);
  assert.equal(await page.getByRole('button', {name:'Ringtone offers', exact:true}).getAttribute('aria-pressed'), 'false');
  assert.equal(await page.locator('.explorer-citation:visible').count(), 0);
  await page.locator('#explorer-search').click();
  await cite.waitFor();
  assert.equal(posts.at(-1).question, revised);
  await page.getByRole('link', {name:'Back to presentation', exact:true}).click();
  await checkEmptyDemo(page);
  await page.goto(base + '/#check');
  assert.equal(await page.locator('#message').inputValue(), draft);

  await page.route('**/api/explorer/ask', route => route.fulfill({status:503, body:'Unavailable'}));
  await page.goto(base + '/#explorer/ringtones');
  await page.locator('#explorer-status.error').waitFor();
  assert.equal(await page.locator('#explorer-query').inputValue(), fixedQuestion);
  await page.unroute('**/api/explorer/ask');
  await page.getByRole('button', {name:'Search public examples'}).click();
  await cite.waitFor();
  assert.equal(posts.length, 4, 'The preset, edited public search, failed preset and manual retry each issue one request.');

  for (const [name, mime] of [['ringtone-demo.mp4', 'video/mp4'], ['source-comparison.png', 'image/png']]) {
    const response = await page.request.get(base + '/public/demo-backup/' + name);
    assert.equal(response.status(), 200);
    assert.equal(response.headers()['content-type'].split(';')[0], mime);
    const checkedIn = await readFile(new URL('../evidence/sprint5/' + name, import.meta.url));
    assert.ok((await response.body()).equals(checkedIn), name + ' must match the offline copy.');
  }
  await page.goto(base + '/#presentation/models');
  await page.getByText('When the readers disagree', {exact:true}).click();
  await page.getByRole('link', {name:'Compare a pickup notice'}).click();
  await page.locator('.visit-second-result').filter({hasText:/Needs a closer look/i}).waitFor();
  assert.equal(await page.locator('#visit-verdict').innerText(), 'Looks legitimate', 'A requested comparison preserves the original word-model verdict.');
  assert.equal(await page.locator('#visit-message').inputValue(), 'Your order is ready for pickup.');
  assert.equal(await page.locator('.visit-kicker').innerText(), 'Pickup notice · example');
  assert.match(await page.locator('.visit-second-result').innerText(), /readers disagree/i);
  await page.getByRole('button', {name:'Clear', exact:true}).click();
  assert.equal(await page.locator('#visit-message').inputValue(), '');
  await page.goto(base + '/#presentation');
  await page.locator('.visit-samples').getByRole('button', {name:'Prize offer'}).click();
  await page.locator('.visit-prefs input:checked').waitFor({state: 'attached'});
  for (const width of [320, 390, 844, 1280]) await checkFilterLayout(page, width);
  // If a visitor opens Help during the preset lookup, the arriving quotations
  // must stay available without moving focus out of their dialog.
  let releaseSearch, sawSearch;
  const responseCanContinue = new Promise(resolve => {releaseSearch = resolve;});
  const presetStarted = new Promise(resolve => {sawSearch = resolve;});
  await page.route('**/api/explorer/ask', async route => {
    sawSearch();
    await responseCanContinue;
    await route.continue();
  }, {times:1});
  await page.goto(base + '/#explorer/ringtones');
  await presetStarted;
  try {
    await page.getByRole('button', {name:'Help', exact:true}).click();
  } finally {
    releaseSearch();
  }
  await cite.waitFor({state:'attached'});
  assert.ok(await page.locator('#help-dialog').evaluate(dialog => dialog.open && dialog.contains(document.activeElement)));
  await page.keyboard.press('Escape');
  if (process.env.SCARD_PRESENTER_PASSWORD) await checkTwoDeviceRound(process.env.SCARD_PRESENTER_PASSWORD);
  assert.deepEqual(errors, []);
  console.log('Poster round passed: fixed public query, source and Spark score, mobile fit, retry, and both downloadable backups.');
} finally {
  await browser.close();
}
