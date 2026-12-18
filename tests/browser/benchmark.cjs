// Helpers for account.cjs. Exercise the real queue with synthetic CSVs only.
const assert = require('node:assert/strict')
const { readFile } = require('node:fs/promises')

const upload = (name, csv)=>({name:name+'.csv', mimeType:'text/csv', buffer:Buffer.from(csv)})
const action = (page, key)=>page.locator('[data-action="'+key+'"]').first().click()
const navigate = (page, key)=>page.locator('nav [href="#'+key+'"]').click()

function inputs(extra=false) {
  const suffix = extra ? ',LDH' : ''
  const train = ['USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE'+suffix,
    ...Array.from({length:96}, (_, i)=>{
      const values = ['A'+i, i%2+1, 110+(i*31)%900, i%4<2 ? 0 : 1, 42+Math.floor((900-(i*31)%900)/34)+(i*13)%11]
      if (extra) values.push(140+(i*47)%110)
      return values.join(',')
    })
  ].join('\n')
  const test = 'USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE'+suffix+'\n'+
    '00000054,1,58,1,52'+(extra?',172':'')+'\n00000001,2,,,53'+(extra?',199':'')
  return {train, test}
}

async function download(page, selector) {
  const pending = page.waitForEvent('download')
  await page.locator(selector).click()
  const file = await pending
  return readFile(await file.path(), 'utf8')
}

async function checkCSV(page, full, masked) {
  await navigate(page, 'validation')
  const check = async(csv, expected)=>{
    await page.locator('#submission').setInputFiles(upload('submission', csv))
    await action(page,'validate')
    await page.locator('.feedback.'+expected).waitFor()
  }
  await check(full,'valid')
  await check(masked,'error')
  await check(full.replace(/00000054,[^\n]+/, '00000054,Inf'),'error')
  await page.locator('#alternate').check()
  await page.locator('#reference').setInputFiles(upload('test','USUBJID\n001\n002'))
  await check('USUBJID,prediction\n002,0\n001,1','valid')
  await navigate(page,'models')
  const html = await download(page,'[data-action="downloadReport"]')
  assert.match(html,/Progression analysis/)
  assert.match(html,/Content-Security-Policy/)
  assert(!html.includes('00000054'))
  await navigate(page,'overview')
}

async function start(page, model, folds, repeats=1) {
  await page.selectOption('#bm-model',model)
  await page.selectOption('#bm-folds',String(folds))
  await page.selectOption('#bm-repeats',String(repeats))
  const result = page.waitForResponse(res=>res.url().endsWith('/api/benchmark'))
  await page.locator('#run-start').click()
  const response = await result
  assert.equal(response.ok(),true)
  const {id} = await response.json()
  await page.locator('.run-select[data-run="'+id+'"]').waitFor()
  return id
}

async function cancel(page, id) {
  await page.locator('[data-action=cancelRun][data-run="'+id+'"]').click()
  await action(page,'confirmRunCancel')
  await page.locator('.run-row[data-status=cancelled] [data-run="'+id+'"]').waitFor({timeout:60000})
}

async function guestRuns(page) {
  await navigate(page,'benchmark')
  await page.locator('.run-empty').waitFor()
  assert.equal(await page.locator('[data-action=runImport]').count(),0)
  // Use enough folds to observe a live checkpoint and a queued cancellation.
  const first = await start(page,'all',5,5)
  const second = await start(page,'rsf',3)
  await cancel(page,second)
  await page.locator('.run-select[data-run="'+first+'"]').click()
  await page.locator('#run-result [data-kind=json]').waitFor({timeout:60000})
  const bar = page.locator('.run-row[data-status=running] progress')
  assert(Number(await bar.getAttribute('value'))>0)
  await cancel(page,first)
  const checkpoint = JSON.parse(await download(page,'#run-result [data-kind=json]'))
  assert.equal(checkpoint.partial,true)
  assert(checkpoint.completed_folds.length>0)
  assert.equal(await page.locator('#run-result [data-kind=csv]').count(),0)
  await navigate(page,'overview')
}

async function accountRuns(page) {
  await navigate(page,'benchmark')
  // Guest records must not appear in the user's history.
  await page.locator('.run-empty').waitFor()
  assert.equal(await page.locator('#bm-full').isChecked(),false)
  const first = await start(page,'elastic',2)
  const completed = id=>page.locator('.run-row[data-status=completed] [data-run="'+id+'"]').waitFor({timeout:60000})
  await completed(first)
  await page.locator('#run-result .eligibility').waitFor()
  await page.locator('#run-result .benchmark-scores').waitFor()
  assert.equal(await page.locator('#run-result [data-kind=csv]').count(),0)
  await action(page,'reviewRun')
  await page.locator('.run-review .run-plots').waitFor()
  assert.equal(await page.inputValue('#bm-detail'),'elastic')
  assert.match(await page.locator('#run-detail').innerText(), /Uno C/)
  await action(page,'close')
  const html = await download(page,'[data-kind=html]')
  assert.match(html,/Survival model comparison/)
  const result = JSON.parse(await download(page,'[data-kind=json]'))
  assert.equal(result.export.masked,true)
  assert.equal(result.eligibility.early,1)
  assert.equal(result.eligibility.missing,1)
  const aliases = await download(page,'[data-kind=masked]')
  assert.match(aliases,/^USUBJID,prediction\nrow-00001,/)

  await action(page,'runImport')
  for(const [key,contents] of Object.entries(inputs(true))){
    await page.locator('#run-'+key).setInputFiles(upload(key,contents))
  }
  await action(page,'useRunFiles')
  await page.locator('#bm-full').check()
  await page.selectOption('#bm-imputation','knn')
  const second = await start(page,'xgb',3)
  await completed(second)
  const full = await download(page,'[data-kind=csv]')
  assert.match(full,/^USUBJID,prediction\n00000054,/)
  const masked = await download(page,'[data-kind=masked]')
  assert.equal(masked, full.replace('00000054,','row-00001,').replace('00000001,','row-00002,'))
  const table = page.locator('.run-diff')
  assert.match(await table.innerText(),/Added\s+LDH/)
  assert.match(await table.innerText(),/SHA-256/)
  assert.match(await table.innerText(),/Score/)
  await page.selectOption('#bm-base',second)
  assert.equal(await page.inputValue('#bm-current'),first)
  assert.match(await table.innerText(),/Removed\s+LDH/)
  await page.locator('.run-select[data-run="'+first+'"]').click()
  await page.locator('#run-result .run-details summary').click()
  assert((await page.locator('#run-result .run-details').innerText()).includes(first))
  await page.reload()
  await completed(first)
  await completed(second)
  await navigate(page,'overview')
  return [first,second]
}

module.exports = {inputs,checkCSV,guestRuns,accountRuns}
