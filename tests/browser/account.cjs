// Optional UI smoke test. Activate the installed bcp environment and make Playwright
// available to Node.js (18+). Omit CHROMIUM_PATH to use Playwright's bundled Chromium.
// CHROMIUM_PATH=/usr/bin/chromium node tests/browser/account.cjs
// Uses only synthetic records, random credentials and a temporary server directory.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { createHash, randomUUID } = require('node:crypto')
const { once } = require('node:events')
const { mkdtemp, readFile, rm, stat } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { createInterface } = require('node:readline')

async function upload(page, root) {
  const train = ['USUBJID,STUDYTYPE,PROGRESSDAY,PROGRESS,AGE',
    ...Array.from({length: 20}, (_, i) =>
      ['A'+i, i%2+1, 100+20*i, i%3===0 ? 0 : 1, 54+i%5].join(','))
  ].join('\n')
  const test = 'USUBJID,STUDYTYPE,AGE\n00000054,1,52\n00000001,2,53'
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
  assert.equal(await page.locator('.stat strong').first().textContent(), '22')
  return report.manifest
}

async function exported(page, action, filename, checksum) {
  const pending = page.waitForEvent('download')
  await page.locator('[data-action="'+action+'"]').click()
  const download = await pending
  assert.equal(download.suggestedFilename(), filename)
  const csv = await readFile(await download.path(), 'utf8')
  assert.equal(createHash('sha256').update(csv).digest('hex'), checksum)
  assert.equal(csv.trim().split('\n').length, 3)
  return csv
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
  await action('account')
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
  await action('account')
  await action('clearForm')
  await action('wipe')
  await page.waitForFunction(size=>document.querySelector('.stat strong')?.textContent===size, demoSize)
  assert.equal(await page.locator('input[type=file]').count(), 0)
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
  assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length), 0)
  assert.deepEqual(errors, [])
}

async function run(browser, token) {
  const dir = await mkdtemp(join(tmpdir(), 'oncolens-ui-'))
  const context = await browser.newContext({viewport:{width:390, height:860}})
  const child = spawn('python', ['-c', 'from bcp.server import serve; serve(0)'], {
    cwd:dir, env:{...process.env, BCP_SESSION_TOKEN:token}, stdio:['ignore', 'pipe', 'inherit']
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
main().catch(err=>{console.error(err); process.exitCode = 1})
