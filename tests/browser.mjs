// Run against the complete app. Only bundled/public examples and synthetic test text are used.
import {chromium} from 'playwright';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const output=root+'test-results/browser';
const appUrl=process.env.APP_URL || 'http://localhost:8680';
const prize='Congratulations! You have won a FREE cash prize. Call now to claim your reward!';
const sentinel='SCARD_PRIVATE_SENTINEL_6_TEST_ONLY';
await fs.mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH});
const context=await browser.newContext({viewport:{width:1365,height:1000}});
const page=await context.newPage();
const errors=[], requests=[], checks=[];
page.on('pageerror',error=>errors.push(error.message));
context.on('request',request=>requests.push({url:request.url(),method:request.method(),body:request.postData() || '',headers:request.headers()}));
await context.tracing.start({screenshots:true,snapshots:true,sources:true});
async function ready() { await page.waitForFunction(()=>!document.querySelector('#analyze').disabled); }
async function openSavedMessages() {
  if (!await page.locator('#saved-drawer').evaluate(drawer => drawer.open)) {
    await page.locator('#view-quarantine').click();
  }
}
async function clearSaved() {
  await openSavedMessages();
  await page.locator('#clear-local').click();
  await page.locator('#confirm-clear').click();
  await page.waitForFunction(()=>!document.querySelector('#clear-dialog').open);
  assert.equal(await page.locator('#quarantine-count').textContent(),'0');
}
async function query(name) {
  await page.waitForFunction(()=>!document.querySelector('#run-query').disabled);
  await page.locator('#query').selectOption(name);
  const [response]=await Promise.all([
    page.waitForResponse(response=>new URL(response.url()).pathname==='/api/demo/'+name),
    page.locator('#run-query').click()
  ]);
  assert.equal(response.status(),200,'Live '+name+' query failed');
  const data=await response.json();
  await page.waitForFunction(()=>document.querySelector('#database-panel').getAttribute('aria-busy')==='false');
  assert.match(await page.locator('#db-status').textContent(),/rows? returned\./);
  assert.equal(await page.locator('#query-output tbody tr').count(),data.rows.length);
  assert.equal(await page.locator('#query-rows').evaluate(details => details.open),false);
  assert.equal(await page.locator('#metrics-summary').isVisible(),true);
  assert.match(await page.locator('#metrics-summary').textContent(), {
    metrics: /spam caught/, distribution: /held back for the final test/,
    false_positives: /ordinary test message/, model_registry: /trained on/
  }[name]);
  await page.locator('#query-rows summary').click();
  assert.equal(await page.locator('#query-output table').isVisible(),true);
  assert.ok(data.rows.length>0,'Live '+name+' query returned no rows');
}
try {
  await page.goto(appUrl); await ready();
  await page.locator('#message').fill(prize); await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  await page.screenshot({path:output+'/frontend.png',fullPage:true});
  checks.push('spam classification');
  await page.locator('#quarantine').click();
  await openSavedMessages();
  await page.getByRole('button',{name:'Restore',exact:true}).waitFor();
  await page.reload(); await ready();
  await openSavedMessages();
  await page.getByRole('button',{name:'Restore',exact:true}).click();
  await page.waitForFunction(text=>document.querySelector('#message').value===text && document.querySelector('#quarantine-count').textContent==='0',prize);
  checks.push('quarantine persistence and completed restore');
  await page.locator('#analyze').click(); await page.locator('#mark-ham').click();
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Looks legitimate' && document.querySelector('#correction-count').textContent.startsWith('1 saved'));
  await page.reload(); await ready();
  await page.locator('#message').fill(prize); await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  assert.match(await page.locator('#result-explanation').textContent(),/saved correction/);
  checks.push('correction persistence');
  // Clearing requires confirmation; wait until the modal and storage transaction finish.
  await clearSaved();
  const vectors=JSON.parse(await fs.readFile(root+'evidence/parity_vectors.json','utf8'));
  const model=JSON.parse(await fs.readFile(root+'frontend/public/model.json','utf8'));
  const borderline=vectors.find(v=>v.score>=model.profiles.find(p=>p.profile_id==='catch').threshold && v.score<model.profiles.find(p=>p.profile_id==='protect').threshold);
  assert.ok(borderline,'Public test data must include a threshold boundary example');
  await page.locator('input[value=protect]').check(); await page.locator('#message').fill(borderline.text); await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  await page.locator('input[value=catch]').check();
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  checks.push('profile threshold behavior');
  await context.setOffline(true);
  await page.locator('#message').fill('Can we meet at the library after class?'); await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  await context.setOffline(false);
  checks.push('current-tab scoring while offline');
  await page.locator('#message').fill('Synthetic private test text '+sentinel); await page.locator('#analyze').click();
  await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  await page.locator('#result-options .text-button:visible').first().click();
  await page.waitForFunction(()=>document.querySelector('#correction-count').textContent.startsWith('1 saved'));
  assert.equal(requests.filter(r=>new URL(r.url).pathname.startsWith('/api/')).length,0,'Local scoring, corrections or quarantine contacted the public API');
  checks.push('private text remains local during scoring, corrections and quarantine');
  await clearSaved();
  await page.locator('#tab-research').click(); await page.locator('#tab-database').click();
  for(const name of ['distribution','metrics','false_positives','model_registry']) await query(name);
  await query('metrics');
  await page.screenshot({path:output+'/database.png',fullPage:true});
  checks.push('four completed live SQL queries');
  await page.locator('#tab-check').click(); await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:output+'/frontend_mobile.png',fullPage:true});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Mobile horizontal overflow');
  checks.push('mobile width');
  const injection='<img src=x onerror="window.XSS_SENTINEL=1">';
  await page.locator('#message').fill(injection); await page.locator('#analyze').click(); await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  assert.equal(await page.locator('.quarantine-text').textContent(),injection);
  assert.equal(await page.locator('.quarantine-text img').count(),0);
  assert.equal(await page.evaluate(()=>window.XSS_SENTINEL),undefined);
  checks.push('stored text injection safety after rendering');
  await clearSaved();
  const latency=await page.evaluate(async()=>{
    const {scoreMessage}=await import('/scorer.mjs'); const model=await (await fetch('/public/model.json')).json();
    const samples=[];
    for(let i=0;i<250;i++){const start=performance.now();scoreMessage('Congratulations! You have won a free prize. Claim your reward now!',model);samples.push(performance.now()-start);}
    samples.sort((a,b)=>a-b);
    return {iterations:250,median_ms:samples[125],p95_ms:samples[237],scope:'Headless Chromium, one short public example, scoring only. Not mobile battery or end-to-end latency.'};
  });
  assert.deepEqual(requests.filter(r=>!['GET','HEAD','OPTIONS'].includes(r.method)),[],'The frontend sent a write request');
  assert.equal(requests.some(r=>JSON.stringify(r).includes(sentinel)),false,'Synthetic private message text appeared in a network request');
  await page.locator('#message').fill('645');
  await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Needs a closer look');
  assert.equal(await page.locator('#mark-ham').isVisible(),true);
  assert.equal(await page.locator('#mark-spam').isVisible(),true);
  checks.push('Digits-only review defers to either user label');
  await page.locator('#tab-research').click();
  assert.equal(await page.locator('#explorer-panel').isVisible(),true,'Public examples opens without a second navigation choice');
  await page.locator('[data-explorer-topic]').last().click();
  const ask = page.waitForResponse(r => new URL(r.url()).pathname === '/api/explorer/ask');
  await page.locator('#explorer-search').click();
  const asked = await ask, packet = await asked.json();
  assert.equal(asked.status(),200);
  await page.waitForFunction(() => !document.querySelector('#explorer-search').disabled);
  assert.ok(packet.evidence.length > 0);
  assert.equal(await page.locator('.explorer-citation').count(),packet.evidence.length);
  await page.locator('.explorer-citation').first().click();
  assert.equal(await page.locator('.citation-selected').getAttribute('data-chunk-id'),packet.evidence[0].chunk_id);
  await page.locator('#explorer-query').fill('What percentage of all modern SMS scams use prizes?');
  await page.locator('#explorer-search').click();
  await page.waitForFunction(() => !document.querySelector('#explorer-search').disabled);
  assert.equal(await page.locator('#explorer-summary-title').textContent(),'Insufficient evidence');
  assert.equal(await page.locator('.explorer-citation').count(),0);
  checks.push('Live ringtone retrieval, per-quote citation and modern-prevalence abstention');
  if (await page.locator('#tab-spark').isVisible()) {
    await page.locator('#tab-spark').click();
    await page.locator('.spark-figure').first().waitFor();
    const evidence = await (await page.request.get(appUrl + '/public/spark-results.json')).json();
    assert.match(await page.locator('#spark-output').textContent(),new RegExp(evidence.default_metrics.tp + ' / ' + (evidence.default_metrics.tp+evidence.default_metrics.fn)));
    const errorsTable=page.locator('#spark-errors');
    assert.equal(await errorsTable.evaluate(details => details.open),false);
    await errorsTable.locator('summary').click();
    assert.equal(await errorsTable.getByRole('cell',{name:'645',exact:true}).count(),1);
    await page.locator('#spark-run').click();
    await page.waitForFunction(() => document.querySelector('#spark-demo-result').textContent.startsWith('Review.'));
    assert.equal(await page.locator('#spark-demo-technical').evaluate(details => details.open),false);
    await page.locator('#spark-demo-technical summary').click();
    assert.match(await page.locator('#spark-demo-technical').textContent(),/spam \(0.929\)/i);
    await page.locator('[data-spark-example=notice]').click();
    await page.locator('#spark-run').click();
    await page.waitForFunction(() => document.querySelector('#spark-demo-result').textContent.startsWith('Review.'));
    assert.match(await page.locator('#spark-demo-technical').textContent(),/legitimate \(0.064\)/i);
    checks.push('Recorded Spark test evidence matches the artifact and local replay reproduces both reviewed cases');
  }
  assert.equal(requests.some(r=>JSON.stringify(r).includes(sentinel)),false);
  assert.deepEqual(errors,[]);
  await fs.writeFile(output+'/results.json',JSON.stringify({app_url:appUrl,checks,passed:checks.length,page_errors:errors,latency},null,2)+'\n');
  await context.tracing.stop();
  console.log('Browser integration checks passed: '+checks.length,JSON.stringify(latency));
} catch(error) {
  await page.screenshot({path:output+'/failure.png',fullPage:true}).catch(()=>{});
  await fs.writeFile(output+'/failure.json',JSON.stringify({error:error.stack,page_errors:errors,requests},null,2)+'\n');
  await context.tracing.stop({path:output+'/trace.zip'}).catch(()=>{});
  throw error;
} finally {
  await browser.close();
}
