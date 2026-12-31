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
    for (const dir of ['both','synthetic','replay','live']) {
      const folder=path.join(root,dir);
      if (!fs.existsSync(folder)) continue;
      const docs=fs.readdirSync(folder).filter(f=>f.endsWith('.json')&&!['ledger.json','summary.json'].includes(f))
        .map(f=>[f.slice(0,-5),JSON.parse(fs.readFileSync(path.join(folder,f)))]);
      const rows=docs.flatMap(([,d])=>d.decisions);
      await page.goto(pathToFileURL(path.join(dir==='both'?root:folder,'TRAINING_SELECTION_REPORT.html')).href);
      const visible=page.locator('tbody tr:visible');
      assert.equal(await visible.count(),rows.length);
      for (const [category,code,file] of [
        ['teach','TEACH','SELECTED_TRAINING_CONTENT'],['exclude','EXCLUDE','EXCLUDED_CONTENT'],
        ['reference','SUPPORTING','SUPPORTING_REFERENCES'],['review','REVIEW','UNRESOLVED_CONTENT']]){
        const expected=rows.filter(d=>d.final.startsWith(code)).length;
        await page.locator('select').first().selectOption(category);
        assert.equal(await visible.count(),expected);
        assert.equal(fs.readFileSync(path.join(folder,file+'.md'),'utf8').split('\n- ').length-1,expected);
      }
      await page.locator('select').first().selectOption('');
      for (const [name,d] of docs.slice(0,2)){
        await page.locator('select').last().selectOption(name);
        assert.equal(await visible.count(),d.decisions.length);
        const first=d.inventory.units.find(u=>u.eligible);
        await page.locator('input').fill(first.id);
        const text=await visible.first().textContent();
        assert.ok(text.includes(first.text)&&text.includes(first.citation)&&text.includes('dependencies'));
        await page.locator('input').fill('');
      }
      console.log(dir,docs.length,rows.length,'passed');
    }
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

