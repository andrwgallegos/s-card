// Real browser + bundled frontend/model. Explorer HTTP responses below are mocked.
// This verifies interface behavior, not live retrieval, embedding quality or LLM output.
// Run: npm ci && npx playwright install chromium && node tests/explorer_ui.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';

const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const require = createRequire(process.env.PLAYWRIGHT_MODULE || import.meta.url);
const playwrightVersion = require('playwright/package.json').version;
const root = fileURLToPath(new URL('../', import.meta.url));
const frontend = path.join(root, 'frontend');
const output = path.join(root, 'test-results', 'explorer-contract');
await fs.mkdir(output, {recursive: true});
const types = {'.html': 'text/html', '.mjs': 'application/javascript', '.css': 'text/css',
  '.json': 'application/json', '.svg': 'image/svg+xml'};
const server = http.createServer(async (request, response) => {
  try {
    const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
    const filename = path.resolve(frontend, '.' + (pathname === '/' ? '/index.html' : pathname));
    if (!filename.startsWith(frontend + path.sep)) throw new Error('Invalid path');
    const bytes = await fs.readFile(filename);
    response.writeHead(200, {'Content-Type': types[path.extname(filename)] || 'application/octet-stream'});
    response.end(bytes);
  } catch {
    response.writeHead(404); response.end('Not found');
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const appUrl = `http://127.0.0.1:${server.address().port}`;
const checks = [], requests = [], errors = [];
const sentinel = 'SCARD_PRIVATE_UI_SENTINEL_NOT_FOR_NETWORK';
const injection = '<img src=x onerror="window.EXPLORER_XSS=1">';
const fixtures = [
  {chunk_id: 'msg:fixture-prize', message_id: 'fixture-prize', source_type: 'public_message',
    title: 'Public spam example', label: 'spam', split: 'train', source_row: 101,
    source_url: 'https://archive.ics.uci.edu/dataset/228/sms+spam+collection', similarity: 0.91,
    content: `FREE concert prize. ${injection} Contact demo@example.invalid or https://example.invalid.`},
  {chunk_id: 'msg:fixture-meeting', message_id: 'fixture-meeting', source_type: 'public_message',
    title: 'Public ham example', label: 'ham', split: 'train', source_row: 102,
    source_url: 'https://archive.ics.uci.edu/dataset/228/sms+spam+collection', similarity: 0.81,
    content: 'Can we meet at the library after class?'},
  {chunk_id: 'msg:fixture-offer', message_id: 'fixture-offer', source_type: 'public_message',
    title: 'Public spam example', label: 'spam', split: 'train', source_row: 103,
    source_url: 'https://archive.ics.uci.edu/dataset/228/sms+spam+collection', similarity: 0.77,
    content: 'A free event pass is offered. Call 01234567890 to claim.'}
];
let scenario = 'normal', releaseSearch, notifySearchHeld;
const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH});
const context = await browser.newContext({viewport: {width: 1440, height: 1100}, reducedMotion: 'reduce'});
const page = await context.newPage();
page.on('pageerror', error => errors.push(error.message));
context.on('request', request => requests.push({url: request.url(), method: request.method(), body: request.postData() || ''}));
const apiRequests = () => requests.filter(r => new URL(r.url).pathname.startsWith('/api/'));
const askRequests = () => apiRequests().filter(r => new URL(r.url).pathname.endsWith('/ask'));
await context.route('**/api/**', async route => {
  assert.equal(new URL(route.request().url()).pathname, '/api/explorer/ask');
  const body = route.request().postDataJSON();
  assert.equal(body.source, 'public_message');
  assert.equal(body.mode, 'ask');
  assert.equal(body.use_retrieval, true);
  assert.equal(body.k, 3);
  if (scenario === 'busy') await new Promise(resolve => {
    releaseSearch = resolve;
    notifySearchHeld();
  });
  if (scenario === 'down') return route.fulfill({status:503, body:'unavailable'});
  if (scenario === 'timeout') return route.fulfill({status:504, body:'timeout'});
  let sources = fixtures.filter(row => body.label === 'all' || body.label === row.label);
  if (scenario === 'unsafe') sources = [
    {...fixtures[2], split:'test'}, {...fixtures[2], split:'validation'},
    {...fixtures[1], source_type:'project_doc'}, sources[0], {...sources[0],chunk_id:'duplicate'}, ...sources.slice(1)
  ];
  if (scenario === 'abstention') sources = [];
  const selected = sources.filter(row => row.split === 'train' && row.source_type === 'public_message').slice(0, scenario === 'guided' ? 3 : 1);
  const evidence = selected.map(row => ({chunk_id:row.chunk_id, quote:row.content}));
  if (scenario === 'fabricated') evidence[0].quote = 'Invented prevalence claim about modern scams.';
  if (scenario === 'unknown') evidence[0].chunk_id = 'absent-from-context';
  const ids = evidence.map(quote => quote.chunk_id);
  await route.fulfill({json:{
    response:{answer:scenario === 'abstention' ? 'A few historical messages cannot establish a rate or count for a wider population.' : 'RAW_FREE_TEXT_SHOULD_NEVER_RENDER', insufficient_context:scenario === 'abstention'},
    response_valid: scenario !== 'invalid', json_valid:true, grounded:true, cited_ids:ids, unsupported_citations:[],
    sources, evidence, retrieval_method:'bundled_bm25', strategy:body.strategy,
    summary_method:scenario === 'abstention' ? 'abstention' : scenario === 'model' ? 'llm_selected_quotes' : 'quoted_sources',
    model_status:scenario === 'fallback' ? 'timeout' : scenario === 'model' ? 'used' : 'not_requested'
  }});
});

async function startHeldSearch(trigger) {
  scenario = 'busy';
  let timeout;
  const held = new Promise((resolve, reject) => {
    notifySearchHeld = resolve;
    timeout = setTimeout(() => reject(new Error('Public search did not reach the held fixture.')), 5000);
  });
  try {
    await Promise.all([held, trigger()]);
  } finally {
    clearTimeout(timeout);
  }
}
async function idle() {
  await page.waitForFunction(() => !document.querySelector('#explorer-search').disabled);
}
async function search(topic = 'Show public event offers.') {
  await page.locator('#explorer-query').fill(topic);
  await page.locator('#explorer-search').click();
  await idle();
}
try {
  await page.goto(appUrl);
  await page.waitForFunction(() => !document.querySelector('#analyze').disabled);
  await page.locator('#message').fill(sentinel);
  await page.locator('#analyze').click();
  await page.locator('#tab-research').click();
  assert.equal(await page.locator('#explorer-panel').isVisible(), true);
  assert.equal(await page.locator('#explorer-query').inputValue(), '');
  await page.locator('[data-explorer-topic]').last().click();
  assert.match(await page.locator('#explorer-query').inputValue(), /ringtones/i);
  assert.equal(apiRequests().length, 0);
  checks.push('Checker, workspace navigation and sample choice send no public search request');
  await startHeldSearch(() => page.locator('#explorer-search').click());
  await page.waitForFunction(() => document.querySelector('#explorer-panel').getAttribute('aria-busy') === 'true');
  assert.equal(await page.locator('#explorer-query').isDisabled(), true);
  releaseSearch(); await idle();
  assert.equal(askRequests().length, 1);
  assert.equal(await page.locator('.explorer-card').count(), 3);
  assert.equal(await page.locator('.explorer-citation').count(), 1);
  const quote = page.locator('#explorer-answer blockquote').first();
  assert.match(await quote.textContent(), /FREE concert prize/);
  assert.equal(await quote.locator('img').count(), 0);
  assert.doesNotMatch(await quote.textContent(), /demo@example.invalid|https:\/\/example.invalid/);
  const sourceDrawer=page.locator('#explorer-sources');
  assert.equal(await sourceDrawer.evaluate(details => details.open),false);
  await quote.locator('button').click();
  assert.equal(await sourceDrawer.evaluate(details => details.open),true);
  assert.equal(await page.locator('.citation-selected').getAttribute('data-chunk-id'), fixtures[0].chunk_id);
  assert.equal(await page.locator('.citation-selected').evaluate(node => node === document.activeElement), true);
  assert.doesNotMatch(await page.locator('#explorer-results').textContent(), /Cosine/);
  checks.push('One request, bounded context, dataset labels, masked text and adjacent working source links');
  const backToQuote=page.locator('.citation-selected').getByRole('button',{name:/back to quotation/i});
  await backToQuote.click();
  assert.equal(await quote.locator('button').evaluate(button => button === document.activeElement),true);
  const settings=page.locator('#explorer-settings');
  assert.equal(await settings.evaluate(details => details.open),false);
  await settings.locator('summary').click();
  scenario = 'model';
  await page.locator('#explorer-mode').selectOption('llm');
  assert.equal(await page.locator('.explorer-citation:visible').count(),0,'Changing selection clears the previous answer');
  await page.locator('#explorer-label').selectOption('ham');
  await page.locator('#explorer-strategy').selectOption('few_shot');
  await search();
  const body = JSON.parse(askRequests().at(-1).body);
  assert.equal(body.summary_mode, 'llm');
  assert.equal(body.strategy, 'few_shot');
  assert.equal(body.label, 'ham');
  assert.equal(await page.locator('.explorer-card').count(), 1);
  assert.match(await page.locator('#explorer-summary-title').textContent(), /Model-selected/);
  scenario = 'fallback'; await search();
  assert.match(await page.locator('#explorer-summary-status').textContent(), /model timed out/i);
  checks.push('Model mode sends selected prompt and label; model fallback is explicitly identified');
  await page.locator('#explorer-label').selectOption('all');
  scenario = 'unsafe'; await search();
  assert.equal(await page.locator('.explorer-card').count(), 3);
  const chunks = await page.locator('.explorer-card').evaluateAll(cards => cards.map(el => el.dataset.chunkId));
  assert.ok(!chunks.includes('duplicate'));
  checks.push('Duplicate messages and held-out or non-message records are excluded');
  for (const bad of ['unknown', 'fabricated', 'invalid']) {
    scenario = bad; await search();
    assert.match(await page.locator('#explorer-summary-title').textContent(), /unavailable/i);
    assert.equal(await page.locator('.explorer-citation').count(), 0);
    assert.doesNotMatch(await page.locator('#explorer-panel').textContent(), /RAW_FREE_TEXT|Invented prevalence/);
  }
  checks.push('Unknown citations, modified quotations and invalid responses never render as evidence');
  scenario = 'abstention'; await search();
  assert.match(await page.locator('#explorer-summary-title').textContent(), /Insufficient evidence/);
  assert.equal(await page.locator('.explorer-card').count(), 0);
  assert.match(await page.locator('#explorer-summary-status').textContent(), /wider population/);
  for (const failure of ['timeout','down']) {
    scenario = failure; await search();
    assert.equal(await page.locator('#explorer-status').evaluate(el => el.classList.contains('error')),true);
    assert.equal(await page.locator('#explorer-search').isEnabled(),true);
  }
  scenario = 'normal'; await search();
  assert.equal(await page.locator('.explorer-citation').count(),1);
  checks.push('No-context abstention, service and timeout failures, and successful retry');
  // Keep the fixture in flight so the keyboard shortcut, cancel, and retry
  // are exercised separately from an ordinary fast response.
  const query = page.locator('#explorer-query');
  await query.fill('Show public messages about arranging a meeting.');
  await startHeldSearch(() => query.press('Control+Enter'));
  await page.locator('#explorer-cancel').click();
  await idle();
  assert.match(await page.locator('#explorer-status').textContent(),/canceled/i);
  assert.equal(await query.inputValue(),'Show public messages about arranging a meeting.');
  releaseSearch();
  assert.equal(await page.locator('#explorer-summary').isVisible(),false);
  scenario = 'normal';
  await search();
  assert.equal(await page.locator('.explorer-citation').count(),1);
  checks.push('Keyboard search can be canceled and retried with the topic preserved');
  // The preset has its own presentation. Following it must not replace a general
  // research topic or drop two eligible citations just to simplify the phone view.
  const previousTopic = await query.inputValue();
  await page.setViewportSize({width:320,height:640});
  scenario = 'guided';
  await page.goto(appUrl + '/#explorer/ringtones');
  await page.locator('#explorer-summary-title').filter({hasText:'Ringtone search result'}).waitFor();
  const ringtone = page.getByRole('button',{name:'Ringtone offers'});
  assert.equal(await query.inputValue(), await ringtone.getAttribute('data-explorer-topic'));
  assert.equal(await ringtone.getAttribute('aria-pressed'), 'true');
  assert.equal(await query.isEditable(), true);
  assert.equal(await query.evaluate(el => el.getBoundingClientRect().top >= 0 && el.getBoundingClientRect().bottom <= innerHeight), true,
    'A completed preset keeps the topic in view.');
  assert.equal(await page.locator('#explorer-summary').evaluate(el => el.contains(document.activeElement)), false);
  const viewResult = page.locator('#explorer-form').getByRole('button',{name:'View result',exact:true});
  await viewResult.click();
  assert.equal(await page.locator('#explorer-summary-title').evaluate(el => el === document.activeElement), true);
  assert.equal(await page.locator('.explorer-citation').count(), 3);
  assert.equal(await page.locator('.explorer-citation:visible').count(), 1);
  await page.locator('.demo-alternatives summary').click();
  await page.locator('.explorer-citation').nth(1).click();
  assert.equal(await page.locator('#explorer-summary').isVisible(), false);
  const selectedCard = page.locator('.citation-selected');
  assert.equal(await selectedCard.getAttribute('data-chunk-id'), fixtures[1].chunk_id);
  assert.equal(await page.locator('.explorer-card:visible').count(), 1);
  await selectedCard.getByRole('button',{name:'Back to quotation'}).click();
  assert.equal(await page.locator('.explorer-citation').nth(1).evaluate(el => el === document.activeElement), true);
  // Open a source, then change the public topic without leaving the demo or sending it early.
  await page.locator('.explorer-citation').nth(1).click();
  const beforeEdit = askRequests().length;
  await query.fill('When do people arrange meetings?');
  assert.equal(await page.locator('#explorer-sources').isVisible(), false);
  assert.equal(await viewResult.isVisible(), false);
  assert.equal(askRequests().length, beforeEdit);
  await query.press('Control+Enter');
  await idle();
  assert.equal(askRequests().length, beforeEdit + 1);
  assert.equal(JSON.parse(askRequests().at(-1).body).question, 'When do people arrange meetings?');
  assert.match(await page.locator('#explorer-summary-title').innerText(), /Direct quotations/);
  assert.equal(await query.evaluate(el => el === document.activeElement), true);
  const back = page.locator('#explorer-panel').getByRole('link',{name:'Back to presentation'});
  assert.equal(await back.count(), 1);
  assert.equal(await back.getAttribute('href'), '#presentation');
  await page.getByRole('link',{name:'Public examples',exact:true}).click();
  await query.waitFor();
  assert.equal(await query.inputValue(), previousTopic);
  assert.equal(await back.count(), 0);
  assert.equal(await page.locator('#explorer-summary').isVisible(), false);
  checks.push('The fixed demo keeps all three citations available and restores the separate public search');

  // An edit during the automatic lookup cancels the stale result and keeps the draft.
  await startHeldSearch(() => page.goto(appUrl + '/#explorer/ringtones'));
  assert.equal(await query.isEditable(), true);
  await query.fill('A different public topic');
  releaseSearch();
  await idle();
  assert.equal(await query.inputValue(), 'A different public topic');
  assert.equal(await page.locator('#explorer-summary').isVisible(), false);
  assert.equal(await page.getByRole('button',{name:'Search public examples'}).isEnabled(), true);
  await page.getByRole('link',{name:'Public examples',exact:true}).click();
  assert.equal(await query.inputValue(), previousTopic);
  checks.push('Editing during the demo cancels stale results and keeps the public draft ready to submit.');

  // Go back to the general form before a delayed demo responds.
  await startHeldSearch(() => page.goto(appUrl + '/#explorer/ringtones'));
  await page.getByRole('link',{name:'Public examples',exact:true}).click();
  await query.waitFor();
  await query.focus();
  releaseSearch();
  await idle();
  assert.equal(await query.inputValue(), previousTopic);
  assert.equal(await query.evaluate(el => el === document.activeElement), true);
  assert.equal(await page.locator('#explorer-summary').isVisible(), false);
  checks.push('Leaving a pending ringtone lookup preserves focus and a usable general search form');

  for (const width of [320,390,962,1440]) {
    await page.setViewportSize({width,height:860});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),'Overflow at ' + width);
  }
  assert.equal(requests.some(r => JSON.stringify(r).includes(sentinel)), false);
  assert.deepEqual(errors, []);
  checks.push('Private text stays off the network and public evidence fits desktop and mobile');
  await fs.writeFile(path.join(output,'results.json'), JSON.stringify({scope:'Synthetic API fixtures in Chromium', playwrightVersion,
    browser:browser.version(),checks,passed:checks.length},null,2)+'\n');
  console.log('Explorer fixture checks passed: ' + checks.length);
} finally {
  releaseSearch?.();
  await browser.close();
  await new Promise(resolve => server.close(resolve));
}
