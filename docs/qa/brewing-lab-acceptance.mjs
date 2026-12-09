// Brewing Lab browser acceptance (Phase 4, brief §24): 20 journeys + console/network/error-state checks.
// Not part of CI. Requires playwright-core and a system Chrome outside this repository (no package.json change),
// an isolated backend and frontend (BASE / API env vars), and a preview-seeded database (sign-in: ACCEPT_CREDENTIALS=<data dir>/preview-account.txt). Never point it at personal data.
import { chromium } from 'playwright-core'
import { authorizeNodeFetch, signInContext } from './auth.mjs'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOTS = process.env.SHOTS ?? path.join(HERE, '..', 'shots')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5186'
const API = process.env.API ?? 'http://127.0.0.1:8013/api/v1'
fs.mkdirSync(SHOTS, { recursive: true })

const writes = []; const results = []; const consoleErrors = []; const failedReqs = []; const layout = []
const note = (id, ok, msg) => { results.push({ id, ok, msg }); console.log(ok ? 'PASS' : 'FAIL', id, msg ?? '') }
let stop = false
async function step(id, fn, critical = true) {
  if (stop) return note(id, false, 'skipped: earlier critical step failed')
  try { const m = await fn(); note(id, m?.ok ?? true, m?.msg ?? ''); if (m?.ok === false && critical) stop = true }
  catch (e) { note(id, false, 'EXC ' + String(e.message).split('\n')[0]); if (critical) stop = true }
}
const j = async (p, init) => { const r = await fetch(API + p, init); return r.status === 204 ? null : r.json() }
const EXPECTED = [/\/complete -> net::ERR_FAILED|ERR_FAILED/]

await authorizeNodeFetch(API) // Phase 7A: every API call is authenticated
const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function mkctx(opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts })
  await signInContext(ctx, BASE)
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(`[${page.url()}] ${m.text()}`) })
  page.on('pageerror', (e) => consoleErrors.push(`[${page.url()}] PAGEERROR ${e.message}`))
  page.on('requestfailed', (r) => failedReqs.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`))
  page.on('request', (r) => { if (r.method() !== 'GET') writes.push(`${Date.now()} ${r.method()} ${r.url().replace(/.*api.v1/, '')}`) })
  page.on('response', (r) => { if (r.status() >= 400) failedReqs.push(`${r.request().method()} ${r.url()} -> ${r.status()}`) })
  return { ctx, page }
}
let { ctx, page } = await mkctx()
const shot = (n, p = page) => p.screenshot({ path: path.join(SHOTS, n + '.png'), fullPage: true })
const go = async (p, pg = page) => { await pg.goto(BASE + p); await pg.waitForLoadState('networkidle') }
const dlg = () => page.locator('dialog[open]')
const settle = () => page.waitForLoadState('networkidle')
const overflow = async (pg, label) => {
  const o = await pg.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }))
  if (o.sw > o.w + 1) layout.push(`${label}: scrollWidth ${o.sw} > ${o.w}`)
  return o
}

const coffees = (await j('/coffees?limit=200&status=all')).items
const kayanza = coffees.find((c) => c.name === 'Kayanza Natural')
const bagOf = async () => (await j(`/bags?coffee_id=${kayanza.id}&status=active`)).items[0]
const startBag = await bagOf()
let recipeId, v1Id, v2Id, brew1, brew2, expId, variantVersion

await step('0-lab-overview', async () => {
  await go('/lab'); await shot('lab_overview')
  const t = await page.locator('main').innerText()
  return { ok: /Recent brews/.test(t) && /Sweeter Guji/.test(t) && /Daily V60/.test(t), msg: 'seeded demo visible' }
})

await step('1-register-equipment', async () => {
  await go('/lab/equipment')
  await page.getByRole('button', { name: 'Register equipment' }).click()
  await dlg().getByRole('button', { name: 'Register' }).click()
  const empty = await dlg().locator('.field__error').allInnerTexts()
  await dlg().getByLabel(/^Category/).selectOption('grinder')
  await dlg().getByLabel(/^Name/).fill('Acceptance grinder')
  await dlg().getByLabel(/^Brand/).fill('1Zpresso'); await dlg().getByLabel(/^Model/).fill('K-Ultra')
  await dlg().getByLabel(/^Setting convention/).fill('Numbers on the dial')
  await shot('equipment_dialog')
  await dlg().getByRole('button', { name: 'Register' }).click(); await settle()
  await shot('equipment_list')
  const eq = await j('/equipment?category=grinder')
  return { ok: empty.length > 0 && eq.some((e) => e.name === 'Acceptance grinder' && e.setting_convention === 'Numbers on the dial'), msg: `validation="${empty.join('|')}"` }
})

await step('2-select-coffee-with-inventory', async () => {
  await go(`/coffees/${kayanza.id}`); await shot('coffee_detail_brewing')
  const t = await page.locator('main').innerText()
  return { ok: /Brewing/.test(t) && (await page.getByRole('link', { name: 'Brew this coffee' }).count()) === 1, msg: `bag #${startBag.id} ${startBag.remaining_weight_mg} mg` }
})

await step('3-create-recipe', async () => {
  await go('/lab/recipes/new')
  await page.getByRole('button', { name: 'Save recipe' }).click()
  const errs = await page.locator('.field__error').allInnerTexts()
  await page.getByLabel(/^Name/).fill('Kayanza bright')
  await page.getByLabel(/^Coffee(?! dose)/).selectOption({ label: 'Kayanza Natural' })
  await page.getByLabel(/^Coffee dose/).fill('16')
  await page.getByLabel(/^Water(?! notes| temp)/).fill('256')
  await page.getByLabel(/^(Water temperature|Temperature)/).fill('92')
  await page.getByLabel(/^Grind setting/).fill('22')
  await page.getByLabel(/^Target time/).fill('3:10')
  await page.getByLabel(/^Grinder/).selectOption({ label: 'Acceptance grinder' }).catch(() => {})
  await shot('recipe_form')
  await page.getByRole('button', { name: 'Save recipe' }).click()
  await page.waitForURL(/\/lab\/recipes\/\d+$/); await settle()
  recipeId = +page.url().match(/recipes\/(\d+)/)[1]
  const r = await j(`/recipes/${recipeId}`); v1Id = r.current_version.id
  await shot('recipe_detail_v1')
  return { ok: r.current_version.dose_mg === 16000 && r.current_version.water_mg === 256000 && /^1:16(\.0)?$/.test(r.current_version.ratio) && r.coffee_id === kayanza.id, msg: `errors="${errs.join('|')}" ratio=${r.current_version.ratio}` }
})

await step('4-edit-into-new-version', async () => {
  await page.getByRole('link', { name: 'Edit as new version' }).click(); await settle()
  await page.getByLabel(/^What changed/).fill('Hotter by two degrees')
  await page.getByLabel(/^(Water temperature|Temperature)/).fill('94')
  await page.getByRole('button', { name: 'Save new version' }).click()
  await page.waitForURL(/\/lab\/recipes\/\d+$/); await settle(); await shot('recipe_detail_v2')
  const vs = await j(`/recipes/${recipeId}/versions`); const r = await j(`/recipes/${recipeId}`); v2Id = r.current_version.id
  return { ok: vs.length === 2 && r.current_version.version_number === 2 && r.current_version.water_temp_c === 94, msg: `versions=${vs.length}` }
})

await step('19-history-unchanged-after-edit', async () => {
  const v1 = await j(`/recipe-versions/${v1Id}`)
  const t = await page.locator('main').innerText()
  return { ok: v1.water_temp_c === 92 && v1.version_number === 1 && /Hotter by two degrees/.test(t), msg: `v1 temp=${v1.water_temp_c}` }
})

await step('5-start-brew-with-bag', async () => {
  await page.getByRole('link', { name: 'Brew this' }).first().click(); await settle()
  await page.waitForSelector('.planned-preview'); await shot('start_brew')
  const checked = await page.locator('.bag-pick input:checked').count()
  await page.getByRole('button', { name: /Prepare brew/ }).click()
  await page.waitForURL(/\/lab\/brews\/\d+$/); await settle()
  brew1 = +page.url().match(/brews\/(\d+)/)[1]
  const s = await j(`/brews/${brew1}`); const b = await j(`/bags/${startBag.id}`)
  return { ok: s.status === 'draft' && s.bag.id === startBag.id && s.recipe_version_id === v2Id && b.remaining_weight_mg === startBag.remaining_weight_mg && checked === 1, msg: 'draft created, nothing deducted' }
})

await step('6-record-actual-and-timer', async () => {
  await page.getByRole('button', { name: 'Start' }).click(); await page.waitForTimeout(2300)
  await page.getByRole('button', { name: 'Pause' }).click()
  const clock = await page.locator('.timer__clock').innerText()
  await page.getByRole('button', { name: 'Use as brew time' }).click()
  await page.getByLabel(/^Coffee used/).fill('16.4')
  await page.getByLabel(/^Grind setting/).fill('21')
  await page.getByLabel(/^Brew time/).fill('3:05')
  await page.getByLabel(/^Observations/).fill('Fast drawdown')
  await shot('session_draft')
  return { ok: /0:0[2-3]/.test(clock), msg: `timer=${clock}` }
})

await step('7-8-9-complete-lost-response-retry-exact-deduction', async () => {
  let n = 0
  await page.route('**/api/v1/brews/*/complete', async (route) => { n++; await route.fetch(); await route.abort('failed') })
  await page.getByRole('button', { name: /Complete brew/ }).click()
  await page.waitForSelector('.form-banner--warn'); const banner = await page.locator('.form-banner--warn').first().innerText()
  await shot('complete_lost_response')
  await page.unroute('**/api/v1/brews/*/complete')
  const mid = await j(`/brews/${brew1}`)
  await page.getByRole('button', { name: /Retry: complete brew/ }).click()
  await page.waitForSelector('.confirmation'); await settle()
  const conf = await page.locator('.confirmation').innerText(); await shot('complete_confirmed')
  const b = await j(`/bags/${startBag.id}`); const ev = (await j(`/bags/${startBag.id}/events?limit=200`)).items.filter((e) => e.brew_session_id === brew1)
  const s = await j(`/brews/${brew1}`)
  // a fresh client attempt (new key) must be refused, not deducted again
  const again = await fetch(`${API}/brews/${brew1}/complete`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': 'acceptance-second-key' }, body: JSON.stringify({ dose_mg: 16400 }) })
  const b2 = await j(`/bags/${startBag.id}`)
  const ok = n === 1 && mid.status === 'completed' && s.status === 'completed' && b.remaining_weight_mg === startBag.remaining_weight_mg - 16400 &&
    ev.length === 1 && ev[0].delta_mg === -16400 && again.status === 409 && b2.remaining_weight_mg === b.remaining_weight_mg && /16\.4/.test(conf)
  return { ok, msg: `banner="${banner.slice(0, 70)}" remaining ${startBag.remaining_weight_mg}->${b.remaining_weight_mg}; events=${ev.length}; second key=${again.status}; brew_time=${s.brew_time_s}` }
})

await step('10-review', async () => {
  const row = (name) => page.locator('fieldset.sensory__row', { has: page.locator('legend', { hasText: new RegExp(`^${name}$`) }) })
  await row('Sweetness').locator('.scale__opt').nth(3).click()
  await row('Acidity').locator('.scale__opt').nth(4).click()
  await row('Bitterness').locator('.scale__opt').nth(1).click()
  await page.getByLabel(/^Enjoyment/).selectOption('7')
  await page.getByLabel(/^Tasted notes/).fill('raspberry, cola')
  await page.getByLabel(/^Brew it again/).selectOption('yes')
  await Promise.all([page.waitForResponse((r) => r.url().endsWith('/review') && r.request().method() === 'PUT'), page.getByRole('button', { name: 'Save review' }).click()]); await settle(); await shot('session_reviewed')
  const s = await j(`/brews/${brew1}`)
  return { ok: s.review?.enjoyment === 7 && s.review.sweetness === 3 && s.review.acidity === 4 && s.review.observed_notes.join() === 'raspberry,cola', msg: JSON.stringify(s.review && { e: s.review.enjoyment, sw: s.review.sweetness }) }
})

await step('11-create-experiment', async () => {
  await go(`/lab/recipes/${recipeId}`)
  await page.getByRole('link', { name: 'Start an experiment' }).click(); await settle()
  await page.getByLabel(/^Title/).fill('Rounder Kayanza')
  await page.getByLabel(/^Flavour objective/).selectOption('body')
  await page.getByLabel(/^Hypothesis/).fill('A slightly higher dose adds body')
  await shot('experiment_new')
  await page.getByRole('button', { name: 'Create experiment' }).click()
  await page.waitForURL(/\/lab\/experiments\/\d+$/); await settle()
  expId = +page.url().match(/experiments\/(\d+)/)[1]
  const e = await j(`/experiments/${expId}`)
  return { ok: e.baseline_version_id === v2Id && e.objective === 'body' && e.arms.length === 1, msg: `exp=${expId}` }
})

await step('12-suggest-and-save-variation', async () => {
  await page.getByRole('button', { name: 'Suggest changes' }).click(); await settle()
  await page.locator('section', { has: page.locator('#ideas-h') }).locator('.reasons, p.muted').first().waitFor()
  const ideas = await page.locator('section', { has: page.locator('#ideas-h') }).innerText()
  await page.getByRole('button', { name: 'Add a variation' }).click()
  await dlg().getByLabel(/^Label/).fill('Dose 17')
  await dlg().getByLabel(/^Coffee dose/).fill('17')
  await dlg().getByLabel(/^Water(?! notes| temp)/).fill('256')
  const live = await dlg().locator('[aria-live=polite]').innerText()
  await shot('variation_dialog')
  await dlg().getByRole('button', { name: 'Add variation' }).click(); await settle(); await shot('experiment_two_arms')
  const e = await j(`/experiments/${expId}`); variantVersion = e.arms[1]?.version.id
  return { ok: e.arms.length === 2 && e.arms[1].changed_variables.join() === 'dose' && /hypothes/i.test(ideas), msg: `live="${live}" ideas="${ideas.replace(/\s+/g, ' ').slice(0, 80)}"` }
})

await step('13-brew-variation-double-click-guard', async () => {
  await page.locator('.arm').nth(1).getByRole('link', { name: 'Brew this arm' }).click(); await settle()
  await page.waitForSelector('.planned-preview')
  const linked = await page.locator('.form-banner--info').innerText().catch(() => '')
  await page.getByRole('button', { name: /Prepare brew/ }).click()
  await page.waitForURL(/\/lab\/brews\/\d+$/); await settle()
  brew2 = +page.url().match(/brews\/(\d+)/)[1]
  const before = (await bagOf()).remaining_weight_mg
  await page.getByLabel(/^Coffee used/).fill('17')
  await page.getByRole('button', { name: /Complete brew/ }).dblclick()
  await page.waitForSelector('.confirmation'); await settle(); await shot('variation_completed')
  const s = await j(`/brews/${brew2}`); const after = (await bagOf()).remaining_weight_mg
  const ev = (await j(`/bags/${startBag.id}/events?limit=200`)).items.filter((e) => e.brew_session_id === brew2)
  return { ok: s.experiment_id === expId && s.status === 'completed' && before - after === 17000 && ev.length === 1, msg: `linked="${linked.slice(0, 50)}" deducted=${before - after}` }
})

await step('14-review-variation', async () => {
  await page.getByLabel(/^Enjoyment/).selectOption('8')
  await page.getByLabel(/^Objective:/).selectOption('yes')
  await page.locator('fieldset.sensory__row', { has: page.locator('legend', { hasText: /^Body$/ }) }).locator('.scale__opt').nth(4).click()
  await page.getByLabel(/^Compared with/).selectOption(String(brew1))
  await Promise.all([page.waitForResponse((r) => r.url().endsWith('/review') && r.request().method() === 'PUT'), page.getByRole('button', { name: 'Save review' }).click()]); await settle()
  const s = await j(`/brews/${brew2}`)
  return { ok: s.review?.objective_met === 'yes' && s.review.compared_to_session_id === brew1 && s.review.body === 4, msg: 'objective met: yes' }
})

await step('15-compare-baseline-and-variation', async () => {
  await go(`/lab/brews?coffee=${kayanza.id}`)
  const boxes = page.locator('.brew-list input[type=checkbox]')
  const count = await boxes.count()
  await boxes.nth(0).check(); await boxes.nth(1).check()
  await page.getByRole('link', { name: 'Compare' }).click(); await page.waitForSelector('.compare-table'); await settle(); await shot('compare_brews')
  const diffRows = await page.locator('tr.is-different').count()
  const t = await page.locator('main').innerText()
  return { ok: diffRows >= 1 && /Dose|Coffee/.test(t) && /caus|attribut|one variable|says nothing/i.test(t), msg: `checkboxes=${count} differing rows=${diffRows} url=${page.url().replace(BASE, '')}` }
})

await step('16-select-preferred-recipe', async () => {
  await go(`/lab/experiments/${expId}`)
  await page.getByRole('button', { name: 'Conclude…' }).click()
  await dlg().getByLabel(/^Conclusion/).fill('17 g gave noticeably more body; keeping it.')
  await dlg().getByLabel(/^Preferred arm/).selectOption({ label: 'Dose 17' })
  await dlg().getByRole('button', { name: 'Conclude' }).click(); await settle(); await shot('experiment_concluded')
  const cb = await j(`/coffees/${kayanza.id}/brewing`)
  return { ok: cb.preferred?.version.id === variantVersion || cb.preferred?.version.dose_mg === 17000, msg: `preferred=${cb.preferred?.recipe_name} v${cb.preferred?.version.version_number}` }
})

await step('17-refresh-persistence', async () => {
  await go(`/coffees/${kayanza.id}`); await page.reload(); await settle(); await shot('coffee_detail_after_reload')
  const t = await page.locator('main').innerText()
  await go(`/lab/brews/${brew1}`); await page.reload(); await settle()
  const t2 = await page.locator('main').innerText()
  return { ok: /Preferred recipe/i.test(t) && /Rounder Kayanza/.test(t) && /deducted/i.test(t2) && /Update review/.test(t2), msg: 'coffee page + brew page persisted' }
})

await step('18-correct-dose-and-void', async () => {
  const before = (await bagOf()).remaining_weight_mg
  await page.getByRole('button', { name: 'Correct dose…' }).click()
  await dlg().getByLabel(/^Actual dose/).fill('16')
  await dlg().getByLabel(/^Reason/).fill('Scale was not tared')
  await dlg().getByRole('button', { name: 'Correct dose' }).click(); await settle(); await shot('dose_corrected')
  const mid = (await bagOf()).remaining_weight_mg
  const s1 = await j(`/brews/${brew1}`)
  await go(`/lab/brews/${brew2}`)
  await page.getByRole('button', { name: 'Void brew…' }).click()
  await dlg().getByLabel(/^Reason/).fill('Recorded on the wrong day')
  await dlg().getByRole('button', { name: 'Void brew' }).click(); await settle(); await shot('brew_voided')
  const after = (await bagOf()).remaining_weight_mg
  const s2 = await j(`/brews/${brew2}`)
  const evs = (await j(`/bags/${startBag.id}/events?limit=200`)).items
  const sum = evs.reduce((a, e) => a + e.delta_mg, 0)
  const bag = await bagOf()
  return { ok: mid - before === 400 && s1.dose_mg === 16000 && s1.deducted_mg === 16000 && after - mid === 17000 && s2.status === 'voided' && s2.deducted_mg === 0 && sum === bag.remaining_weight_mg,
    msg: `correction +${mid - before} mg; void +${after - mid} mg; ledger sum=${sum} remaining=${bag.remaining_weight_mg}` }
})

await step('20-desktop-and-mobile', async () => {
  for (const p of ['/lab', '/lab/brews', '/lab/recipes', `/lab/recipes/${recipeId}`, `/lab/brews/${brew1}`, `/lab/experiments/${expId}`, '/lab/recommend', '/lab/equipment', `/lab/compare?brews=${brew1},${brew2}`])
    { await go(p); await overflow(page, 'desktop ' + p) }
  const m = await mkctx({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  const pages = ['/lab', `/lab/brews/${brew1}`, `/lab/recipes/${recipeId}`, `/lab/experiments/${expId}`, '/lab/brew', `/coffees/${kayanza.id}`, '/lab/brews', '/lab/recommend']
  for (const p of pages) { await go(p, m.page); await overflow(m.page, 'mobile ' + p); await shot('mobile' + p.replace(/\W+/g, '_'), m.page) }
  const tab = await m.page.locator('.tabbar').innerText().catch(() => '')
  await m.ctx.close()
  return { ok: layout.length === 0, msg: `tabbar="${tab.replace(/\s+/g, ' ')}" overflow=${layout.join('; ') || 'none'}` }
}, false)

await step('extra-recommend-save-as-recipe', async () => {
  await go(`/lab/recommend?coffee=${kayanza.id}`)
  await page.getByLabel(/^Flavour objective/).selectOption('clarity')
  await page.getByRole('button', { name: 'Suggest a starting recipe' }).click(); await page.waitForSelector('.recommendation'); await shot('recommendation')
  const t = await page.locator('.recommendation').innerText()
  await page.getByRole('button', { name: 'Save as a recipe…' }).click(); await settle()
  const name = await page.getByLabel(/^Name/).inputValue()
  await page.getByRole('button', { name: 'Save recipe' }).click(); await page.waitForURL(/\/lab\/recipes\/\d+$/); await settle()
  const r = await j(`/recipes/${+page.url().match(/recipes\/(\d+)/)[1]}`)
  return { ok: r.origin === 'recommendation' && /Why these values/i.test(t) && !/guarantee(d)? to/i.test(t), msg: `name="${name}" basis tags=${(t.match(/General guidance|Coffee information|Your preference|Personal history|Hypothesis/gi) ?? []).length}` }
}, false)

await step('extra-empty-and-error-states', async () => {
  await go('/lab/brews/999999'); const a = await page.locator('main').innerText(); await shot('brew_not_found')
  await go('/lab/compare'); const b = await page.locator('main').innerText()
  await go('/lab/brews?q=zzzz-nothing'); const c = await page.locator('main').innerText()
  return { ok: /not found|not exist/i.test(a) && /Nothing to compare/.test(b) && /No brews match/.test(c), msg: a.replace(/\s+/g, ' ').slice(0, 60) }
}, false)

// GET ... ERR_ABORTED = a read cancelled because the script navigated on; not an application failure.
const unexpected = failedReqs.filter((r) => !/\/complete .*failed|net::ERR_FAILED/.test(r) && !/-> 4(04|09|22)$/.test(r) && !/^GET .*net::ERR_ABORTED$/.test(r))
note('console-errors', consoleErrors.filter((e) => !/Failed to load resource/.test(e)).length === 0, consoleErrors.slice(0, 6).join(' || '))
note('network-unexpected', unexpected.length === 0, `${failedReqs.length} non-2xx total; unexpected: ${unexpected.slice(0, 6).join(' || ')}; expected: ${failedReqs.filter((r) => !unexpected.includes(r)).slice(0, 8).join(' || ')}`)
fs.writeFileSync(path.join(HERE, 'lab-results.json'), JSON.stringify({ results, consoleErrors, failedReqs, layout, writes }, null, 2))
console.log(`\n${results.filter((r) => r.ok).length}/${results.length} passed`)
await browser.close()
