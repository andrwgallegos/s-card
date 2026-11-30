// Interaction, recovery and storage tests against the running complete app.
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const output=root+'test-results/frontend';
const appUrl=process.env.APP_URL || 'http://localhost:8680';
await fs.mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH});
const context=await browser.newContext({viewport:{width:1440,height:1100}});
const page=await context.newPage();
const errors=[], checks=[];
context.on('page',p=>p.on('pageerror',error=>errors.push(error.message)));
page.on('pageerror',error=>errors.push(error.message));
await context.tracing.start({screenshots:true,snapshots:true,sources:true});
async function ready(p=page) { await p.waitForFunction(()=>!document.querySelector('#analyze').disabled); }
async function clearSaved() {
  await page.locator('#clear-local').click(); await page.locator('#confirm-clear').click();
  await page.waitForFunction(()=>!document.querySelector('#clear-dialog').open);
}
async function queryFinished() {
  await page.waitForFunction(()=>document.querySelector('#database-panel').getAttribute('aria-busy')==='false');
}
try {
  await page.goto(appUrl); await ready();
  await page.locator('#analyze').click();
  assert.match(await page.locator('#status').textContent(),/Enter a message/);
  assert.equal(await page.locator('#message').evaluate(el=>el===document.activeElement),true);
  checks.push('Empty text validation and focus');
  await page.getByRole('button',{name:'Prize offer',exact:true}).click();
  await page.locator('#message').press('Control+Enter');
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  assert.ok(await page.locator('#signals mark').count() >= 2);
  assert.equal(await page.locator('#score-label').isVisible(),false);
  checks.push('Named example, keyboard shortcut and visible word evidence');
  assert.equal(await page.locator('#compare-character').isVisible(),true);
  await page.locator('#compare-character').click();
  await page.getByText('Character model: Likely spam.', {exact:false}).waitFor();
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  checks.push('Second model runs on demand and preserves the primary verdict');
  await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  assert.equal(await page.locator('#quarantine-search').isVisible(),false);
  for (let i=0;i<4;i++) {
    await page.locator('#message').fill('Test message ' + i);
    await page.locator('#analyze').click();
    await page.locator('#quarantine').click();
    await page.waitForFunction(n => document.querySelector('#quarantine-count').textContent===String(n), i+2);
  }
  await page.locator('#view-quarantine').click();
  await page.locator('#quarantine-search').fill('Test message');
  assert.equal(await page.locator('.quarantine-row').count(),4);
  await page.locator('#quarantine-search').fill('');
  const originalRows=await page.locator('.quarantine-text').allTextContents();
  await page.getByRole('button',{name:'Delete',exact:true}).first().click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='4');
  await page.locator('#undo-delete').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='5');
  assert.deepEqual(await page.locator('.quarantine-text').allTextContents(),originalRows);
  checks.push('Undo restores the exact deleted record and its position');
  for (let i=0;i<4;i++) {
    await page.getByRole('button',{name:'Delete',exact:true}).first().click();
    await page.waitForFunction(n => document.querySelector('#quarantine-count').textContent===String(n), 4-i);
  }
  assert.equal(await page.locator('#quarantine-search').isVisible(),false);
  await page.getByRole('button',{name:'Prize offer',exact:true}).click();
  await page.locator('#analyze').click();
  checks.push('Set-aside search appears at five, clears below five, and rows can be deleted');
  await page.locator('#mark-ham').click();
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Looks legitimate' && document.querySelector('#correction-count').textContent.startsWith('1 saved'));
  await page.locator('#clear-local').click();
  assert.equal(await page.locator('#cancel-clear').evaluate(el=>el===document.activeElement),true);
  await page.locator('#cancel-clear').click();
  assert.equal(await page.locator('#quarantine-count').textContent(),'1');
  await page.locator('#clear-local').click(); await page.keyboard.press('Escape');
  assert.equal(await page.locator('#clear-dialog').evaluate(el=>el.open),false);
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  checks.push('Clear-data dialog focuses cancel; cancel and Escape preserve records');
  // Force the second delete to fail: the first must roll back in the same transaction.
  await page.evaluate(()=>{
    window.originalClear=IDBObjectStore.prototype.clear;
    IDBObjectStore.prototype.clear=function(){
      if(this.name==='corrections') throw new Error('Synthetic atomic clear failure');
      return window.originalClear.call(this);
    };
  });
  await page.locator('#clear-local').click(); await page.locator('#confirm-clear').click();
  await page.locator('#clear-error').waitFor({state:'visible'});
  assert.equal(await page.locator('#clear-dialog').evaluate(el=>el.open),true);
  assert.deepEqual(await page.evaluate(async()=>{
    const store=await import('/store.mjs');
    return [(await store.savedMessages()).length,(await store.savedCorrections()).length];
  }),[1,1]);
  await page.evaluate(()=>{IDBObjectStore.prototype.clear=window.originalClear; delete window.originalClear;});
  await page.locator('#confirm-clear').click();
  await page.waitForFunction(()=>!document.querySelector('#clear-dialog').open);
  assert.equal(await page.locator('#quarantine-count').textContent(),'0');
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  assert.match(await page.locator('#correction-count').textContent(),/^0 saved/);
  checks.push('Failed clear rolls back both stores; retry clears records and recomputes result');
  await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  await page.locator('#clear-message').click();
  assert.equal(await page.locator('#message').inputValue(),'');
  assert.equal(await page.locator('#quarantine-count').textContent(),'1');
  assert.equal(await page.locator('#result').isVisible(),false);
  await page.locator('#undo-edit').click();
  assert.match(await page.locator('#message').inputValue(),/FREE cash prize/);
  assert.equal(await page.locator('#result').isVisible(),false);
  await page.locator('#clear-message').click();
  checks.push('Clear text preserves saved records; Undo recovers the draft without a stale verdict');
  await page.getByRole('link',{name:'Check a text', exact:true}).focus();
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(()=>document.activeElement.id), 'tab-research');
  await page.keyboard.press('Enter');
  await page.waitForURL('**/#explorer');
  await page.locator('#explorer-title').waitFor();
  assert.equal(await page.locator('#tab-research').getAttribute('aria-current'), 'page');
  assert.equal(await page.locator('[role=tablist]:visible').count(), 0);
  await page.goBack();
  await page.locator('#checker-title').waitFor();
  checks.push('Keyboard links open public examples directly and browser Back restores the checker');
  await context.setOffline(true);
  await page.getByRole('button',{name:'Everyday text',exact:true}).click(); await page.locator('#analyze').click();
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  assert.equal(await page.locator('#offline-notice').isVisible(),true);
  await context.setOffline(false);
  checks.push('Offline notice and local scoring in a loaded tab');
  await page.locator('#tab-research').click(); await page.locator('#tab-database').click();
  await page.route('**/api/demo/**',route=>route.fulfill({status:503,body:'unavailable'}));
  await page.locator('#run-query').click();
  await page.waitForFunction(()=>document.querySelector('#db-status').classList.contains('error'));
  await queryFinished();
  assert.equal(await page.locator('#run-query').isEnabled(),true);
  await page.unroute('**/api/demo/**');
  // Hold one request so in-flight state and duplicate-event handling are observable.
  let release, reached;
  const barrier=new Promise(resolve=>{release=resolve;});
  const started=new Promise(resolve=>{reached=resolve;});
  let heldRequests=0;
  await page.route('**/api/demo/metrics',async route=>{heldRequests++; reached(); await barrier; await route.continue();});
  await page.locator('#query').selectOption('metrics'); await page.locator('#run-query').click();
  await started;
  assert.equal(await page.locator('#run-query').isDisabled(),true);
  assert.equal(await page.locator('#query').isDisabled(),true);
  assert.equal(await page.locator('#query-output tbody tr').count(),0);
  await page.locator('#run-query').dispatchEvent('click');
  assert.equal(heldRequests,1,'Duplicate event started a second query');
  const responsePromise=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/demo/metrics');
  release();
  const response=await responsePromise; assert.equal(response.status(),200);
  const {rows}=await response.json();
  await queryFinished(); await page.unroute('**/api/demo/metrics');
  assert.match(await page.locator('#db-status').textContent(),/rows returned\./);
  assert.equal(await page.locator('.metric-card').count(),rows.length);
  assert.equal(rows.length,2);
  for(const row of rows) {
    const summary=await page.locator('#metrics-summary').textContent();
    assert.ok(summary.includes(row.tp+' / '+(Number(row.tp)+Number(row.fn))+' spam caught'));
    assert.ok(summary.includes(row.fp+' / '+(Number(row.fp)+Number(row.tn))+' legitimate flagged'));
  }
  checks.push('SQL error recovery, in-flight locking and summaries match the current live response');
  await page.screenshot({path:output+'/database.png',fullPage:true});
  for(const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'SQL overflow at '+width);
    await page.locator('#tab-check').click();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Message UI overflow at '+width);
    await page.locator('#tab-research').click(); await page.locator('#tab-database').click();
  }
  checks.push('Message and SQL workspaces fit 320, 390, 768 and 1440 pixels');
  await page.setViewportSize({width:1440,height:1100}); await page.locator('#tab-check').click();
  await clearSaved();
  await page.getByRole('button',{name:'Prize offer',exact:true}).click(); await page.locator('#analyze').click();
  await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  await page.locator('#mark-ham').click();
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Looks legitimate');
  await page.locator('input[value=catch]').check();
  await page.evaluate(()=>{
    window.originalRemove=Storage.prototype.removeItem;
    Storage.prototype.removeItem=function(key){
      if(key==='scard-profile') throw new DOMException('Synthetic preference removal failure','SecurityError');
      return window.originalRemove.call(this,key);
    };
  });
  await clearSaved();
  assert.equal(await page.locator('#quarantine-count').textContent(),'0');
  assert.match(await page.locator('#correction-count').textContent(),/^0 saved/);
  assert.equal(await page.locator('input[name=filtering]:checked').inputValue(),'protect');
  assert.match(await page.locator('#status').textContent(),/could not remove its saved profile preference/);
  assert.equal(await page.evaluate(()=>localStorage.getItem('scard-profile')),'catch');
  assert.deepEqual(await page.evaluate(async()=>{
    const store=await import('/store.mjs');
    return [(await store.savedMessages()).length,(await store.savedCorrections()).length];
  }),[0,0]);
  await page.evaluate(()=>{Storage.prototype.removeItem=window.originalRemove; delete window.originalRemove;});
  await clearSaved();
  checks.push('Preference removal failure does not leave stale corrections after successful message deletion');
  await page.screenshot({path:output+'/frontend.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:output+'/frontend_mobile.png',fullPage:true});
  const failed=await context.newPage();
  await failed.route('**/public/model.json',route=>route.fulfill({status:503,body:'unavailable'}));
  await failed.goto(appUrl); await failed.locator('#retry-model').waitFor({state:'visible'});
  assert.equal(await failed.locator('#analyze').isDisabled(),true);
  await failed.unroute('**/public/model.json'); await failed.locator('#retry-model').click(); await ready(failed);
  assert.match(await failed.locator('#model-status-text').textContent(),/Ready/);
  await failed.close();
  checks.push('Model download failure can be retried without a page reload');
  const blocked=await browser.newContext();
  try {
    await blocked.addInitScript(()=>{
      Object.defineProperty(window,'indexedDB',{value:{open(){throw new DOMException('Storage blocked','SecurityError');}}});
    });
    const limited=await blocked.newPage(); limited.on('pageerror',error=>errors.push(error.message));
    await limited.goto(appUrl); await ready(limited);
    await limited.getByRole('button',{name:'Prize offer',exact:true}).click(); await limited.locator('#analyze').click();
    assert.equal(await limited.locator('#verdict').textContent(),'Likely spam');
    assert.equal(await limited.locator('#quarantine').isDisabled(),true);
    assert.match(await limited.locator('#status').textContent(),/storage is unavailable/);
  } finally { await blocked.close(); }
  checks.push('Unavailable browser storage preserves local checks and disables saving');
  const mobile = await browser.newContext({viewport:{width:320,height:640}});
  try {
    await mobile.addInitScript(() => {
      window.personalReads = {stores:0, preferences:0};
      const open = IDBFactory.prototype.open;
      IDBFactory.prototype.open = function(name, ...args) {
        if (name === 'scard-local-v1') window.personalReads.stores++;
        return open.call(this, name, ...args);
      };
      const read = Storage.prototype.getItem;
      Storage.prototype.getItem = function(key) {
        if (key === 'scard-profile') window.personalReads.preferences++;
        return read.call(this, key);
      };
    });
    const phone = await mobile.newPage();
    let downloads = 0;
    phone.on('request', req => {if (new URL(req.url()).pathname === '/public/model.json') downloads++;});
    await phone.goto(appUrl + '/#presentation/team/evidence');
    await phone.locator('#pr-password').waitFor();
    assert.equal(await phone.getByRole('link',{name:'Presentation',exact:true}).getAttribute('aria-current'),'true');
    const response = phone.waitForResponse(r => new URL(r.url()).pathname === '/api/demo/distribution');
    await phone.evaluate(()=>{location.hash = 'database/distribution';});
    const split = await (await response).json();
    await phone.waitForFunction(()=>document.querySelector('#database-panel').getAttribute('aria-busy')==='false');
    assert.equal(await phone.locator('#query').inputValue(),'distribution');
    assert.equal(await phone.locator('#query-output tbody tr').count(),split.rows.length);
    assert.equal(downloads,0);
    assert.deepEqual(await phone.evaluate(()=>window.personalReads), {stores:0, preferences:0});
    await phone.getByRole('link',{name:'Check a text', exact:true}).click();
    await ready(phone);
    assert.equal(downloads,1);
    assert.deepEqual(await phone.evaluate(()=>window.personalReads), {stores:1, preferences:1});
  } finally { await mobile.close(); }
  checks.push('A direct team or public data visit needs no checker download or private storage access; opening the checker initializes it once');
  assert.deepEqual(errors,[]);
  await fs.writeFile(output+'/results.json',JSON.stringify({app_url:appUrl,checks,passed:checks.length,page_errors:errors},null,2)+'\n');
  await context.tracing.stop();
  console.log('Frontend interaction checks passed: '+checks.length);
} catch(error) {
  await page.screenshot({path:output+'/failure.png',fullPage:true}).catch(()=>{});
  await fs.writeFile(output+'/failure.json',JSON.stringify({error:error.stack,page_errors:errors},null,2)+'\n');
  await context.tracing.stop({path:output+'/trace.zip'}).catch(()=>{});
  throw error;
} finally {
  await browser.close();
}
