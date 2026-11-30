// Live same-origin deployment. The failure-injection case is labeled separately.
import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {performance} from 'node:perf_hooks';
import {chromium} from 'playwright';

const url = process.env.APP_URL || 'http://localhost:8680';
const repetitions = Number(process.env.SCARD_TIMING_RUNS || 5);
if (!Number.isInteger(repetitions) || repetitions < 1 || repetitions > 100) throw new Error('SCARD_TIMING_RUNS must be 1–100');
const out = process.env.SCARD_EVIDENCE_DIR;
const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_EXECUTABLE_PATH});
const context = await browser.newContext({viewport:{width:1120,height:850},deviceScaleFactor:2});
const page = await context.newPage();
const errors = [], cases = [], times = [], posts = [];
page.on('pageerror',err => errors.push(err.message));
context.on('request',r => posts.push([r.method(),r.url(),r.postData() || '']));
const topic = 'Show public messages that advertise ringtones.';
const now = () => performance.now();
const round = n => Math.round(n * 10) / 10;
const result = {scope:'Default bundled deployment; one browser, one concurrent user; Chromium automation. No participant study.',
  system:{browser:browser.version(),node:process.version,os:os.platform(),arch:os.arch(),cpu:os.cpus()[0]?.model},
  cases, workflow_ms:times};
if (out) await mkdir(out,{recursive:true});
try {
  await page.goto(url);
  const sample = 'Congratulations! You have won a FREE cash prize. Call now to claim your reward!';
  const prior = posts.length;
  await page.locator('#message').fill(sample);
  await page.locator('#analyze').click();
  await page.locator('#signals mark').first().waitFor();
  assert.equal(await page.locator('#verdict').innerText(),'Likely spam');
  assert.ok(posts.slice(prior).every(r => !r.join(' ').includes(sample) && !r.join(' ').includes(encodeURIComponent(sample))));
  cases.push({case:'Private prize text',verdict:'Likely spam',displayed_reasons:await page.locator('#signals li').count(),message_seen_in_request:false});

  await page.goto(url + '/#explorer');
  await page.getByRole('button',{name:'Ringtone offers'}).click();
  const lookup = page.locator('.explorer-card').first();
  async function compare() {
    const start = now();
    const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/api/explorer/ask')),page.locator('#explorer-search').click()]);
    const data = await response.json();
    const citation = page.locator('.explorer-citation').first();
    await citation.waitFor();
    const searchMs = now() - start;
    assert.equal(data.sources[0].source_row,2549);
    assert.equal(data.evidence[0].quote,data.sources[0].content);
    assert.equal(data.sources.length,3);
    await citation.click();
    assert.equal(await lookup.getAttribute('data-chunk-id'),data.evidence[0].chunk_id);
    const [resolved] = await Promise.all([page.waitForResponse(r => r.url().includes('/api/explorer/messages/')),
      lookup.getByRole('button',{name:'Compare with Spark'}).click()]);
    const record = await resolved.json();
    assert.equal(record.message_id,data.sources[0].message_id);
    assert.equal(record.source_row,2549);
    await lookup.getByText('What Spark scored').waitFor();
    const elapsed = now() - start;
    const visible = await lookup.locator('.source-comparison > p').first().innerText();
    assert.match(visible,/Corpus label: Spam · Spark decision: Spam/);
    return {total:round(elapsed),search:round(searchMs),visible,record,quote:data.evidence[0].quote,method:data.retrieval_method};
  }
  const first = await compare();
  result.first_workflow_ms = first.total;
  cases.push({case:'Ringtone quote to public SQL row to Spark',row:first.record.source_row,id:first.record.message_id,
    source:first.quote,corpus_label:first.record.label,comparison:first.visible,sql:first.record.database,search:first.method});
  if (out) {
    await lookup.getByText('What Spark scored').click();
    await lookup.screenshot({path:path.join(out,'source-comparison.png')});
  }
  for (let i=0;i<repetitions;i++) {const r=await compare(); times.push({total:r.total,search:r.search});}
  const vals = times.map(r=>r.total).sort((a,b)=>a-b);
  result.warm_samples=times.length;
  result.warm_median_ms=round((vals[Math.floor((vals.length-1)/2)]+vals[Math.floor(vals.length/2)])/2);
  result.warm_p95_ms=vals[Math.ceil(.95*vals.length)-1];

  await page.locator('#explorer-query').fill('What percentage of all modern SMS scams use prizes?');
  await page.locator('#explorer-search').click();
  await page.getByRole('heading',{name:'Insufficient evidence'}).waitFor();
  assert.equal(await page.locator('.explorer-citation').count(),0);
  cases.push({case:'Modern prevalence',verdict:'Insufficient evidence',citations:0});

  await page.goto(url+'/#spark');
  for (const [button,raw] of [['Digits only','spam (0.929)'],['Service notice','legitimate (0.064)']]) {
    await page.getByRole('button',{name:button}).click();
    await page.locator('#spark-run').click();
    await page.waitForFunction(()=>document.querySelector('#spark-demo-result')?.textContent.startsWith('Review.'));
    await page.locator('#spark-demo-technical summary').click();
    assert.ok((await page.locator('#spark-raw-result').innerText()).includes(raw));
    cases.push({case:button,decision:'Review',raw});
  }
  await page.goto(url+'/#explorer');
  await page.locator('#explorer-query').fill(topic);
  await page.locator('#explorer-search').click();
  await page.locator('.explorer-citation').first().click();
  const compareButton=lookup.getByRole('button',{name:'Compare with Spark'});
  await page.route('**/api/explorer/messages/*',r=>r.fulfill({status:503,body:'Service unavailable'}));
  await compareButton.click();
  await lookup.getByText(/comparison could not be verified/).waitFor();
  await page.unroute('**/api/explorer/messages/*');
  await compareButton.click();
  await lookup.getByText('What Spark scored').waitFor();
  cases.push({case:'Source lookup failure and retry',injected_status:503,quote_preserved:true,retry:'succeeded'});
  assert.deepEqual(errors,[]);
  result.utc=new Date().toISOString();result.cases_passed=cases.length;result.uncaught_page_errors=errors;
  console.log(JSON.stringify(result,null,2));
  if(out) await writeFile(path.join(out,'browser-run.json'),JSON.stringify(result,null,2)+'\n');
} finally { await browser.close(); }
