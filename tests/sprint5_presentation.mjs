// Run against the complete Sprint 5 release with its bundled public data.
import assert from 'node:assert/strict';
import {chromium} from 'playwright';

const base = process.env.APP_URL || 'http://localhost:8680';
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROMIUM_EXECUTABLE_PATH,
});
const privateDraft = 'SYNTHETIC_PRIVATE_PRESENTATION_9140';
const guestDraft = 'VISITOR_PRIVATE_TEST_23861';

async function assertFits(page, label) {
  const sizes = await page.evaluate(() => ({
    content: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  assert.ok(sizes.content <= sizes.viewport + 1,
    label + ' overflows: ' + sizes.content + 'px at ' + sizes.viewport + 'px');
}

async function checkDelayedVerdict(interaction) {
  const page = await browser.newPage({viewport: {width:320, height:640}, reducedMotion:'reduce'});
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  await page.route('**/public/model.json', async route => { await pending; await route.continue(); });
  try {
    await page.goto(base, {waitUntil:'domcontentloaded'});
    await page.getByRole('navigation', {name:'Main navigation'}).getByRole('link', {name:'Presentation', exact:true}).click();
    const field = page.locator('#visit-message');
    const verdict = page.locator('#visit-verdict');
    await field.fill(guestDraft);
    await page.locator('.visit-run').click();
    await page.getByText('Loading the local checker…').waitFor();
    let previousTop;
    const article = page.locator('.ex-reference');
    if (interaction === 'edit') {
      // A reader can place their cursor before deciding what to change.
      await field.click();
    } else {
      await page.mouse.move(300, 550);
      await page.mouse.wheel(0, 550);
      await page.waitForFunction(() => document.querySelector('.ex-reference').getBoundingClientRect().top < innerHeight / 2);
      previousTop = (await article.boundingBox()).y;
    }
    release();
    await verdict.waitFor({state:'attached'});
    assert.equal(await field.inputValue(), guestDraft, 'The exact private draft survives the delayed model response.');
    assert.equal(await verdict.evaluate(heading => heading === document.activeElement), false, 'Late results do not take back keyboard focus.');
    if (interaction === 'edit') {
      assert.ok(await field.evaluate(input => input === document.activeElement));
    } else {
      assert.ok(Math.abs((await article.boundingBox()).y - previousTop) < 2, 'The public article stays in place when a result arrives above it.');
    }
  } finally {
    release();
    await page.close();
  }
}

async function testViewport(width, height) {
  const context = await browser.newContext({viewport: {width, height}, reducedMotion: 'reduce'});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const leakedDraft = [];
  page.on('request', request => {
    if ([privateDraft, guestDraft].some(marker => (request.url() + (request.postData() || '')).includes(marker))) {
      leakedDraft.push(request.method());
    }
  });
  const shell = page.locator('#showcase-panel');
  const topic = shell.locator('#ex-current-topic');
  const field = topic.locator('#visit-message');
  const isPhone = width <= 720;
  const reading = topic.locator('#visit-verdict');
  const gotoSection = async slug => {
    await page.evaluate(value => { location.hash = '#presentation/' + value; }, slug);
    await page.waitForURL('**/#presentation/' + slug);
  };

  try {
    await page.goto(base);
    await page.locator('#message').fill(privateDraft);

    await page.getByRole('navigation', {name:'Main navigation'}).getByRole('link', {name:'Presentation', exact:true}).click();
    await field.waitFor({state:'attached'});
    assert.equal(await page.evaluate(() => document.activeElement.id), 'showcase-title', 'Navigation announces the Demonstration heading.');
    assert.equal(await shell.getByRole('tablist').count(), 0, 'No nested presentation tabs');
    assert.equal(await topic.getByRole('combobox').count(), 0, 'One continuous public workflow on every screen');
    const focusView = shell.getByRole('button', {name:'Focus view', exact:true});
    if (!isPhone) {
      await focusView.click();
      await shell.getByRole('button', {name:'Exit focus view', exact:true}).waitFor();
      assert.equal(await shell.getByRole('link', {name:'Presenter notes'}).getAttribute('href'), '#presentation/team');
      await page.keyboard.press('Escape');
      assert.ok(await focusView.evaluate(el => el === document.activeElement));
    }
    await shell.getByRole('heading', {name:'Demonstration', exact:true}).waitFor();
    assert.equal(await field.inputValue(), '');
    assert.equal(await field.isVisible(), true);
    assert.equal(await field.evaluate(input => input === document.activeElement), false, 'Opening the demonstration does not summon a keyboard.');
    assert.equal(await reading.count(), 0, 'No placeholder or sample verdict before the visitor acts.');
    assert.equal(await shell.getByRole('link', {name:'Presenter notes'}).count(), 1);
    const demo = topic.getByRole('link', {name:'Run ringtone demo'});
    assert.equal(await demo.getAttribute('href'), '#explorer/ringtones');
    const prize = topic.getByRole('button', {name:'Prize offer', exact:true});
    await page.evaluate(() => window.scrollTo(0, 0));
    for (const control of [field, topic.getByRole('button', {name:'Check message'}), prize]) {
      const rect = await control.boundingBox();
      assert.ok(rect && rect.y >= 0 && rect.y + rect.height <= height, 'The blank editor, check action and sample are visible on entry');
    }
    await prize.click();
    await reading.filter({hasText:'Likely spam'}).waitFor();
    assert.ok(await reading.evaluate(heading => heading === document.activeElement), 'An uninterrupted check focuses its completed verdict.');
    assert.equal(await field.isVisible(), true, 'The original field stays available beside or above the verdict.');
    const readyText = await field.inputValue();
    assert.ok(readyText.includes('FREE cash prize'));
    const quote = topic.locator('.visit-quote');
    assert.equal(await quote.textContent(), readyText);
    assert.equal(await quote.locator('mark').count(), 3, 'The chosen example has its model influences highlighted');
    if (isPhone) {
      for (const visible of [field, reading, quote]) {
        const rect = await visible.boundingBox();
        assert.ok(rect && rect.y >= 0 && rect.y + rect.height <= height + 1, 'The field, verdict and sample reasons share the phone viewport after a check.');
      }
    }
    await topic.getByRole('button', {name:'Lunch plans', exact:true}).click();
    await reading.filter({hasText:'Looks legitimate'}).waitFor();
    await topic.getByRole('button', {name:'Number only', exact:true}).click();
    await reading.filter({hasText:'Needs a closer look'}).waitFor();
    assert.match(await topic.locator('.visit-why').innerText(), /number by itself/i);
    await topic.getByRole('button', {name:'Clear', exact:true}).click();
    await field.fill('645');
    await field.press('Control+Enter');
    await reading.filter({hasText:'Needs a closer look'}).waitFor();
    assert.equal(await topic.locator('.visit-kicker').textContent(), 'Your result', 'Typing the same text as a sample preserves visitor ownership.');
    await topic.getByRole('button', {name:'Edit this text'}).click();
    assert.equal(await field.inputValue(), '645');
    await field.fill('I will meet you at the library after lunch. ' + guestDraft);
    assert.equal(await reading.count(), 0, 'An edit removes the previous reading until the visitor checks it again.');
    await field.press('Control+Enter');
    await reading.filter({hasText:'Looks legitimate'}).waitFor();
    if (isPhone) {
      assert.equal(await field.isVisible(), true);
      await topic.getByRole('button', {name:'Edit this text'}).click();
      assert.ok((await field.inputValue()).includes(guestDraft));
      assert.ok(await field.evaluate(el => el === document.activeElement));
      await field.press('Control+Enter');
    }
    const target = topic.getByRole('button', {name:'Get a second opinion'});
    if (width === 320) {
      const code = '**/character-model.mjs';
      await page.route(code, route => route.fulfill({status:503, contentType:'text/plain', body:'Temporarily unavailable'}));
      await target.click();
      await topic.getByText(/character model could not load/i).waitFor();
      await page.unroute(code);
      const artifact = '**/public/character-model-v1.json';
      await page.route(artifact, route => route.fulfill({status:503, body:'Temporarily unavailable'}));
      await target.click();
      await topic.getByText(/character model could not load/i).waitFor();
      assert.equal(await target.isEnabled(), true);
      await page.unroute(artifact);
    }
    if (width === 390) {
      let releaseWeights;
      const held = new Promise(resolve => { releaseWeights = resolve; });
      const artifact = '**/public/character-model-v1.json';
      await page.route(artifact, async route => { await held; await route.continue(); });
      await target.focus();
      const retrieving = page.waitForRequest(artifact);
      await page.keyboard.press('Enter');
      await retrieving;
      const toggle = topic.getByRole('button', {name:'Hide second opinion'});
      assert.ok(await toggle.evaluate(button => button === document.activeElement));
      await page.keyboard.press('Enter');
      assert.equal(await topic.locator('.visit-second-result').textContent(), '');
      const loaded = page.waitForResponse(artifact);
      releaseWeights();
      await loaded;
      await page.unroute(artifact);
    }
    await target.focus();
    await page.keyboard.press('Enter');
    await topic.getByText(/Character model · /i).waitFor();
    assert.equal(await reading.textContent(), 'Looks legitimate', 'The optional comparison leaves the original word verdict in place.');
    assert.ok(await topic.getByRole('button', {name:'Hide second opinion'}).evaluate(button => button === document.activeElement));
    await page.keyboard.press('Enter');
    assert.equal(await topic.locator('.visit-second-result').textContent(), '');
    if (!await topic.locator('.visit-options').evaluate(details => details.open)) {
      await topic.locator('.visit-options > summary').click();
    }
    await topic.getByRole('radio', {name:'Catch more spam'}).check();
    await topic.getByText('Score details', {exact:true}).click();
    await topic.getByText(/Word-model score/).waitFor();
    assert.match(await topic.innerText(), /0\.162/);
    await assertFits(page, 'Expanded visitor reading');
    await topic.getByRole('button', {name:'Clear', exact:true}).click();
    assert.equal(await reading.count(), 0);
    assert.equal(await field.inputValue(), '');
    assert.ok(await field.evaluate(input => input === document.activeElement), 'The next guest can type immediately');
    await field.fill('    ');
    await field.press('Control+Enter');
    await topic.getByText('Enter a message or choose an example.').waitFor();
    await field.fill(guestDraft);
    const source = demo;
    assert.equal(await source.count(), 1);
    assert.equal(await source.getAttribute('href'), '#explorer/ringtones');
    assert.equal(await source.isVisible(), true, 'Real demo is linked outside the technical disclosures');

    // Exploring definitions on the same page preserves the guest's current text.
    const model = topic.getByText('What do the two models read?', {exact:true});
    await model.focus();
    await page.keyboard.press('Enter');
    assert.ok(await model.evaluate(summary => summary.parentElement.open));
    assert.equal(await field.inputValue(), guestDraft);
    const comparison = topic.getByRole('table', {name:'Browser readings on historical messages'});
    assert.equal(await comparison.isVisible(), false, 'Evidence is available on demand');
    if (width === 320) {
      await page.route('**/public/character-evaluation-v1.json', route => route.fulfill({status:503, body:'Unavailable'}));
    }
    await topic.getByText('Compare the test results', {exact:true}).click();
    if (width === 320) {
      const retry = topic.getByRole('button', {name:'Retry comparison'});
      await retry.waitFor();
      await page.unroute('**/public/character-evaluation-v1.json');
      await retry.click();
    }
    assert.match(await comparison.innerText(), /116 of 128/);
    assert.match(await comparison.innerText(), /9 of 904/);
    const gateway = topic.locator('.ex-gateway');
    const run = await (await context.request.get(new URL('/public/character-gateway-v1.json', base).href)).json();
    const copy = await gateway.innerText();
    for (const n of [run.sample_n, run.word.protect.spam, run.word.catch.spam, run.character.profiles.protect.spam]) {
      assert.ok(copy.includes(n.toLocaleString('en-US')), 'Published sample counts match the exhibit');
    }
    assert.equal(run.character.profiles.protect.spam, run.character.profiles.catch.spam);
    assert.match(copy, /cannot measure false alarms/i);
    await assertFits(page, 'Browser comparison');

    for (const [slug, label] of [
      ['models','What do the two models read?'], ['sources','Run ringtone demo'],
      ['privacy','Where does my text go?'], ['progress','How did the Spark model change?']
    ]) {
      await gotoSection(slug);
      await page.waitForFunction(text => document.activeElement?.textContent === text, label);
      assert.equal(await topic.getByText(label, {exact:true}).isVisible(), true);
      assert.equal(await field.inputValue(), guestDraft, 'Reading public information does not erase a draft');
      await assertFits(page, 'Deep link ' + slug);
    }
    const spark = topic.getByRole('table', {name:'Two Spark versions on the same test messages'});
    assert.match(await spark.innerText(), /Earlier version.+109 of 128.+2 of 904/s);
    assert.match(await spark.innerText(), /Showcase version.+111 of 128.+1 of 904/s);
    assert.equal(await topic.getByRole('button', {name: /time a public search/i}).count(), 0);
    assert.equal(await topic.locator('a[href$=".json"]').count(), 0, 'Visitors get findings without developer data-file links');
    assert.equal(await page.locator('#message').inputValue(), privateDraft);
    assert.doesNotMatch(await topic.innerText(), /talking points|presenter notes|pitch rehearsal/i);
    await page.goBack();
    await page.waitForURL('**/#presentation/privacy');
    await page.waitForFunction(() => document.activeElement?.textContent === 'Where does my text go?');
    await page.reload();
    await page.waitForFunction(() => document.activeElement?.textContent === 'Where does my text go?');
    assert.ok(!(await field.inputValue()).includes(guestDraft), 'Visitor messages disappear on reload');
    await field.fill(guestDraft);
    await source.click();
    await page.waitForURL('**/#explorer/ringtones');
    await page.locator('.explorer-citation').first().waitFor();
    await page.goBack();
    await field.waitFor({state:'attached'});
    assert.ok(!(await field.inputValue()).includes(guestDraft), 'Public search round trip clears guest input');
    await field.fill(guestDraft);
    await page.locator('#tab-check').click();
    assert.ok(!(await page.locator('#message').inputValue()).includes(guestDraft), 'Guest text stays out of the personal checker');
    await page.getByRole('navigation', {name:'Main navigation'}).getByRole('link', {name:'Presentation', exact:true}).click();
    await field.waitFor({state:'attached'});
    assert.ok(!(await field.inputValue()).includes(guestDraft), 'Workspace changes clear guest input');
    assert.equal(await field.inputValue(), '');
    assert.equal(await reading.count(), 0, 'Returning to the visitor demo restores a clean, empty field.');
    assert.deepEqual(leakedDraft, [], 'The private draft was never sent in an application request');
    assert.deepEqual(errors, [], 'No uncaught application errors');
    console.log('Visitor checks, second opinion, privacy, topic evidence and history passed at ' + width + ' × ' + height);
  } finally {
    await context.close();
  }
}

try {
  for (const interaction of ['edit', 'scroll']) await checkDelayedVerdict(interaction);
  for (const [width, height] of [[320, 640], [390, 844], [768, 1024], [1440, 900]]) {
    await testViewport(width, height);
  }
} finally {
  await browser.close();
}
