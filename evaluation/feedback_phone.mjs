// A real browser and the bundled server. The OS messaging app is outside this test.
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {chromium, devices} from 'playwright';

const origin = new URL(process.env.APP_URL || 'http://127.0.0.1:8680').origin;
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE_PATH});
const rows = [];

async function walk(standardFontPx) {
  const context = await browser.newContext({...devices['Pixel 7'], serviceWorkers: 'block'});
  try {
    const page = await context.newPage();
    const session = await context.newCDPSession(page);
    await session.send('Page.setFontSizes', {fontSizes: {standard: standardFontPx}});
    await context.grantPermissions(['clipboard-read', 'clipboard-write'], {origin});

    // The generated marker lets the trace check requests at startup, on reload and on exit.
    const marker = 'SCARD' + randomUUID().replaceAll('-', '');
    const message = 'You won a FREE cash prize. Call now to claim your reward. ' + marker;
    const checks = [];
    const errors = [];
    let phase = 'load', coldRequests = 0, actionRequests = 0, webSockets = 0;
    context.on('request', request => {
      if (phase === 'load') coldRequests++;
      if (phase === 'private actions') actionRequests++;
      checks.push(request.allHeaders().then(headers =>
        [request.url(), JSON.stringify(headers), request.postDataBuffer()?.toString() || '']
          .some(value => value.includes(marker))));
    });
    page.on('websocket', () => webSockets++);
    page.on('pageerror', error => errors.push(error.message));
    const field = page.getByRole('textbox', {name: 'Message text', exact: true});
    const check = page.getByRole('button', {name: 'Check message', exact: true});
    const verdict = page.locator('#verdict');
    const ready = () => page.waitForFunction(() =>
      !document.querySelector('#analyze').disabled && !document.querySelector('#profile').disabled);

    async function layout() {
      const metrics = await page.evaluate(() => {
        const tested = document.querySelectorAll('#verdict, #result-explanation, #signals li, #message, #analyze, #mark-spam, #mark-ham, #reset-correction');
        const clipped = Array.from(tested).filter(element => {
          if (!element.getClientRects().length) return false;
          const box = element.getBoundingClientRect();
          const style = getComputedStyle(element);
          const textRange = document.createRange();
          textRange.selectNodeContents(element);
          const textBox = textRange.getBoundingClientRect();
          return box.left < -1 || box.right > document.documentElement.clientWidth + 1
            || textBox.left < -1 || textBox.right > document.documentElement.clientWidth + 1
            || (['hidden', 'clip'].includes(style.overflowX) && element.scrollWidth > element.clientWidth + 1)
            || (['hidden', 'clip'].includes(style.overflowY) && element.scrollHeight > element.clientHeight + 1);
        });
        return {
          width: document.documentElement.clientWidth,
          contentWidth: document.documentElement.scrollWidth,
          editorFontPx: parseFloat(getComputedStyle(document.querySelector('#message')).fontSize),
          rootFontPx: parseFloat(getComputedStyle(document.documentElement).fontSize),
          clipped: clipped.map(element => element.id || element.tagName)
        };
      });
      assert.deepEqual(metrics.clipped, []);
      assert.equal(metrics.rootFontPx, standardFontPx);
      assert.equal(metrics.contentWidth, metrics.width);
      return metrics;
    }
    async function paste(text) {
      await page.evaluate(value => navigator.clipboard.writeText(value), text);
      await field.tap();
      await field.press('ControlOrMeta+a');
      await field.press('ControlOrMeta+v');
      assert.equal(await field.inputValue(), text);
    }

    await page.goto(origin + '/#check');
    await ready();
    await page.waitForLoadState('networkidle');
    const profile = await page.locator('input[name="filtering"]:checked').inputValue();
    phase = 'private actions';
    await paste(message);
    await check.tap();
    await verdict.getByText('Likely spam', {exact: true}).waitFor();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'result');
    const evidence = await page.locator('#signals li').allTextContents();
    assert.equal(evidence.length, 3);
    const dimensions = await layout();
    await page.getByRole('button', {name: 'Mark as legitimate'}).tap();
    await page.getByText('Saved. 1 correction.', {exact: true}).waitFor();
    assert.equal(await verdict.textContent(), 'Looks legitimate');
    assert.match(await page.locator('#signals').textContent(), /exact same text/);
    await layout();

    phase = 'reload';
    await page.reload();
    await ready();
    await page.waitForLoadState('networkidle');
    phase = 'private actions';
    await paste(message);
    await check.tap();
    await page.getByText('Your saved correction determines this verdict.').waitFor();
    assert.equal(await verdict.textContent(), 'Looks legitimate');
    await paste(message + '!');
    await check.tap();
    await verdict.getByText('Likely spam', {exact: true}).waitFor();
    assert.equal(await page.getByRole('button', {name: 'Remove correction'}).count(), 0);
    await paste(message);
    await check.tap();
    await page.getByRole('button', {name: 'Remove correction'}).tap();
    await page.getByText(/Correction removed for this exact message/).waitFor();
    assert.equal(await verdict.textContent(), 'Likely spam');
    await layout();
    // Drain page-dismissal traffic as well, then discard the temporary browser profile.
    await page.goto('about:blank');
    const matchingRequests = (await Promise.all(checks)).filter(Boolean).length;
    assert.ok(coldRequests > 0);
    assert.deepEqual([actionRequests, matchingRequests, webSockets], [0, 0, 0]);
    assert.deepEqual(errors, []);
    return {standardFontPx, ...dimensions, profile, evidence, exactRepeatRemembers: true,
      punctuationVariantUsesModel: true, removalRestoresModel: true, coldRequests, actionRequests,
      allRequestsIncludingReload: checks.length, matchingRequests, webSockets};
  } finally {
    await context.close();
  }
}

try {
  for (const size of [16, 32]) rows.push(await walk(size));
  assert.equal(rows[1].editorFontPx, 2 * rows[0].editorFontPx);
  console.log(JSON.stringify({browser: 'Chromium ' + browser.version(), emulation: 'Playwright Pixel 7',
    nativeMessagingAppExercised: false, participantObserved: false, runs: rows}, null, 2));
} finally {
  await browser.close();
}
