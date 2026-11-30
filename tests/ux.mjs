// Regression checks for the redesigned demo. Run against the complete application.
// Uses only public examples; private records in a person's own browser are untouched.
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../',import.meta.url));
const output=root+'test-results/ux';
const appUrl=process.env.APP_URL || 'http://localhost:8680';
await fs.mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH});
let context, page;
const errors=[], checks=[], requests=[];

async function ready() {
  await page.waitForFunction(()=>!document.querySelector('#analyze').disabled);
}
async function fullyInView(selector) {
  await page.waitForFunction(selector=>{
    const element=document.querySelector(selector);
    if(!element) return false;
    const rect=element.getBoundingClientRect();
    return rect.width>0 && rect.height>0 && rect.top>=-1 && rect.left>=-1
      && rect.bottom<=innerHeight+1 && rect.right<=innerWidth+1;
  },selector,{timeout:5000});
}
async function choose(index) {
  await page.locator('[data-example="'+index+'"]').click();
  const buttons=await page.locator('[data-example]').evaluateAll(buttons=>buttons.map(button=>({
    example:button.dataset.example, pressed:button.getAttribute('aria-pressed')
  })));
  assert.equal(buttons.length,3,'All three named examples must remain available');
  for(const button of buttons) assert.equal(button.pressed,String(button.example===String(index)));
  return page.locator('#message').inputValue();
}
async function analyze() {
  await page.locator('#analyze').click();
  await page.locator('#result').waitFor({state:'visible'});
}
async function correctionCount(count) {
  await page.waitForFunction(count=>document.querySelector('#correction-count').textContent.startsWith(count+' saved'),count);
}
async function clearSaved() {
  await page.locator('#clear-local').click();
  await page.locator('#confirm-clear').click();
  await page.waitForFunction(()=>!document.querySelector('#clear-dialog').open);
}

try {
  context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
  page=await context.newPage();
  page.on('pageerror',error=>errors.push(error.message));
  context.on('request',request=>requests.push({url:request.url(),method:request.method()}));
  await context.tracing.start({screenshots:true,snapshots:true,sources:true});
  await page.goto(appUrl); await ready();

  assert.equal(await page.locator('#query').inputValue(),'metrics','The presentation-relevant query should be the default');
  assert.equal(await page.locator('#sql-details').evaluate(element=>element.open),false,'SQL details must begin collapsed');
  const announcement=page.locator('#result-announcement');
  assert.equal(await announcement.getAttribute('aria-live'),'polite');
  await fullyInView('#message');
  await fullyInView('#analyze');

  assert.equal(await page.locator('#saved-drawer').evaluate(drawer => drawer.open),false);
  assert.equal(await page.locator('#clear-local').isVisible(),false);
  await page.locator('#open-help').click();
  const dialog=page.locator('#help-dialog');
  const helpSearch=dialog.locator('#help-search');
  await helpSearch.waitFor();
  assert.ok(await helpSearch.evaluate(input => input === document.activeElement));
  const hasSpark=await page.locator('html').getAttribute('data-spark')==='true';
  assert.equal(await dialog.getByText('Read a Spark review decision',{exact:true}).isVisible(),hasSpark);
  await helpSearch.fill('citation');
  assert.ok(await dialog.locator('#help-topics details:visible').count() > 0);
  await helpSearch.fill('nothingmatches');
  assert.equal(await dialog.locator('#help-topics details:visible').count(),0);
  assert.equal(await dialog.locator('#help-empty').isVisible(),true);
  await dialog.locator('#help-reset').click();
  assert.equal(await helpSearch.inputValue(),'');
  await page.keyboard.press('Escape');
  assert.equal(await dialog.isVisible(),false);
  assert.ok(await page.locator('#open-help').evaluate(button => button === document.activeElement));
  await page.keyboard.press('Alt+/');
  await dialog.waitFor();
  await page.setViewportSize({width:320,height:760});
  await helpSearch.fill('citation');
  const topic=dialog.locator('#help-topics details:visible').first();
  await topic.locator('summary').click();
  assert.equal(await topic.evaluate(details => details.open),true);
  assert.ok(await dialog.evaluate(el => el.getBoundingClientRect().width <= innerWidth && el.scrollWidth <= el.clientWidth));
  await dialog.locator('#close-help').click();
  assert.equal(await dialog.isVisible(),false);
  await page.setViewportSize({width:1440,height:1000});
  checks.push('Closed saved-message controls and searchable keyboard help on the initial screen');

  const samples=[];
  for(const index of [0,1,2]) {
    samples.push(await choose(index));
    assert.ok(samples[index].trim(),'A named example loaded an empty message');
  }
  await choose(0);
  await page.locator('#message').press('Meta+Enter');
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  await page.waitForFunction(()=>document.querySelector('#result-announcement').textContent.includes('Likely spam'));
  await fullyInView('#message'); await fullyInView('#verdict');
  checks.push('Mac keyboard shortcut announces the actual verdict; editor and result fit the desktop viewport');

  await page.locator('#message').fill(samples[0]+' Edited.');
  assert.equal(await page.locator('#result').isVisible(),false,'Editing text must remove the previous result');
  assert.deepEqual(await page.locator('[data-example]').evaluateAll(buttons=>buttons.map(button=>button.getAttribute('aria-pressed'))),['false','false','false']);
  await page.locator('#message').fill(samples[0]);
  assert.equal(await page.locator('[data-example="0"]').getAttribute('aria-pressed'),'true','Pasting an exact example should restore its selected state');
  await page.locator('#clear-message').click();
  assert.deepEqual(await page.locator('[data-example]').evaluateAll(buttons=>buttons.map(button=>button.getAttribute('aria-pressed'))),['false','false','false']);
  checks.push('Example selection follows exact editor text; editing and clearing remove stale selection and results');

  // Make two independent corrections and keep a quarantined message. Undo must
  // affect only the currently displayed message, including after a page reload.
  await choose(0); await analyze();
  await page.locator('#mark-ham').click(); await correctionCount(1);
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Looks legitimate');
  await choose(1); await analyze();
  await page.locator('#mark-spam').click(); await correctionCount(2);
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Likely spam');
  await page.locator('#quarantine').click();
  await page.waitForFunction(()=>document.querySelector('#quarantine-count').textContent==='1');
  await choose(0); await analyze();
  assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
  await page.locator('#reset-correction').click(); await correctionCount(1);
  await page.waitForFunction(()=>document.querySelector('#verdict').textContent==='Likely spam');
  assert.equal(await page.locator('#result').isVisible(),true,'Removing a correction must keep its updated result visible');
  await page.waitForFunction(()=>document.activeElement.id==='result');
  assert.equal(await page.locator('#result').getAttribute('tabindex'),'-1','The updated result must be programmatically focusable');
  await fullyInView('#verdict');
  assert.doesNotMatch(await page.locator('#result-explanation').textContent(),/saved correction/i);
  assert.equal(await page.locator('#quarantine-count').textContent(),'1');

  await page.reload(); await ready();
  await choose(0); await analyze();
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam');
  assert.doesNotMatch(await page.locator('#result-explanation').textContent(),/saved correction/i);
  await choose(1); await analyze();
  assert.equal(await page.locator('#verdict').textContent(),'Likely spam','The other message correction was removed');
  assert.match(await page.locator('#result-explanation').textContent(),/saved correction/i);
  await correctionCount(1);
  assert.equal(await page.locator('#quarantine-count').textContent(),'1','Undo removed unrelated quarantine data');
  assert.equal(await page.locator('.quarantine-text').textContent(),samples[1]);
  checks.push('Undo focuses the visible updated result and removes only the current correction across reload; other saved records persist');

  await page.locator('#view-quarantine').click();
  await page.waitForFunction(()=>document.activeElement.id==='quarantine-panel');
  assert.equal(await page.locator('#quarantine-panel').getAttribute('tabindex'),'-1');
  await fullyInView('.quarantine-text');
  await page.getByRole('button',{name:'Restore',exact:true}).click();
  await page.waitForFunction(text=>document.querySelector('#message').value===text
    && document.querySelector('#quarantine-count').textContent==='0'
    && document.activeElement.id==='message',samples[1]);
  await fullyInView('#message');
  assert.equal(await page.locator('#result').isVisible(),false,'Restore must not retain a result for different text');
  checks.push('Saved-message shortcut moves focus to quarantine; restore returns focus and viewport to the editor');

  // Check keyboard behavior of the existing destructive dialog without clearing.
  await page.locator('#clear-local').click();
  for(const key of ['Tab','Tab','Tab','Shift+Tab']) {
    await page.keyboard.press(key);
    assert.equal(await page.locator('#clear-dialog').evaluate(dialog=>dialog.contains(document.activeElement)),true,'Focus escaped the modal dialog');
  }
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#clear-dialog').evaluate(dialog=>dialog.open),false);
  assert.equal(await page.locator('#clear-local').evaluate(button=>button===document.activeElement),true);
  await correctionCount(1);
  checks.push('Confirmation dialog traps keyboard focus; Escape returns to its trigger and preserves corrections');

  const [response]=await Promise.all([
    page.waitForResponse(response=>new URL(response.url()).pathname==='/api/demo/metrics'),
    page.locator('#show-metrics').click()
  ]);
  assert.equal(response.status(),200,'Evidence shortcut must run a real successful SQL query');
  const result=await response.json();
  await page.waitForFunction(()=>document.querySelector('#database-panel').getAttribute('aria-busy')==='false');
  assert.equal(new URL(page.url()).hash,'#database/metrics');
  await page.waitForFunction(()=>document.activeElement.id==='database-title');
  assert.equal(await page.locator('#database-panel').isVisible(),true);
  assert.equal(await page.locator('#query').inputValue(),'metrics');
  assert.equal(result.rows.length,2);
  assert.equal(await page.locator('#query-output tbody tr').count(),result.rows.length);
  assert.equal(await page.locator('.metric-card').count(),result.rows.length);
  assert.equal(await page.locator('#sql-details').evaluate(element=>element.open),false,'SQL should remain optional after the evidence query');
  for(const row of result.rows) {
    const summary=await page.locator('#metrics-summary').textContent();
    assert.ok(summary.includes(row.tp+' / '+(Number(row.tp)+Number(row.fn))+' spam caught'));
    assert.ok(summary.includes(row.fp+' / '+(Number(row.fp)+Number(row.tn))+' legitimate flagged'));
  }
  checks.push('Evidence shortcut focuses the data heading and presents live metrics with optional, collapsed SQL');
  await page.screenshot({path:output+'/evidence-desktop.png',fullPage:true});

  for(const viewport of [{width:1280,height:800},{width:768,height:1000},{width:390,height:844},{width:320,height:800}]) {
    await page.setViewportSize(viewport);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'SQL body overflows at '+viewport.width);
    await page.locator('#tab-check').click();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Checker body overflows at '+viewport.width);
    await choose(2); await analyze();
    assert.equal(await page.locator('#verdict').textContent(),'Looks legitimate');
    if(viewport.width>=1280) {
      await page.evaluate(()=>scrollTo({top:0,behavior:'instant'}));
      await fullyInView('#message'); await fullyInView('#analyze'); await fullyInView('#verdict');
    } else {
      // Clicking the primary control scrolls it into view; the result must remain
      // reachable without horizontal scrolling and have readable, nonzero dimensions.
      await page.locator('#verdict').scrollIntoViewIfNeeded();
      await fullyInView('#verdict');
      assert.ok((await page.locator('#message').boundingBox()).width>=200,'The message input became unusably narrow');
    }
    await page.locator('#tab-research').click(); await page.locator('#tab-database').click();
  }
  checks.push('Real message checking and SQL layouts remain usable at desktop, tablet, and 390/320px mobile widths');

  await page.setViewportSize({width:390,height:844});
  await page.locator('#tab-check').click();
  await choose(2); await analyze();
  await page.screenshot({path:output+'/checker-mobile.png',fullPage:true});
  await clearSaved();
  assert.deepEqual(errors,[]);
  await fs.writeFile(output+'/results.json',JSON.stringify({app_url:appUrl,checks,passed:checks.length,page_errors:errors},null,2)+'\n');
  await context.tracing.stop();
  console.log('Redesigned demo UX checks passed: '+checks.length);
} catch(error) {
  if(page) await page.screenshot({path:output+'/failure.png',fullPage:true}).catch(()=>{});
  await fs.writeFile(output+'/failure.json',JSON.stringify({error:error.stack,page_errors:errors,requests},null,2)+'\n');
  if(context) await context.tracing.stop({path:output+'/trace.zip'}).catch(()=>{});
  throw error;
} finally {
  await browser.close();
}
