// Phase 7C browser acceptance (scenario 20): historical import and stock-conflict review in a real
// browser, plus the sync contract end to end over HTTP. Not part of CI. Requires playwright-core and a
// system Chrome outside this repository (no package.json change), an isolated preview (BASE / API env
// vars) seeded with the synthetic demo (ACCEPT_CREDENTIALS=<data dir>/preview-account.txt).
// Synthetic data only: the export is backend/tests/fixtures/brewbench_export_synthetic.json. Never point
// it at personal data or a real device.
import { chromium } from 'playwright-core'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { authorizeNodeFetch, signInContext } from './auth.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOTS = process.env.SHOTS ?? path.join(HERE, '..', 'shots', 'sync')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5271'
const API = process.env.API ?? 'http://127.0.0.1:8071/api/v1'
const EXPORT = process.env.EXPORT ?? path.join(HERE, '..', '..', 'backend', 'tests', 'fixtures', 'brewbench_export_synthetic.json')
fs.mkdirSync(SHOTS, { recursive: true })

const results = []; const consoleErrors = []; const failedReqs = []
const note = (id, ok, msg) => { results.push({ id, ok, msg }); console.log(ok ? 'PASS' : 'FAIL', id, msg ?? '') }
let stop = false
async function step(id, fn, critical = true) {
  if (stop) return note(id, false, 'skipped: earlier critical step failed')
  try { const m = await fn(); note(id, m?.ok ?? true, m?.msg ?? ''); if (m?.ok === false && critical) stop = true }
  catch (e) { note(id, false, 'EXC ' + String(e.message).split('\n')[0]); if (critical) stop = true }
}
const j = async (p, init) => { const r = await fetch(API + p, init); return { status: r.status, body: r.status === 204 ? null : await r.json() } }
const post = (p, body, headers = {}) => j(p, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) })
const uid = () => crypto.randomUUID()
const DEVICE = uid()
const ops = (...operations) => post('/sync/operations', { device_id: DEVICE, device_label: 'Acceptance phone', operations })
const op = (type, payload, op_id = uid()) => ({ op_id, type, payload })

async function drain(cursor) {
  const out = []
  for (;;) {
    const r = await j('/sync/changes?limit=50' + (cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''))
    if (r.status !== 200) throw new Error(`changes ${r.status} ${JSON.stringify(r.body)}`)
    out.push(...r.body.changes); cursor = r.body.next_cursor
    if (!r.body.has_more) return { changes: out, cursor }
  }
}

await authorizeNodeFetch(API)
const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function mkctx({ signIn = true, ...opts } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts })
  if (signIn) await signInContext(ctx, BASE)
  const page = await ctx.newPage()
  // The signed-out context exists to see the sign-in screen; its expected 401 is not an error.
  page.on('console', (m) => { if (signIn && m.type() === 'error') consoleErrors.push(`[${page.url()}] ${m.text()}`) })
  page.on('pageerror', (e) => consoleErrors.push(`[${page.url()}] PAGEERROR ${e.message}`))
  page.on('response', (r) => { if (r.status() >= 500) failedReqs.push(`${r.request().method()} ${r.url()} -> ${r.status()}`) })
  return { ctx, page }
}
const { page } = await mkctx()
const shot = (n, p = page) => p.screenshot({ path: path.join(SHOTS, n + '.png'), fullPage: true })

let cursor
let conflictCoffee
await step('S01 bootstrap returns the seeded library in pages', async () => {
  const meta = await j('/sync/meta')
  const { changes, cursor: c } = await drain()
  cursor = c
  const coffees = changes.filter((x) => x.type === 'coffee').length
  return { ok: meta.body.contract_version === 1 && coffees >= 14 && changes.every((x) => !x.deleted), msg: `${changes.length} changes, ${coffees} coffees` }
})

await step('S04 mobile registration reaches the desktop library', async () => {
  conflictCoffee = { id: uid(), bag: uid() }
  const r = await ops(op('register_coffee', { coffee_id: conflictCoffee.id, name: 'Acceptance Phone Coffee',
    bag: { id: conflictCoffee.bag, purchased_weight_mg: 20000 } }))
  await page.goto(BASE + '/library?q=Acceptance')
  await page.getByText('Acceptance Phone Coffee').first().waitFor({ timeout: 10000 })
  return { ok: r.body.results[0].outcome === 'applied' }
})

await step('S03 desktop change appears in the incremental feed', async () => {
  const lib = await j('/coffees?q=Acceptance%20Phone')
  const id = lib.body.items[0].id
  const patch = await fetch(API + `/coffees/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'X-BeanLog-CSRF': '1' }, body: JSON.stringify({ process: 'Washed' }) })
  const { changes, cursor: c } = await drain(cursor)
  cursor = c
  const hit = changes.find((x) => x.type === 'coffee' && x.id === conflictCoffee.id)
  return { ok: patch.status === 200 && hit?.data?.process === 'Washed', msg: `${changes.length} new change(s)` }
})

await step('S08/S09 offline brew over the stock is kept as a pending conflict', async () => {
  const brew = op('complete_brew', { brew_id: uid(), coffee_id: conflictCoffee.id, bag_id: conflictCoffee.bag,
    brewed_at: new Date(Date.now() - 3600e3).toISOString(), dose_mg: 25000, review: { enjoyment: 7, observed_notes: ['stone fruit'] } })
  const first = await ops(brew)
  const replay = await ops(brew)
  const res = first.body.results[0]
  return { ok: res.outcome === 'recorded_with_conflict' && res.conflict.code === 'insufficient_stock' && replay.body.results[0].replayed === true,
    msg: `${res.conflict?.available_mg} mg available` }
})

await step('S20a conflict review page shows the brew and explains nothing was deducted', async () => {
  await page.goto(BASE + '/lab/mobile')
  await page.getByRole('heading', { name: 'Needs your decision' }).waitFor()
  const card = page.getByTestId('observation').filter({ hasText: 'Acceptance Phone Coffee' }).first()
  await card.waitFor()
  const text = await card.innerText()
  await shot('01-conflicts')
  return { ok: /Nothing was deducted/.test(text) && /25 g/.test(text) && /Enjoyment 7\/10/.test(text) }
})

await step('S20b resolve requires an explicit choice, then records without deduction', async () => {
  const card = page.getByTestId('observation').filter({ hasText: 'Acceptance Phone Coffee' }).first()
  await card.getByRole('button', { name: 'Resolve…' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.waitFor()
  const option = await dialog.locator('option').filter({ hasText: '20 g left' }).getAttribute('disabled')
  await dialog.getByRole('button', { name: 'Resolve' }).click()
  await dialog.getByText('Choose the bag this coffee came from.').waitFor()
  await shot('02-resolve-dialog')
  await dialog.getByLabel('Keep the brew without deducting stock').check()
  await dialog.getByRole('button', { name: 'Resolve' }).click()
  await dialog.getByText('Say why no stock should be deducted.').waitFor()
  await dialog.getByLabel(/Reason/).fill('Brewed from a sample bag that was never logged')
  await dialog.getByRole('button', { name: 'Resolve' }).click()
  await page.getByText('Kept without deducting stock').first().waitFor()
  const pending = await j('/brew-observations?status=pending')
  const bags = await j('/bags?q=Acceptance')
  return { ok: option !== null && pending.body.total === 0, msg: `insufficient bag disabled; ${bags.status}` }
})

await step('S20c import validates as a dry run, then commits', async () => {
  const before = await j('/brew-observations?origin=import')
  await page.goto(BASE + '/lab/import')
  await page.getByLabel(/Brew Bench export/).setInputFiles(EXPORT)
  const report = page.getByTestId('import-report')
  await report.waitFor()
  const dry = await report.innerText()
  const mid = await j('/brew-observations?origin=import')
  await shot('03-import-dry-run')
  await page.getByRole('button', { name: 'Import', exact: true }).click()
  await page.getByText('View imported brews').waitFor()
  const after = await j('/brew-observations?origin=import')
  await shot('04-import-done')
  return { ok: /Validation report/.test(dry) && mid.body.total === before.body.total && after.body.total === before.body.total + 3,
    msg: `${after.body.total} imported brews` }
})

await step('S14 re-importing the same file adds nothing', async () => {
  await page.goto(BASE + '/lab/import')
  await page.getByLabel(/Brew Bench export/).setInputFiles(EXPORT)
  await page.getByTestId('import-report').waitFor()
  await page.getByRole('button', { name: 'Import', exact: true }).click()
  await page.getByText('Everything in this file was already imported.').waitFor()
  const after = await j('/brew-observations?origin=import')
  return { ok: after.body.total === 3 }
})

await step('S13/S15 imported history shows source values and provenance; no stock touched', async () => {
  await page.goto(BASE + '/lab/imported')
  const card = page.getByTestId('observation').filter({ hasText: 'Synthetic Halo Beriti' }).first()
  await card.waitFor()
  const text = await card.innerText()
  const script = await page.locator('script').filter({ hasText: "alert('x')" }).count()
  await shot('05-imported-history')
  const bags = await j('/bags?limit=200')
  const noBags = !bags.body.items.some((b) => /Synthetic Halo/.test(b.coffee?.name ?? b.coffee_name ?? ''))
  return { ok: /Brew Bench rating 5\/5/.test(text) && /20 g dose/.test(text) && /24 clicks · grinder unknown/.test(text)
    && /source id/.test(text) && /<script>/.test(text) && script === 0 && noBags, msg: 'untrusted note rendered as text' }
})

await step('S20d empty, error and unauthorized states', async () => {
  const { page: anon } = await mkctx({ signIn: false })
  await anon.goto(BASE + '/lab/import')
  await anon.getByRole('button', { name: /sign in/i }).first().waitFor({ timeout: 10000 })
  await shot('06-unauthorized', anon)
  await page.goto(BASE + '/lab/import')
  await page.getByLabel(/Brew Bench export/).setInputFiles({ name: 'broken.json', mimeType: 'application/json', buffer: Buffer.from('{nope') })
  await page.getByText('This is not a Brew Bench JSON export.').waitFor()
  await page.goto(BASE + '/lab/imported?batch=01900000-0000-7000-8000-0000000000ff')
  await page.getByRole('heading', { name: 'No imported brews' }).waitFor()
  await shot('07-states')
  return { ok: true }
})

await step('S20e mobile layout has no horizontal overflow', async () => {
  const { page: phone } = await mkctx({ viewport: { width: 390, height: 844 } })
  let worst = 0
  for (const p of ['/lab/mobile', '/lab/imported', '/lab/import']) {
    await phone.goto(BASE + p)
    await phone.waitForLoadState('networkidle')
    worst = Math.max(worst, await phone.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
  }
  await shot('08-phone-imported', phone)
  return { ok: worst <= 0, msg: `overflow ${worst}px` }
})

await step('S17 deletion arrives as a tombstone', async () => {
  const lib = await j('/coffees?q=Synthetic%20Fazenda')
  const target = (await j('/coffees?q=Acceptance%20Phone')).body.items[0]
  const del = await fetch(API + `/coffees/${target.id}`, { method: 'DELETE', headers: { 'X-BeanLog-CSRF': '1' } })
  const { changes } = await drain(cursor)
  const tomb = changes.find((x) => x.id === conflictCoffee.id)
  // A coffee with a recorded brew cannot be deleted; then an archive must sync instead.
  if (del.status === 409) {
    await fetch(API + `/coffees/${target.id}/archive`, { method: 'POST', headers: { 'X-BeanLog-CSRF': '1' } })
    const again = await drain(cursor)
    const arch = again.changes.find((x) => x.id === conflictCoffee.id)
    return { ok: !!arch?.data?.archived_at, msg: 'protected by its brew; archived instead' }
  }
  return { ok: tomb?.deleted === true && lib.status === 200 }
})

await browser.close()
const failed = results.filter((r) => !r.ok)
console.log(`\n${results.length - failed.length}/${results.length} passed; console errors: ${consoleErrors.length}; 5xx: ${failedReqs.length}`)
for (const e of [...consoleErrors, ...failedReqs]) console.log('  ', e)
process.exit(failed.length || consoleErrors.length || failedReqs.length ? 1 : 0)
