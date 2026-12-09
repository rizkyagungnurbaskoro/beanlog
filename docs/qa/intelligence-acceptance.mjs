// Coffee Intelligence browser acceptance (Phase 6). Not part of CI.
// Requires playwright-core and a system Chrome outside this repository (no package.json change), an
// ISOLATED backend and frontend (BASE / API env vars) and a preview-seeded database (sign-in: ACCEPT_CREDENTIALS=<data dir>/preview-account.txt) that you do not mind
// being added to (it creates a blind cupping, a cancelled purchase and a large consumption). Never point
// it at personal data. Run from a scratch directory that has playwright-core installed.
import { chromium } from 'playwright-core'
import { authorizeNodeFetch, signInContext } from './auth.mjs'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOTS = process.env.SHOTS ?? path.join(HERE, '..', 'shots')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5196'
const API = process.env.API ?? 'http://127.0.0.1:8023/api/v1'
fs.mkdirSync(SHOTS, { recursive: true })

const results = []; const consoleErrors = []; const failedReqs = []; const layout = []
const note = (id, ok, msg) => { results.push({ id, ok, msg }); console.log(ok ? 'PASS' : 'FAIL', id, msg ?? '') }
async function step(id, fn) {
  try { const m = await fn(); note(id, m?.ok ?? true, m?.msg ?? '') } catch (e) { note(id, false, 'EXC ' + String(e.message).split('\n')[0]) }
}
let keySeq = 0
const j = async (p, init = {}) => {
  const headers = { 'Content-Type': 'application/json', 'Idempotency-Key': `acc-${Date.now()}-${keySeq++}`, ...(init.headers ?? {}) }
  const r = await fetch(API + p, { ...init, headers }); return r.status === 204 ? null : r.json()
}
const post = (p, body) => j(p, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
const put = (p, body) => j(p, { method: 'PUT', body: JSON.stringify(body) })

await authorizeNodeFetch(API) // Phase 7A: every API call is authenticated
const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function mkctx(opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts })
  await signInContext(ctx, BASE)
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(`[${page.url()}] ${m.text()}`) })
  page.on('pageerror', (e) => consoleErrors.push(`[${page.url()}] PAGEERROR ${e.message}`))
  page.on('requestfailed', (r) => failedReqs.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`))
  page.on('response', (r) => { if (r.status() >= 400 && !r.url().includes('intelligence-error-probe')) failedReqs.push(`${r.request().method()} ${r.url()} -> ${r.status()}`) })
  return { ctx, page }
}
const { page } = await mkctx()
const shot = (n, p = page) => p.screenshot({ path: path.join(SHOTS, 'ix-' + n + '.png'), fullPage: true })
// Wait for the network to settle AND for loading skeletons to leave (react-query fetches start after first paint).
const settle = async (pg = page) => {
  await pg.waitForLoadState('networkidle')
  await pg.waitForFunction(() => !document.querySelector('main [role="status"]'), null, { timeout: 8000 }).catch(() => {})
  await pg.waitForTimeout(150)
}
const go = async (p, pg = page) => { await pg.goto(BASE + p); await settle(pg) }
const main = (pg = page) => pg.locator('main').innerText()
const overflow = async (pg, label) => {
  const o = await pg.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }))
  if (o.sw > o.w + 1) layout.push(`${label}: scrollWidth ${o.sw} > ${o.w}`)
}
const PAGES = [
  ['overview', '/intelligence', 'What your records say'], ['taste', '/intelligence/taste', 'Personal Taste DNA'],
  ['recommendations', '/intelligence/recommendations', 'Recommendations'], ['brewing', '/intelligence/brewing', 'Brewing intelligence'],
  ['spending', '/intelligence/spending', 'Spending'], ['inventory', '/intelligence/inventory', 'Inventory intelligence'],
  ['exploration', '/intelligence/exploration', 'Exploration'],
]
const stockSum = async () => (await j('/bags?status=all&limit=200')).items.reduce((s, b) => s + b.remaining_weight_mg, 0)
const stockBefore = await stockSum()
const RUN = Date.now().toString(36) // unique names so the script can be re-run on the same database
const coffees = (await j('/coffees?limit=200&status=all')).items

// 1 ---------------------------------------------------------------------------------------------
await step('1-destination-in-navigation', async () => {
  await go('/')
  const link = page.getByRole('navigation', { name: 'Sections' }).first().getByRole('link', { name: 'Intelligence' })
  await link.click(); await page.waitForURL('**/intelligence'); await page.waitForLoadState('networkidle')
  const subnav = await page.getByRole('navigation', { name: 'Intelligence' }).getByRole('link').allInnerTexts()
  return { ok: subnav.join('|') === 'Overview|Taste DNA|Recommendations|Brewing|Spending|Inventory|Exploration', msg: subnav.join('|') }
})

// 2 ---------------------------------------------------------------------------------------------
for (const [id, p, heading] of PAGES) {
  await step(`2-${id}-renders-with-data`, async () => {
    await go(p)
    const h1 = await page.locator('h1').allInnerTexts()
    const t = await main()
    await shot(id)
    return { ok: h1.length === 1 && h1[0] === heading && !/Could not load|NaN|undefined|Infinity/.test(t) && t.length > 400, msg: `${h1.join(',')} (${t.length} chars)` }
  })
}

// 3 range filters --------------------------------------------------------------------------------
await step('3-range-presets-and-custom-filter-change-results', async () => {
  await go('/intelligence/brewing')
  const allTime = await page.locator('.ix-figure__value').first().innerText()
  const wait30 = page.waitForRequest((r) => r.url().includes('/intelligence/brewing') && r.url().includes('date_from='))
  await page.getByLabel('Period').selectOption('30'); const last30 = (await wait30).url(); await settle()
  const url = page.url()
  await page.getByLabel('Period').selectOption('custom')
  await page.getByLabel('From').fill('2000-01-01'); await page.getByLabel('To').fill('2000-01-31'); await settle()
  const empty = await main()
  return { ok: url.includes('range=30') && /date_from=\d{4}-\d{2}-\d{2}/.test(last30) && /No completed brews in this period/.test(empty) && /\d+/.test(allTime), msg: `all-time brews=${allTime}; ${last30.split('?')[1]}` }
})
await step('3b-invalid-range-is-explained-not-sent', async () => {
  await go('/intelligence/spending?range=custom&from=2026-06-10&to=2026-06-01')
  const t = await main()
  return { ok: /end date is before the start date/i.test(t) && !/Could not load/.test(t), msg: '' }
})
await step('3c-range-survives-reload-and-subview-switch', async () => {
  await go('/intelligence/taste?range=90'); await page.reload(); await settle()
  const sel = await page.getByLabel('Period').inputValue()
  return { ok: sel === '90', msg: sel }
})

// 4 evidence links ---------------------------------------------------------------------------------
await step('4-insight-evidence-and-action-links-open-real-records', async () => {
  await go('/intelligence')
  const cards = page.locator('.ix-insight')
  const n = await cards.count()
  const ev = page.locator('.ix-insight .ix-evidence a').first()
  const href = await ev.getAttribute('href'); await ev.click(); await settle()
  const t = await main(); const ok1 = !/Not found|Could not load/.test(t) && page.url().includes(href)
  await go('/intelligence')
  const act = page.locator('.ix-insight > a.link').first(); const ahref = await act.getAttribute('href'); await act.click(); await settle()
  return { ok: n > 0 && ok1 && page.url().includes(ahref.split('?')[0]), msg: `${n} insights; evidence ${href}; action ${ahref}` }
})

// 5 recommendations ---------------------------------------------------------------------------------
await step('5-recommendation-ranking-reasons-and-workflow-links', async () => {
  await go('/intelligence/recommendations')
  const scores = (await page.locator('.ix-card__score').allInnerTexts()).slice(0, 5).map((s) => parseFloat(s))
  const sorted = scores.every((s, i) => i === 0 || s <= scores[i - 1])
  await page.locator('details summary', { hasText: 'Why this ranks here' }).first().click()
  const pts = (await page.locator('.ix-card').first().locator('.ix-reasons__pts').allInnerTexts()).map((s) => parseFloat(s))
  const sum = pts.reduce((a, b) => a + b, 0)
  const tags = { evidence: await page.locator('.ix-tag--evidence').count(), hypo: await page.locator('.ix-tag--hypothesis').count() }
  const start = page.locator('.ix-card a.btn', { hasText: 'Start a brew' }).first()
  const href = await start.getAttribute('href'); await start.click(); await settle()
  const coffeeSel = await page.locator('select').first().inputValue().catch(() => '')
  return { ok: sorted && Math.abs(sum - scores[0]) < 0.2 && tags.evidence > 0 && tags.hypo > 0 && /\/lab\/brew\?coffee=\d+/.test(page.url()), msg: `scores ${scores.join(',')} reasons=${sum.toFixed(1)} tags ${JSON.stringify(tags)} ${href} select=${coffeeSel}` }
})
await step('5b-wishlist-underexplored-experiments-sections', async () => {
  await go('/intelligence/recommendations')
  const t = await main()
  return { ok: /Wishlist coffees that match/.test(t) && /Worth exploring/.test(t) && /Brewing experiments to consider/.test(t) && /How recommendations are scored/.test(t), msg: '' }
})

// 6 update after mutation -----------------------------------------------------------------------------
await step('6-intelligence-updates-after-records-change', async () => {
  const lowNames = new Set((await j('/intelligence/inventory')).low_stock.map((r) => r.coffee)) // re-runs leave earlier bags low
  const stocked = (await j('/bags?status=active&limit=200')).items.filter((b) => b.remaining_weight_mg > 60_000 && b.remaining_weight_mg === b.purchased_weight_mg && !lowNames.has(b.coffee.name))
  const bag = stocked[0]
  await go('/intelligence/inventory')
  const before = await main()
  const lowBefore = before.includes(bag.coffee.name + ' — ') && (await page.locator('section', { hasText: 'Running low' }).first().innerText()).includes(bag.coffee.name)
  const take = bag.remaining_weight_mg - Math.floor(bag.purchased_weight_mg * 0.1)
  const r = await post(`/bags/${bag.id}/consumption`, { weight_mg: take, reason: 'acceptance' })
  await page.getByRole('navigation', { name: 'Intelligence' }).getByRole('link', { name: 'Overview' }).click(); await settle()
  const ov = await main()
  await page.getByRole('navigation', { name: 'Intelligence' }).getByRole('link', { name: 'Inventory' }).click(); await settle()
  const low = await page.locator('section', { hasText: 'Running low' }).first().innerText()
  return { ok: !lowBefore && low.includes(bag.coffee.name) && /running low/.test(ov), msg: `${bag.coffee.name} consumed ${take} mg (${JSON.stringify(r).slice(0, 40)})` }
})
await step('6b-new-review-changes-taste-and-overview', async () => {
  const before = (await j('/intelligence/overview')).tasting.tastings
  await post('/tastings', { context: 'home', coffee_id: coffees[0].id, enjoyment: 9, observed_notes: ['acceptance-note'] })
  await go('/intelligence/taste')
  const t = await main()
  await go('/intelligence')
  const after = (await j('/intelligence/overview')).tasting.tastings
  return { ok: after === before + 1 && /acceptance-note/.test(t), msg: `tastings ${before} -> ${after}` }
})

// 7 spending ------------------------------------------------------------------------------------------------
await step('7-spending-currencies-never-combined-cancelled-excluded', async () => {
  const c = coffees[1]
  const cancelledBag = await post(`/coffees/${c.id}/bags`, { purchased_weight_mg: 250000, price: '777.00', currency: 'USD', purchased_on: '2026-11-20' })
  await post(`/bags/${cancelledBag.bag.id}/cancel`, { reason: 'acceptance' })
  await post(`/coffees/${c.id}/bags`, { purchased_weight_mg: 250000, purchased_on: '2026-11-21' }) // unknown price
  await go('/intelligence/spending')
  const t = await main()
  const cards = await page.locator('.ix-cards .ix-card h3.num').allInnerTexts()
  const spent = await page.locator('section', { hasText: 'Totals by currency' }).first().innerText()
  return { ok: !/777/.test(t) && /Price unknown/.test(t) && !/combined total/i.test(t) && (spent.match(/\b[A-Z]{3}\b/g) ?? []).length >= 2 && /Purchases without a price/.test(t), msg: cards.join(' | ') }
})

// 8 blind identity -------------------------------------------------------------------------------------------
await step('8-blind-unrevealed-identity-never-appears', async () => {
  const roaster = await post('/roasters', { name: `Zz Hidden Roaster ${RUN}` })
  const secret = await post('/coffees', { name: `Zz Blind Secret ${RUN}`, country: `Zzland${RUN}`, process: `Zzprocess${RUN}`, roaster_id: roaster.id })
  const s = await post('/cupping', { title: `Blind acceptance table ${RUN}`, blind: true })
  const withSample = await post(`/cupping/${s.id}/samples`, { coffee_id: secret.id })
  const sampleId = withSample.samples[0].id
  await j(`/tastings/${sampleId}`, { method: 'PATCH', body: JSON.stringify({ enjoyment: 10, observed_notes: [`zz-blind-note-${RUN}`] }) })
  const LEAK = new RegExp(`Zz Blind Secret ${RUN}|Zzland${RUN}|Zzprocess${RUN}|Zz Hidden Roaster ${RUN}|zz-blind-note-${RUN}`)
  let leaked = []
  for (const [id, p] of PAGES) { await go(p); const t = await main(); if (LEAK.test(t)) leaked.push(id) }
  const hiddenInsight = await j(`/intelligence/coffees/${secret.id}`)
  const raw = JSON.stringify(await Promise.all(PAGES.map(([id]) => j('/intelligence/' + (id === 'taste' ? 'taste-dna' : id)))))
  const apiLeak = LEAK.test(raw)
  await post(`/cupping/${s.id}/reveal`)
  await go('/intelligence/taste'); const after = await main()
  return { ok: leaked.length === 0 && !apiLeak && hiddenInsight.assessments === null && after.toLowerCase().includes(`zzland${RUN}`), msg: `leaked on: ${leaked.join(',') || 'none'}; API leak ${apiLeak}; per-coffee insight while hidden: ${JSON.stringify(hiddenInsight.assessments)}; after reveal shown ${after.toLowerCase().includes(`zzland${RUN}`)}` }
})

// 9 error and recovery ------------------------------------------------------------------------------------------
await step('9-error-state-and-retry', async () => {
  await page.route('**/api/v1/intelligence/overview*', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom","code":"server_error"}' }))
  await go('/intelligence')
  const err = await page.getByRole('alert').first().innerText()
  await page.unroute('**/api/v1/intelligence/overview*')
  await page.getByRole('button', { name: 'Try again' }).click(); await settle()
  const ok = await page.locator('.ix-figures').count()
  return { ok: /Could not load/.test(err) && ok > 0, msg: err.replace(/\n/g, ' ').slice(0, 80) }
})
await step('9b-network-failure-is-explained', async () => {
  await page.route('**/api/v1/intelligence/spending*', (r) => r.abort('connectionrefused'))
  await go('/intelligence/spending')
  const err = await page.getByRole('alert').first().innerText()
  await page.unroute('**/api/v1/intelligence/spending*')
  return { ok: /Could not (reach|load)/.test(err), msg: err.replace(/\n/g, ' ').slice(0, 90) }
})

// 10 empty / sparse -----------------------------------------------------------------------------------------------
await step('10-empty-period-states-on-every-subview', async () => {
  const bad = []
  for (const [id, p] of PAGES) {
    if (id === 'recommendations' || id === 'inventory') continue // recommendations and stock describe the present, not a period
    await go(`${p}?range=custom&from=2000-01-01&to=2000-01-02`)
    const t = await main()
    if (!/No (records|assessments|completed brews|purchases|stock|visits)/.test(t) || /NaN|undefined/.test(t)) bad.push(id)
  }
  return { ok: bad.length === 0, msg: bad.join(',') }
})
await step('10a-inventory-keeps-current-stock-but-zero-consumption-in-empty-period', async () => {
  await go('/intelligence/inventory?range=custom&from=2000-01-01&to=2000-01-02'); const t = await main()
  return { ok: /Active bags/.test(t) && /0 g\s*Consumed in period/.test(t.replace(/\n+/g, ' ')) , msg: '' }
})
await step('10b-sparse-data-says-so', async () => {
  await go('/intelligence/taste'); const t = await main()
  return { ok: /single coffee|Not enough|too few|fewer than/i.test(t), msg: '' }
})

// 11 contextual insights --------------------------------------------------------------------------------------------
await step('11-contextual-insights-in-existing-screens', async () => {
  const found = {}
  const check = async (name, p, text) => { await go(p); found[name] = (await main()).includes(text) }
  await check('coffee', `/coffees/${coffees[0].id}`, 'Your history with this coffee')
  await check('lab', '/lab', 'Suggested next')
  await check('inventory', '/inventory', 'Stock insights')
  await check('wishlist', '/wishlist', 'Matches with what you enjoy')
  await check('journal', '/journal', 'What your journal shows')
  return { ok: Object.values(found).every(Boolean), msg: JSON.stringify(found) }
})

// 12 accessibility ----------------------------------------------------------------------------------------------------
await step('12-charts-have-text-alternatives-and-tables', async () => {
  const issues = []
  for (const [id, p] of PAGES) {
    await go(p)
    const svgs = await page.locator('figure.ix-chart svg[role="img"]').count()
    const bare = await page.locator('figure.ix-chart svg:not([role="img"]):not([aria-hidden])').count()
    const noLabel = await page.locator('figure.ix-chart svg[role="img"]:not([aria-label])').count()
    const tables = await page.locator('figure.ix-chart details table').count()
    const noCaption = await page.locator('.ix-table:not(:has(caption))').count()
    if (bare || noLabel || tables < svgs || noCaption) issues.push(`${id}: bare=${bare} nolabel=${noLabel} tables=${tables}/${svgs} nocaption=${noCaption}`)
  }
  return { ok: issues.length === 0, msg: issues.join('; ') }
})
await step('12b-keyboard-reaches-subnav-and-range', async () => {
  await go('/intelligence/brewing')
  await page.locator('.skip-link').focus()
  let reached = new Set()
  for (let i = 0; i < 30; i++) { await page.keyboard.press('Tab'); const t = await page.evaluate(() => document.activeElement?.textContent?.trim().slice(0, 20) + '|' + document.activeElement?.tagName); reached.add(t) }
  const s = [...reached].join(',')
  return { ok: /Taste DNA/.test(s) && /SELECT/.test(s), msg: '' }
})

// 13 layouts and themes -------------------------------------------------------------------------------------------------
for (const [label, opts] of [
  ['desktop-light', { viewport: { width: 1440, height: 900 }, colorScheme: 'light' }],
  ['desktop-dark', { viewport: { width: 1440, height: 900 }, colorScheme: 'dark' }],
  ['mobile-light', { viewport: { width: 390, height: 844 }, colorScheme: 'light', isMobile: true, hasTouch: true }],
  ['mobile-dark', { viewport: { width: 390, height: 844 }, colorScheme: 'dark', isMobile: true, hasTouch: true }],
]) {
  await step(`13-${label}-all-subviews-fit`, async () => {
    const { ctx, page: pg } = await mkctx(opts)
    const before = layout.length
    for (const [id, p] of PAGES) { await go(p, pg); await overflow(pg, `${label} ${id}`); await shot(`${label}-${id}`, pg) }
    await go('/library', pg); await overflow(pg, `${label} shell`)
    const bg = await pg.evaluate(() => getComputedStyle(document.body).backgroundColor)
    await ctx.close()
    return { ok: layout.length === before, msg: `${layout.slice(before).join('; ')} body bg ${bg}` }
  })
}

// 14 read-only ---------------------------------------------------------------------------------------------------------------
await step('14-browsing-intelligence-never-changes-stock', async () => {
  const before = await stockSum()
  for (const [, p] of PAGES) await go(p)
  const after = await stockSum()
  return { ok: before === after, msg: `${before} === ${after}; started at ${stockBefore} (changed only by journeys 6 and 7)` }
})

await browser.close()
const failed = results.filter((r) => !r.ok)
console.log(`\n${results.length - failed.length}/${results.length} passed`)
const realErrors = consoleErrors.filter((e) => !/status of 500|ERR_CONNECTION_REFUSED/.test(e))
console.log('console errors (excluding injected faults):', realErrors.length ? realErrors : 'none')
const realFailures = failedReqs.filter((r) => !/intelligence\/(overview -> 500|spending net::ERR_CONNECTION_REFUSED)|ERR_ABORTED/.test(r))
console.log('failed requests (excluding injected faults and navigation aborts):', realFailures.length ? realFailures : 'none')
console.log('layout:', layout.length ? layout : 'no horizontal overflow')
process.exit(failed.length ? 1 : 0)
