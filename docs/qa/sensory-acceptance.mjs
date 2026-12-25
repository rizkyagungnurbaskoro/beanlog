// Sensory Journal, cupping and exploration browser acceptance (Phase 5, brief §32): 27 journeys
// plus console/network/layout checks. Not part of CI. Requires playwright-core and a system Chrome
// outside this repository (no package.json change), an isolated backend and frontend (BASE / API env
// vars) and a preview-seeded database (sign-in: ACCEPT_CREDENTIALS=<data dir>/preview-account.txt). Never point it at personal data.
import { chromium } from 'playwright-core'
import { authorizeNodeFetch, signInContext } from './auth.mjs'
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { fileURLToPath } from 'node:url'
const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOTS = process.env.SHOTS ?? path.join(HERE, '..', 'shots')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5186'
const API = process.env.API ?? 'http://127.0.0.1:8013/api/v1'
fs.mkdirSync(SHOTS, { recursive: true })

const results = []; const consoleErrors = []; const failedReqs = []; const layout = []
const note = (id, ok, msg) => { results.push({ id, ok, msg }); console.log(ok ? 'PASS' : 'FAIL', id, msg ?? '') }
let stop = false
async function step(id, fn, critical = true) {
  if (stop) return note(id, false, 'skipped: earlier critical step failed')
  try { const m = await fn(); note(id, m?.ok ?? true, m?.msg ?? ''); if (m?.ok === false && critical) stop = true }
  catch (e) { note(id, false, 'EXC ' + String(e.message).split('\n')[0]); if (critical) stop = true }
}
const j = async (p, init) => { const r = await fetch(API + p, init); return r.status === 204 ? null : r.json() }

/** A tiny valid PNG (synthetic, solid colour) for the photo upload journey. */
function png(w, h, rgb) {
  const crcTable = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0 })
  const crc = (buf) => { let c = 0xffffffff; for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0 }
  const chunk = (tag, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const td = Buffer.concat([Buffer.from(tag), data]); const c = Buffer.alloc(4); c.writeUInt32BE(crc(td)); return Buffer.concat([len, td, c]) }
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2
  const row = Buffer.concat([Buffer.from([0]), Buffer.from(Array(w).fill(rgb).flat())])
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(Buffer.concat(Array(h).fill(row)))), chunk('IEND', Buffer.alloc(0))])
}

await authorizeNodeFetch(API) // Phase 7A: every API call is authenticated
const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function mkctx(opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts })
  await signInContext(ctx, BASE)
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(`[${page.url()}] ${m.text()}`) })
  page.on('pageerror', (e) => consoleErrors.push(`[${page.url()}] PAGEERROR ${e.message}`))
  page.on('requestfailed', (r) => failedReqs.push(`${r.method()} ${r.url()} ${r.failure()?.errorText}`))
  page.on('response', (r) => { if (r.status() >= 400) failedReqs.push(`${r.request().method()} ${r.url()} -> ${r.status()}`) })
  return { ctx, page }
}
const { page } = await mkctx()
const shot = (n, p = page) => p.screenshot({ path: path.join(SHOTS, n + '.png'), fullPage: true })
const go = async (p, pg = page) => { await pg.goto(BASE + p); await pg.waitForLoadState('networkidle') }
const dlg = () => page.locator('dialog[open]')
const settle = () => page.waitForLoadState('networkidle')
const main = () => page.locator('main').innerText()
// The journal's result summary, "N entries" above the cups.
const summaryLine = (total) => page.getByText(new RegExp(`^${total} entr(y|ies)$`)).waitFor()
const overflow = async (pg, label) => {
  const o = await pg.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }))
  if (o.sw > o.w + 1) layout.push(`${label}: scrollWidth ${o.sw} > ${o.w}`)
}
const scale = (scope, label, value, min = 0) => scope.getByRole('radiogroup', { name: label, exact: true }).getByRole('radio').nth(value - min).check({ force: true })
const addNote = async (scope, text) => { const i = scope.getByPlaceholder('Type a note, press Enter').first(); await i.fill(text); await i.press('Enter') }
const idFrom = (re) => +page.url().match(re)[1]

const coffees = (await j('/coffees?limit=200&status=all')).items
const byName = (n) => coffees.find((c) => c.name === n)
const sumStock = async () => (await j('/bags?status=all&limit=200')).items.reduce((s, b) => s + b.remaining_weight_mg, 0)
const stockBefore = await sumStock()
const bagCountBefore = (await j('/bags?status=all&limit=200')).total
let tastingId, incompleteId, sessionId, visitId, visitTastingId

await step('1-journal-shows-brew-review', async () => {
  await go('/journal'); await shot('journal')
  const brews = await j('/journal?origin=brew&limit=100')
  await go('/journal?origin=brew'); await summaryLine(brews.total)
  const t = await main()
  return { ok: brews.total >= 1 && /At home/.test(t), msg: `${brews.total} brew reviews in the journal` }
})

await step('2-brew-review-not-duplicated', async () => {
  const completed = (await j('/brews?status=completed&limit=100')).items.filter((b) => b.review)
  const brews = (await j('/journal?origin=brew&limit=100')).items
  const ids = brews.map((e) => e.id)
  const summary = await j('/journal/summary')
  return { ok: ids.length === new Set(ids).size && ids.length === completed.length && summary.brew_reviews === completed.length, msg: `reviewed brews=${completed.length} journal=${ids.length}` }
})

const sidama = byName('Sidama Bensa Anaerobic') // wishlisted, no bag in the demo
await step('3-7-independent-tasting-without-bag', async () => {
  const bags = (await j(`/bags?coffee_id=${sidama.id}&status=all`)).total
  await go('/journal/new')
  await page.getByLabel(/^Context/).selectOption('cafe')
  await page.getByLabel(/^Coffee from your catalogue/).selectOption(String(sidama.id))
  await page.getByLabel(/^How it was prepared/).fill('Kalita at a café')
  await addNote(page, 'candied   ginger'); await addNote(page, 'Candied ginger'); await addNote(page, 'hibiscus')
  await scale(page, 'Acidity', 4); await scale(page, 'Sweetness', 3); await scale(page, 'Astringency', 0)
  await scale(page, 'Balance', 4, 1); await scale(page, 'Enjoyment', 8, 1)
  await shot('tasting_form')
  await page.getByRole('button', { name: 'Add to journal' }).click(); await page.waitForURL(/\/journal\/tastings\/\d+$/); await settle()
  tastingId = idFrom(/tastings\/(\d+)/)
  const t = await j(`/tastings/${tastingId}`)
  await shot('tasting_detail')
  return {
    ok: bags === 0 && t.coffee?.id === sidama.id && t.acidity === 4 && t.astringency === 0 && t.aroma === null && t.enjoyment === 8 && t.balance === 4
      && JSON.stringify(t.observed_notes) === JSON.stringify(['candied ginger', 'hibiscus']),
    msg: `bags=${bags} notes=${t.observed_notes} aroma=${t.aroma} astringency=${t.astringency}`,
  }
})

await step('6-edit-tasting', async () => {
  await page.getByRole('link', { name: 'Edit', exact: true }).click(); await page.waitForURL(/edit$/); await settle()
  await scale(page, 'Enjoyment', 9, 1)
  await page.getByLabel(/^Notes$|^Notes Optional/).last().fill('Better on the second cup.')
  await page.getByRole('button', { name: 'Save changes' }).click(); await page.waitForURL(/tastings\/\d+$/); await settle()
  const t = await j(`/tastings/${tastingId}`)
  return { ok: t.enjoyment === 9 && t.notes === 'Better on the second cup.' && t.acidity === 4, msg: `enjoyment=${t.enjoyment}` }
})

await step('7-incomplete-tasting', async () => {
  await go('/journal/new')
  await page.getByLabel(/^Name as you know it/).fill('Airport espresso')
  await page.getByRole('button', { name: 'Add to journal' }).click(); await page.waitForURL(/\/journal\/tastings\/\d+$/); await settle()
  incompleteId = idFrom(/tastings\/(\d+)/)
  const t = await j(`/tastings/${incompleteId}`)
  return { ok: t.coffee === null && t.coffee_label === 'Airport espresso' && t.enjoyment === null && t.observed_notes.length === 0, msg: 'label only' }
})

await step('21-missing-values-not-zero', async () => {
  await go(`/journal/tastings/${incompleteId}`); const a = await main(); await shot('tasting_incomplete')
  await go(`/journal/tastings/${tastingId}`); const b = await main()
  const aromaRow = await page.locator('.sx-profile__row', { hasText: 'Aroma' }).innerText()
  const astrRow = await page.locator('.sx-profile__row', { hasText: 'Astringency' }).innerText()
  return { ok: /No intensities recorded/.test(a) && /not rated/.test(a) && /not assessed/.test(aromaRow) && /0\s*\/ 5/.test(astrRow) && !/0 \/ 10/.test(b), msg: `aroma="${aromaRow.replace(/\s+/g, ' ')}" astringency="${astrRow.replace(/\s+/g, ' ')}"` }
})

const nyeri = byName('Nyeri Karindundu AA'); const rwanda = byName('Nyamasheke Red Bourbon')
await step('8-create-blind-cupping', async () => {
  await go('/journal/cupping/new')
  await page.getByRole('button', { name: 'Create session' }).click()
  const err = await page.locator('.form-banner').innerText()
  await page.getByLabel(/^Title/).fill('Acceptance blind table')
  await page.getByLabel(/^Dose per cup/).fill('11'); await page.getByLabel(/^Water per cup/).fill('200'); await page.getByLabel(/^Water temperature/).fill('93')
  await page.getByLabel(/Blind tasting/).check()
  await page.getByRole('button', { name: 'Create session' }).click(); await page.waitForURL(/cupping\/\d+$/); await settle()
  sessionId = idFrom(/cupping\/(\d+)/)
  const s = await j(`/cupping/${sessionId}`)
  return { ok: /title/i.test(err) && s.blind && s.status === 'draft' && s.ratio === '1:18.2', msg: `validation="${err}"` }
})

await step('9-register-samples', async () => {
  const form = page.locator('form', { has: page.getByRole('heading', { name: 'Add a sample' }) })
  const cards = page.locator('article.cup-sample')
  const add = async (n) => { await form.getByRole('button', { name: 'Add sample' }).click(); await cards.nth(n - 1).waitFor(); await settle() }
  await form.getByLabel(/^Coffee from your catalogue/).selectOption(String(nyeri.id)); await add(1)
  await form.getByLabel(/^Coffee from your catalogue/).selectOption(String(rwanda.id)); await add(2)
  await form.getByLabel(/^Name as you know it/).fill('Unlabelled bag from a friend'); await add(3)
  const s = await j(`/cupping/${sessionId}`)
  return { ok: s.samples.map((x) => x.sample_label).join('') === 'ABC', msg: `${s.sample_count} samples` }
})

await step('10-blind-hides-identity', async () => {
  await shot('cupping_blind')
  // Sample cards and the side-by-side table only: the add-sample picker legitimately lists the catalogue.
  const t = (await page.locator('article.cup-sample').allInnerTexts()).join(' ')
  const s = await j(`/cupping/${sessionId}`)
  const journal = JSON.stringify(await j('/journal?origin=cupping&limit=100'))
  const filtered = await j(`/journal?coffee_id=${nyeri.id}&origin=cupping`)
  return {
    ok: !t.includes('Nyeri') && !t.includes('Nyamasheke') && !t.includes('Unlabelled') && s.samples.every((x) => x.identity_hidden && !x.coffee && !x.coffee_label)
      && !journal.includes('Unlabelled bag') && filtered.items.every((e) => e.cupping?.id !== sessionId),
    msg: 'names absent from page, API, journal and coffee filter',
  }
})

await step('11-12-assess-sample-with-stages', async () => {
  const card = page.locator('article.cup-sample').first()
  await card.getByRole('button', { name: 'Assess' }).click()
  await addNote(card, 'blackcurrant')
  await scale(card, 'Acidity', 5); await scale(card, 'Aftertaste', 4); await scale(card, 'Enjoyment', 7, 1)
  await card.locator('summary', { hasText: 'Temperature stages' }).click()
  await card.getByRole('button', { name: /Add a stage/ }).click()
  await card.getByLabel(/^Measured temperature/).fill('70')
  await addNote(card.locator('fieldset.sx-stage-edit'), 'tomato')
  await shot('cupping_assess')
  await card.getByRole('button', { name: /Save sample A/ }).click(); await page.getByText('Sample A saved').waitFor(); await settle()
  const a = (await j(`/cupping/${sessionId}`)).samples[0]
  // second sample, quickly
  const card2 = page.locator('article.cup-sample').nth(1)
  await card2.getByRole('button', { name: 'Assess' }).click(); await scale(card2, 'Enjoyment', 8, 1); await card2.getByLabel(/Worth exploring/).check()
  await card2.getByRole('button', { name: /Save sample B/ }).click(); await page.getByText('Sample B saved').waitFor(); await settle()
  return { ok: a.acidity === 5 && a.enjoyment === 7 && a.stages[0]?.label === 'hot' && a.stages[0]?.temperature_c === 70 && a.stages[0]?.observed_notes[0] === 'tomato', msg: JSON.stringify(a.stages) }
})

await step('13-compare-samples', async () => {
  await page.getByRole('button', { name: 'Side by side' }).click()
  // wait for the saved sample B ("yes") to reach the table, not just for its first render
  await page.locator('.cup-table', { hasText: 'yes' }).waitFor({ timeout: 5000 }).catch(() => {})
  const table = await page.locator('.cup-table').innerText(); await shot('cupping_side_by_side')
  return { ok: /Acidity/.test(table) && /Enjoyment/.test(table) && /—/.test(table) && /yes/.test(table), msg: 'table rendered, dashes for missing' }
})

await step('14-reveal-keeps-assessments', async () => {
  await page.getByRole('button', { name: 'Reveal samples' }).click()
  await dlg().getByRole('button', { name: 'Reveal' }).click()
  await page.getByRole('button', { name: 'Samples', exact: true }).click()
  await page.locator('article.cup-sample h3', { hasText: 'Nyeri Karindundu AA' }).waitFor(); await shot('cupping_revealed')
  const t = await main(); const s = await j(`/cupping/${sessionId}`)
  return { ok: t.includes('Nyeri Karindundu AA') && s.samples[0].coffee?.id === nyeri.id && s.samples[0].enjoyment === 7 && s.samples[0].acidity === 5, msg: 'identities visible, scores unchanged' }
})

await step('15-prefer-and-complete', async () => {
  await page.getByRole('button', { name: 'Complete session' }).click()
  const s0 = await j(`/cupping/${sessionId}`)
  await dlg().getByLabel(/^Preferred sample/).selectOption(String(s0.samples[1].id))
  await dlg().getByLabel(/^Conclusion/).fill('B was rounder; A brighter.')
  await dlg().getByRole('button', { name: 'Complete', exact: true }).click()
  await page.getByText('B was rounder; A brighter.').waitFor(); await shot('cupping_completed')
  const s = await j(`/cupping/${sessionId}`)
  const t = await main()
  return { ok: s.status === 'completed' && s.preferred_sample_id === s0.samples[1].id && /B was rounder/.test(t) && !(await page.getByRole('heading', { name: 'Add a sample' }).count()), msg: 'completed, add-sample hidden' }
})

await step('16-register-visit', async () => {
  await go('/explore/new')
  await page.getByLabel(/^Place/).fill('Acceptance Roastery')
  await page.getByLabel(/^Kind/).selectOption('roastery')
  await page.getByLabel(/^City/).fill('Ipoh'); await page.getByLabel(/^Country/).fill('Malaysia')
  await page.getByLabel(/^Would you go back/).selectOption('yes')
  await page.getByRole('button', { name: 'Record visit' }).click(); await page.waitForURL(/explore\/\d+$/); await settle()
  visitId = idFrom(/explore\/(\d+)/)
  const v = await j(`/visits/${visitId}`)
  return { ok: v.kind === 'roastery' && v.would_return === true && v.city === 'Ipoh', msg: v.venue_name }
})

await step('17-upload-visit-photo', async () => {
  const file = path.join(SHOTS, 'acceptance-visit.png'); fs.writeFileSync(file, png(64, 48, [180, 140, 100]))
  await page.locator('input[type=file]').setInputFiles(file); await page.waitForSelector('.visit-photos img'); await settle()
  const ok = await page.locator('.visit-photos img').first().evaluate((img) => img.complete && img.naturalWidth === 64)
  await shot('visit_detail')
  return { ok, msg: 'image rendered from the API' }
})

await step('18-visit-linked-tasting', async () => {
  await page.getByRole('link', { name: 'Add a tasting' }).click(); await page.waitForURL(/journal\/new\?visit=/); await settle()
  await page.getByLabel(/^Coffee from your catalogue/).selectOption(String(rwanda.id))
  await scale(page, 'Enjoyment', 7, 1); await addNote(page, 'red apple')
  const bought = page.getByLabel(/I bought a bag/); await bought.click(); await page.waitForTimeout(200)
  if (!(await bought.isChecked())) { await shot('visit_tasting_checkbox'); throw new Error('purchased checkbox did not stay checked') }
  await page.getByRole('button', { name: 'Add to journal' }).click(); await page.waitForURL(/\/journal\/tastings\/\d+$/); await settle()
  visitTastingId = idFrom(/tastings\/(\d+)/)
  const t = await j(`/tastings/${visitTastingId}`)
  return { ok: t.visit?.id === visitId && t.context === 'roastery' && t.purchased, msg: `context=${t.context}` }
})

await step('19-same-assessment-once-in-journal', async () => {
  const all = (await j('/journal?limit=100&include_archived=true')).items.filter((e) => e.source === 'tasting' && e.id === visitTastingId)
  await go(`/explore/${visitId}`); const v = await main()
  await go('/journal?origin=visit'); await summaryLine(1); const t = await main()
  return { ok: all.length === 1 && all[0].origin === 'visit' && /Nyamasheke Red Bourbon/.test(v) && /Brought home/i.test(v) && /Nyamasheke Red Bourbon/.test(t), msg: 'one journal row, shown on the visit' }
})

await step('20-compare-coffees', async () => {
  await go(`/journal/compare?coffee=${sidama.id}&coffee=${rwanda.id}&coffee=${byName('Guji Hambela Washed').id}`)
  await shot('compare')
  const cols = await page.locator('.cmp-col').count(); const t = await main()
  return { ok: cols === 3 && /not quality scores/.test(t) && /unknown/.test(t) && /Cupping samples/.test(t), msg: `${cols} columns` }
})

await step('22-filter-journal', async () => {
  // Wait until the page shows the same total the API returns for the URL's filters.
  const shown = async (query) => {
    const total = (await j(`/journal?${query}&limit=1`)).total
    await summaryLine(total)
    return total
  }
  await go('/journal')
  await page.getByText('Search and filter').click()
  await page.getByLabel(/^Context/).selectOption('cafe'); await page.waitForURL(/context=cafe/)
  const cafe = await shown('context=cafe')
  const ctxOk = (await j('/journal?context=cafe&limit=100')).items.every((e) => e.context === 'cafe')
  await page.getByLabel(/^Coffee/).first().selectOption(String(sidama.id)); await page.waitForURL(new RegExp(`coffee=${sidama.id}`))
  const one = await shown(`context=cafe&coffee_id=${sidama.id}`)
  const today = new Date().toLocaleDateString('en-CA')  // the local date the app records (UTC broke 00:00-08:00 at +08)
  await go('/journal?from=2000-01-01&to=2000-12-31'); await page.getByText('Nothing matches these filters').waitFor()
  await go(`/journal?from=${today}&to=${today}&coffee=${sidama.id}`)
  const dated = await shown(`date_from=${today}&date_to=${today}&coffee_id=${sidama.id}`)
  await shot('journal_filtered')
  return { ok: cafe >= 2 && ctxOk && one === 1 && dated === 1, msg: `cafe=${cafe} cafe+sidama=${one} today+sidama=${dated}` }
})

await step('23-no-inventory-deduction', async () => {
  const after = await sumStock(); const bags = (await j('/bags?status=all&limit=200')).total
  return { ok: after === stockBefore && bags === bagCountBefore, msg: `stock ${stockBefore} -> ${after} mg` }
})

await step('24-refresh-persists', async () => {
  await go(`/journal/tastings/${tastingId}`); await page.reload(); await settle(); const a = await main()
  await go(`/journal/cupping/${sessionId}`); await page.reload(); await settle(); const b = await main()
  return { ok: /Better on the second cup/.test(a) && /candied ginger/.test(a) && /B was rounder/.test(b), msg: 'tasting and session survive reload' }
})

await step('25-desktop-and-mobile', async () => {
  const pages = ['/journal', `/journal/tastings/${tastingId}`, '/journal/new', `/journal/cupping/${sessionId}`, '/journal/cupping/new', '/explore', `/explore/${visitId}`, `/journal/compare?coffee=${sidama.id}&coffee=${rwanda.id}`, `/coffees/${rwanda.id}`]
  for (const p of pages) { await go(p); await overflow(page, 'desktop ' + p) }
  const m = await mkctx({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  for (const p of pages) { await go(p, m.page); await overflow(m.page, 'mobile ' + p); await shot('mobile' + p.replace(/\W+/g, '_'), m.page) }
  const tab = await m.page.locator('.tabbar').innerText()
  await m.ctx.close()
  return { ok: layout.length === 0 && /Journal/.test(tab) && /Explore/.test(tab), msg: `tabbar="${tab.replace(/\s+/g, ' ')}" overflow=${layout.join('; ') || 'none'}` }
}, false)

await step('26-light-and-dark', async () => {
  const d = await mkctx({ colorScheme: 'dark' })
  const bgs = []
  for (const p of ['/journal', `/journal/cupping/${sessionId}`, `/explore/${visitId}`, `/journal/compare?coffee=${sidama.id}&coffee=${rwanda.id}`]) {
    await go(p, d.page); await shot('dark' + p.replace(/\W+/g, '_').slice(0, 40), d.page)
    bgs.push(await d.page.evaluate(() => getComputedStyle(document.body).backgroundColor))
  }
  const fill = await d.page.locator('.sx-bar__fill').first().evaluate((e) => getComputedStyle(e).backgroundColor)
  await d.ctx.close()
  const dark = bgs.every((c) => { const [r, g, b] = c.match(/\d+/g).map(Number); return r + g + b < 200 })
  return { ok: dark && fill !== 'rgba(0, 0, 0, 0)', msg: `bg=${bgs[0]} bar=${fill}` }
}, false)

await step('27-library-and-lab-intact', async () => {
  await go('/library'); const lib = await main()
  await go(`/coffees/${byName('Guji Hambela Washed').id}`); await page.waitForSelector('#sensory-h'); const c = await main(); await shot('coffee_detail_sections')
  await go('/lab'); const lab = await main()
  await go('/lab/brews'); const hist = await main()
  const guji = await j(`/coffees/${byName('Guji Hambela Washed').id}`)
  return { ok: /Guji Hambela Washed/.test(lib) && /Brewing/.test(c) && /Tastings/.test(c) && /brew reviews? (is|are) under Brewing/.test(c) && /Recent brews/.test(lab) && /Daily V60/.test(hist) && guji.enjoyment_rating === byName('Guji Hambela Washed').enjoyment_rating, msg: 'library, coffee page sections, lab, history' }
}, false)

await step('extra-keyboard-and-errors', async () => {
  await go('/journal/new')
  await page.getByLabel(/^Context/).focus(); await page.keyboard.press('Tab')
  const f1 = await page.evaluate(() => document.activeElement?.closest('.field')?.querySelector('label')?.textContent ?? '')
  const ring = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle !== 'none' || getComputedStyle(document.activeElement).boxShadow !== 'none')
  const radio = page.getByRole('radiogroup', { name: 'Aroma', exact: true }).getByRole('radio').first()
  await radio.focus(); await page.keyboard.press('ArrowRight'); const checked = await page.getByRole('radiogroup', { name: 'Aroma', exact: true }).getByRole('radio').nth(1).isChecked()
  await go('/journal/tastings/abc'); const a = await main()
  await go('/journal/cupping/999999'); const b = await main()
  await go('/explore/999999'); const c = await main()
  return { ok: /How it was prepared/.test(f1) && ring && checked && /does not exist/.test(a) && /Not found/.test(b) && /Not found/.test(c), msg: `tab->${f1} arrow-select=${checked}` }
}, false)

// GET ... ERR_ABORTED = a read cancelled because the script navigated on; not an application failure.
const unexpected = failedReqs.filter((r) => !/-> 4(04|09|22)$/.test(r) && !/^GET .*net::ERR_ABORTED$/.test(r))
note('console-errors', consoleErrors.filter((e) => !/Failed to load resource/.test(e)).length === 0, consoleErrors.slice(0, 6).join(' || '))
note('network-unexpected', unexpected.length === 0, `${failedReqs.length} non-2xx total; unexpected: ${unexpected.slice(0, 6).join(' || ')}`)
fs.writeFileSync(path.join(HERE, 'sensory-results.json'), JSON.stringify({ results, consoleErrors, failedReqs, layout }, null, 2))
console.log(`\n${results.filter((r) => r.ok).length}/${results.length} passed`)
await browser.close()
