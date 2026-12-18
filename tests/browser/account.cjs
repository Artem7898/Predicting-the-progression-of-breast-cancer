// Optional UI smoke test. Activate the installed bcp environment and make Playwright
// available to Node.js (18+). Omit CHROMIUM_PATH to use Playwright's bundled Chromium.
// CHROMIUM_PATH=/usr/bin/chromium node tests/browser/account.cjs
// Uses only synthetic records, random credentials and a temporary server directory.
const { inputs, checkCSV, guestRuns, accountRuns } = require('./benchmark.cjs')
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const { execFileSync, spawn } = require('node:child_process')
const { createHash, randomUUID } = require('node:crypto')
const { once } = require('node:events')
const { mkdtemp, readdir, readFile, rm, stat } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { createInterface } = require('node:readline')

async function upload(page, root) {
  const {train,test} = inputs()
  await page.locator('[data-action="analyze"]').click()
  await page.locator('dialog .feedback.error').waitFor()
  for (const [id, contents] of [['train', train], ['test', test]]) {
    await page.locator('#'+id).setInputFiles({
      name: id+'.csv', mimeType: 'text/csv', buffer: Buffer.from(contents)
    })
  }
  const response = page.waitForResponse(root+'/api/analyze')
  await page.locator('[data-action="analyze"]').click()
  const {report, csv} = await (await response).json()
  assert(!report.patients.some(p=>['00000054', '00000001'].includes(p.id)))
  assert.match(csv, /^USUBJID,prediction\nrow-00001,[^\n]+\nrow-00002,/)
  await page.locator('dialog').waitFor({state:'hidden'})
  assert.equal(await page.locator('.stat strong').first().textContent(), '98')
  await page.locator('.eligibility').waitFor()
  return report.manifest
}

async function exported(page, action, filename, checksum, count=2) {
  const pending = page.waitForEvent('download')
  await page.locator('[data-action="'+action+'"]').click()
  const download = await pending
  assert.equal(download.suggestedFilename(), filename)
  const csv = await readFile(await download.path(), 'utf8')
  assert.equal(createHash('sha256').update(csv).digest('hex'), checksum)
  assert.equal(csv.trim().split('\n').length, count+1)
  return csv
}

async function selectFolder(page, folder) {
  const picker = page.locator('#novartis-folder')
  await picker.waitFor({state:'attached'})
  assert(await picker.evaluate(input=>input.type==='file' && input.webkitdirectory))
  if (!process.env.GITHUB_ACTIONS) {
    await picker.setInputFiles(folder)
    return
  }
  // Hosted Chrome can hang waiting for the native directory picker input event.
  // Reproduce the browser's FileList contract from the same on-disk fixtures.
  const paths = (await readdir(folder, {recursive:true})).filter(p=>p.endsWith('.csv'))
  assert.equal(paths.length, 19)
  const files = await Promise.all(paths.map(async path=>({
    path, csv:await readFile(join(folder,path), 'utf8')
  })))
  await picker.evaluate((input, files)=>{
    const transfer = new DataTransfer()
    for (const {path,csv} of files) {
      const file = new File([csv],path.split('/').at(-1),{type:'text/csv'})
      Object.defineProperty(file,'webkitRelativePath',{value:'novartis/'+path})
      transfer.items.add(file)
    }
    input.files = transfer.files
    input.dispatchEvent(new Event('input',{bubbles:true}))
    input.dispatchEvent(new Event('change',{bubbles:true}))
  }, files)
}

async function novartis(page, root, dir) {
  // Use a different cohort size from the public placeholder.
  const folder = join(dir, 'novartis')
  execFileSync('python', ['-c', `
import os, sys
from pathlib import Path
from test_novartis import sample_files
os.umask(0o077)
for name, raw in sample_files(n_test=7).items():
    path = Path(sys.argv[1]) / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(raw)
`, folder], {cwd:join(__dirname, '..')})
  const action = key=>page.locator('[data-action="'+key+'"]').first().click()
  const navigate = key=>page.locator('nav [href="#'+key+'"]').click()
  const analyze = async key=>{
    const [response] = await Promise.all([
      page.waitForResponse(root+'/api/novartis-analyze'),
      action(key)
    ])
    assert(response.ok())
    const {report,csv} = await response.json()
    assert.equal(csv, undefined)
    assert.equal(report.novartis.features, 57)
    assert.equal(report.novartis.folds, 5)
    assert(report.scores.every(row=>row.c1===null && row.score===null && Number.isFinite(row.c2)))
    assert(report.patients.every(row=>!/[a-f0-9]{16}/.test(row.id)))
    return report
  }
  await action('import')
  await action('novartis')
  await selectFolder(page,folder)
  // Directory enumeration and the browser's change event are asynchronous.
  await page.locator('dialog .file small').filter({hasText:'19 CSV'}).waitFor()
  const first = await analyze('analyze')
  await page.locator('.novartis-summary').waitFor()
  await page.locator(".novartis-summary summary").click()
  assert.match(await page.locator(".novartis-summary details").innerText(), /THERAPY5/)
  const selected = first.scores.find(row=>row.model===first.model)
  const value = await page.locator('.stat strong').last().textContent()
  assert(Math.abs(Number(value)-selected.c2) <= 0.000051)
  await navigate('patients')
  await page.locator('#list tbody').waitFor()
  assert.equal(await page.locator('#list tbody tr').count(), 7)
  await navigate('models')
  await page.locator('tr.chosen').waitFor()
  assert.equal(await page.locator('tr.chosen td').nth(1).textContent(), '—')
  assert.equal(await page.locator('tr.chosen td').nth(3).textContent(), '—')
  const {manifest,model} = await analyze('use-cox')
  assert.equal(model, 'cox')
  await page.locator('[data-action=use-ensemble]').waitFor()
  const full = await exported(page,'export','submission.csv',manifest.submission,7)
  const template = await readFile(join(folder,'sample_submission.csv'), 'utf8')
  const ids = csv=>csv.trim().split('\n').slice(1).map(line=>line.split(',')[0])
  const expected = ids(template)
  assert(ids(full).every((id,i)=>id===expected[i]))
  await action('formatExport')
  const masked = await exported(page,'maskedExport','masked.csv',manifest.masked,7)
  assert(ids(masked).every(id=>/^row-\d+$/.test(id)))
  await navigate('validation')
  for(const [csv,status] of [[full,'valid'],[masked,'error']]){
    await page.locator('#submission').setInputFiles({
      name:'submission.csv', mimeType:'text/csv', buffer:Buffer.from(csv)
    })
    await action('validate')
    await page.locator('.feedback.'+status).waitFor()
  }
  await navigate('benchmark')
  assert(await page.locator('#run-start').isDisabled())
  await navigate('overview')
  await page.locator('.stats').waitFor()
  await page.locator('.novartis-summary').waitFor()
  await action('import')
  await action('reset')
  await page.locator('.novartis-summary').waitFor({state:'detached'})
}

async function exercise(context, root, dir, token) {
  const errors = []
  context.setDefaultTimeout(12000)
  context.on('page', page=>{
    page.on('pageerror', e=>errors.push(e.message))
    page.on('request', req=>{if (!req.url().startsWith(root+'/')) errors.push('external request')})
    page.on('console', msg=>{
      if (msg.type()==='error' && !msg.text().startsWith('Failed to load resource')) errors.push(msg.text())
    })
  })
  const page = await context.newPage()
  const username = 'Лаборатория'
  const password = randomUUID()
  const action = key=>page.locator('[data-action="'+key+'"]').first().click()
  const enter = (name, value)=>page.locator('[name="'+name+'"]').fill(value)
  const submit = ()=>page.locator('form [type="submit"]').click()
  const visible = selector=>page.locator(selector).first().waitFor()
  const checkWidth = async()=>assert(await page.evaluate(()=>document.body.scrollWidth <= innerWidth))
  const login = async()=>{
    await visible('form[data-credentials=login]')
    await enter('username', username)
    await enter('password', password)
    if (token) await enter('token', token)
    await submit()
    await visible('.stats')
  }

  await page.goto(root)
  if (token) {
    await visible('[name=token]')
    assert.equal(await page.locator('nav:visible,.stats').count(), 0)
    await enter('token', token)
    await submit()
  }
  await visible('.stats')
  await checkWidth()
  assert.equal(await page.locator('[data-action=import]').count(), 0)
  await page.locator('nav [href="#validation"]').click()
  await visible('#submission')
  assert.equal(await page.locator('#alternate').count(), 0)
  if (!token) await guestRuns(page)
  else await page.locator('nav [href="#overview"]').click()
  await action('registerForm')
  await enter('username', username)
  await enter('password', password)
  await enter('repeat', password+'x')
  await submit()
  await visible('dialog .feedback.error')
  await enter('repeat', password)
  await submit()
  await page.locator('dialog').waitFor({state:'hidden'})
  await visible('.stats')
  await action('account')
  assert.equal(await page.locator('#account-name').textContent(), username)
  await checkWidth()
  await action('logout')
  await visible('form[data-credentials=login]')
  await page.locator('[data-lang="en"]').click()
  await checkWidth()
  assert.equal(await page.locator('nav:visible,.stats').count(), 0)
  await login()

  const demoSize = await page.locator(".stat strong").first().textContent()
  const other = await context.newPage()
  await other.goto(root)
  await other.locator('.stats').waitFor()
  await page.bringToFront()
  await action('import')
  const manifest = await upload(page, root)
  const full = await exported(page, 'export', 'submission.csv', manifest.submission)
  assert.match(full, /^USUBJID,prediction\n00000054,[^\n]+\n00000001,/)
  await action('formatExport')
  const masked = await exported(page, 'maskedExport', 'masked.csv', manifest.masked)
  assert.equal(masked, full.replace('00000054,', 'row-00001,').replace('00000001,', 'row-00002,'))
  await checkCSV(page, full, masked)
  const runs = token ? [] : await accountRuns(page)
  if (!token) {
    await page.locator('[data-lang="en"]').click()
    await novartis(page, root, dir)
    assert.equal(await page.locator('.stat strong').first().textContent(), demoSize)
    await action('import')
    await upload(page,root)
  }
  await action('account')
  await action('clearForm')
  await action('wipe')
  await page.waitForFunction(size=>document.querySelector('.stat strong')?.textContent===size, demoSize)
  assert.equal(await page.locator('input[type=file]').count(), 0)
  for (const id of runs) await stat(join(dir, 'artifacts/runs', id))
  await action('account')
  await action('logout')
  await visible('form[data-credentials=login]')
  await other.locator('form[data-credentials=login]').waitFor()

  await login()
  await action('account')
  await action('deleteForm')
  await enter('password', randomUUID())
  await submit()
  await visible('dialog .feedback.error')
  await enter('password', password)
  await submit()
  await page.locator('dialog').waitFor({state:'hidden'})
  await visible(token ? 'form[data-credentials=login]' : '.stats')
  assert.equal((await fetch(root+'/api/session').then(res=>res.json())).account, false)
  await assert.rejects(stat(join(dir, 'artifacts/web-account.json')), {code:'ENOENT'})
  for (const id of runs) {
    await assert.rejects(stat(join(dir, 'artifacts/runs', id)), {code:'ENOENT'})
  }
  assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length), 0)
  assert.deepEqual(errors, [])
}

async function run(browser, token) {
  const dir = await mkdtemp(join(tmpdir(), 'oncolens-ui-'))
  const context = await browser.newContext({viewport:{width:390, height:860}})
  const env = {...process.env, BCP_SESSION_TOKEN:token, BCP_CONTAINER_NETWORK:'0'}
  delete env.BCP_ARTIFACT_KEY
  const child = spawn('python', ['-c', 'from bcp.server import serve; serve(0)'], {
    cwd:dir, env, stdio:['ignore', 'pipe', 'inherit']
  })
  const closed = once(child, 'close')
  try {
    const lines = createInterface({input:child.stdout})
    const {value} = await lines[Symbol.asyncIterator]().next()
    const root = value?.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]
    assert(root, 'Cannot start local bcp server')
    await exercise(context, root, dir, token)
    console.log('Account workflow passed, token required:', Boolean(token))
  } finally {
    await context.close()
    child.kill('SIGINT')
    await closed
    await rm(dir, {recursive:true})
  }
}

async function main() {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
  try {
    await run(browser, '')
    await run(browser, randomUUID())
  } finally {
    await browser.close()
  }
}
main().catch(err=>{
  // A check annotation identifies the failing test without embedding page contents.
  if (process.env.GITHUB_ACTIONS) {
    const frames = String(err.stack).match(/(?:account|benchmark)\.cjs:\d+:\d+/g) || []
    const kind = String(err.name).replace(/[^a-zA-Z]/g,'')
    const operation = String(err.message).match(/^(?:locator|page|browser)\.\w+/)?.[0] || ''
    console.error('::error title=Browser workflow::'+[kind,operation,...frames].join(' '))
  }
  console.error(err)
  process.exitCode = 1
})
