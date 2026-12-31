const {chromium} = require('../../frontend/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');
(async () => {
  const root = path.resolve(process.argv[2]);
  const browser = await chromium.launch({channel:'msedge'});
  try {
    const page = await browser.newPage();
    const docs = ['paired','samples'].flatMap(dir => fs.readdirSync(path.join(root,dir))
      .filter(f=>f.endsWith('.json') && f.includes('-')).map(f=>JSON.parse(fs.readFileSync(path.join(root,dir,f)))));
    const rows = docs.flatMap(d=>d.decisions);
    await page.goto(pathToFileURL(path.join(root,'TRAINING_SELECTION_REPORT.html')).href);
    const visible = page.locator('tbody tr:visible');
    assert.equal(await visible.count(),rows.length);
    for (const [category,code,file] of [
      ['teach','TEACH','SELECTED_TRAINING_CONTENT'],['exclude','EXCLUDE','EXCLUDED_CONTENT'],
      ['reference','SUPPORTING','SUPPORTING_REFERENCES'],['review','REVIEW','UNRESOLVED_CONTENT']]){
      const expected = rows.filter(d=>d.final.startsWith(code)).length;
      await page.locator('select').first().selectOption(category);
      assert.equal(await visible.count(),expected);
      assert.equal(fs.readFileSync(path.join(root,file+'.md'),'utf8').split('\n- ').length-1,expected);
      console.log(category,expected);
    }
    await page.locator('select').first().selectOption('');
    await page.locator('select').last().selectOption('historical-scope-combined');
    assert.equal(await visible.count(),2);
    await page.locator('input').fill('beacon');
    assert.equal(await visible.count(),1);
    assert.match(await visible.innerText(),/This guide covers tidal beacon operation\./);
    assert.match(await visible.innerText(),/M01-REQ-001.*p\. 1/);
    console.log('Passed',docs.length,rows.length);
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

