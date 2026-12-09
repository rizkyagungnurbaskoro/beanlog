// Identity and workspace-isolation browser acceptance (Phase 7A, ADR-10). Not part of CI.
// Requires playwright-core and a system Chrome outside this repository, an ISOLATED preview
// (scripts/preview.sh with BEANLOG_PREVIEW_DIR and its own ports) and two synthetic accounts:
//   A = the preview account (owns the seeded demo data): ACCEPT_CREDENTIALS=<dir>/preview-account.txt
//   B = an empty second account created with the operator CLI:
//       python -m app.identity.admin create-account --email second@beanlog.test --password-stdin
//       B_EMAIL=second@beanlog.test B_PASSWORD_FILE=<file holding B's password>
// Never point it at personal data.
import { chromium } from 'playwright-core'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { credentials, CSRF } from './auth.mjs'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SHOTS = process.env.SHOTS ?? path.join(HERE, '..', 'shots')
const BASE = process.env.BASE ?? 'http://127.0.0.1:5219'
fs.mkdirSync(SHOTS, { recursive: true })
const A = credentials()
const B = { email: process.env.B_EMAIL, password: fs.readFileSync(process.env.B_PASSWORD_FILE, 'utf8').trim() }
const A_COFFEES = ['Nyeri Karindundu AA', 'Guji Hambela Washed'] // seeded preview names

const results = []; const consoleErrors = []; const unexpected = []
let revoked = false // after "sign out of all devices", 401s from the other browser are the point
const note = (id, ok, msg) => { results.push({ id, ok, msg }); console.log(ok ? 'PASS' : 'FAIL', id, msg ?? '') }
async function step(id, fn) {
  try { const m = await fn(); note(id, m?.ok ?? true, m?.msg ?? '') } catch (e) { note(id, false, 'EXC ' + String(e.message).split('\n')[0]) }
}
// 401s from the session probe while signed out, and deliberate probes, are expected
const EXPECTED = [/auth\/session -> 401/, /auth\/login -> 401/, /(coffees|cupping|photos)\/1(\/file)? -> 404/, /POST \/api\/v1\/roasters -> 403/, /coffees\?status=active.* -> 401/, /auth\/refresh -> 401/, /after-revoke.* -> 401/]

const browser = await chromium.launch({ channel: 'chrome', headless: true })
async function mkctx(opts = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts })
  const watch = (page) => {
    page.on('console', (m) => { if (m.type() === 'error' && !/status of 40[134]/.test(m.text())) consoleErrors.push(`[${page.url()}] ${m.text()}`) })
    page.on('pageerror', (e) => consoleErrors.push(`[${page.url()}] PAGEERROR ${e.message}`))
    page.on('response', (r) => {
      const line = `${r.request().method()} ${r.url().replace(BASE, '')} -> ${r.status()}`
      if (r.status() >= 400 && !EXPECTED.some((re) => re.test(line)) && !(revoked && r.status() === 401)) unexpected.push(line)
    })
  }
  ctx.on('page', watch)
  const page = await ctx.newPage()
  return { ctx, page }
}
const shot = (n, p) => p.screenshot({ path: path.join(SHOTS, 'id-' + n + '.png'), fullPage: true })
const settle = async (p) => {
  await p.waitForLoadState('networkidle')
  await p.waitForFunction(() => !document.querySelector('[aria-busy="true"], main [role="status"]'), null, { timeout: 8000 }).catch(() => {})
}
const go = async (p, url) => { await p.goto(BASE + url); await settle(p) }
const text = (p) => p.locator('body').innerText()
async function signIn(p, who) {
  await p.getByLabel(/^Email/).fill(who.email)
  await p.getByLabel(/^Password/).fill(who.password)
  await p.getByRole('button', { name: 'Sign in' }).click()
  await p.locator('.shell').waitFor({ timeout: 10000 })
  await settle(p)
}
const signInScreen = (p) => p.getByRole('heading', { name: 'Sign in to your archive' })

let { ctx, page } = await mkctx()

await step('1-signed-out-shows-sign-in-only', async () => {
  const api = []
  page.on('request', (r) => { if (r.url().includes('/api/')) api.push(r.url().replace(BASE, '')) })
  await go(page, '/library')
  await signInScreen(page).waitFor(); await shot('sign-in', page)
  const t = await text(page)
  const leaked = api.filter((u) => !/\/api\/v1\/auth\/(session|config)$/.test(u))
  return { ok: leaked.length === 0 && !A_COFFEES.some((c) => t.includes(c)) && !t.includes('Registration'), msg: `api calls: ${api.join(', ')}` }
})

await step('2-wrong-password-and-unknown-account-same-message', async () => {
  await page.getByLabel(/^Email/).fill(A.email); await page.getByLabel(/^Password/).fill('definitely not it 123')
  await page.getByRole('button', { name: 'Sign in' }).click()
  const m1 = await page.getByRole('alert').innerText()
  await page.getByLabel(/^Email/).fill('nobody@beanlog.test')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForTimeout(300)
  const m2 = await page.getByRole('alert').innerText(); await shot('sign-in-error', page)
  return { ok: m1 === m2 && /incorrect/.test(m1), msg: m1 }
})

await step('3-sign-in-keeps-deep-link-and-shows-own-data', async () => {
  await page.getByLabel(/^Email/).fill(A.email); await page.getByLabel(/^Password/).fill(A.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('.shell').waitFor(); await settle(page)
  const t = await text(page); await shot('a-library', page)
  return { ok: new URL(page.url()).pathname === '/library' && A_COFFEES.every((c) => t.includes(c)), msg: page.url() }
})

await step('4-tokens-not-readable-by-script-or-stored', async () => {
  const s = await page.evaluate(() => ({ cookie: document.cookie, ls: JSON.stringify(localStorage), ss: JSON.stringify(sessionStorage) }))
  const cookies = await ctx.cookies()
  const at = cookies.find((c) => c.name === 'beanlog_at'), rt = cookies.find((c) => c.name === 'beanlog_rt')
  const ok = !/blat_|blrt_/.test(s.cookie + s.ls + s.ss) && at?.httpOnly && rt?.httpOnly && at.sameSite === 'Strict' && rt.path === '/api/v1/auth'
  return { ok, msg: `document.cookie="${s.cookie}" localStorage keys=${Object.keys(JSON.parse(s.ls)).join(',')}` }
})

await step('5-csrf-header-required-for-cookie-writes', async () => {
  const r = await page.evaluate(async () => {
    const without = await fetch('/api/v1/roasters', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"name":"probe"}' })
    return { status: without.status, code: (await without.json()).code }
  })
  return { ok: r.status === 403 && r.code === 'csrf_header_missing', msg: JSON.stringify(r) }
})

await step('6-expired-access-token-refreshes-transparently', async () => {
  let forced = 0
  await page.route('**/api/v1/coffees?*', async (route) => {
    if (forced++ === 0) return route.fulfill({ status: 401, contentType: 'application/json', body: '{"detail":"expired","code":"access_expired"}' })
    return route.continue()
  })
  // the client skips a refresh another tab did in the last 5 s; pretend that was long ago
  await page.evaluate(() => localStorage.removeItem('beanlog.lastRefreshAt'))
  const refreshes = []
  page.on('request', (r) => { if (r.url().endsWith('/auth/refresh')) refreshes.push(r.url()) })
  await go(page, '/library?probe=1')
  await page.unroute('**/api/v1/coffees?*')
  const t = await text(page)
  return { ok: refreshes.length === 1 && A_COFFEES.some((c) => t.includes(c)) && !(await signInScreen(page).isVisible()), msg: `forced=${forced} refreshes=${refreshes.length}` }
})

await step('7-account-page-and-devices', async () => {
  await page.getByRole('link', { name: /^Account:/ }).first().click(); await settle(page)
  await page.getByRole('heading', { name: 'Signed-in devices' }).waitFor()
  const t = await text(page); await shot('account', page)
  return { ok: t.includes(A.email) && t.includes('This device') && /Chrome on macOS/.test(t), msg: 'devices listed' }
})

await step('8-cross-tab-sign-out', async () => {
  const tab2 = await ctx.newPage(); await go(tab2, '/inventory')
  const before = await signInScreen(tab2).isVisible()
  await page.getByRole('button', { name: 'Sign out', exact: true }).last().click()
  await signInScreen(page).waitFor({ timeout: 5000 })
  await signInScreen(tab2).waitFor({ timeout: 5000 }) // no reload: BroadcastChannel
  const t2 = await text(tab2); await shot('tab2-after-sign-out', tab2)
  await tab2.close()
  return { ok: !before && !A_COFFEES.some((c) => t2.includes(c)), msg: 'second tab returned to sign-in without reload' }
})

await step('9-switching-account-clears-everything', async () => {
  await go(page, '/library')
  await signIn(page, B)
  const pages = ['/', '/library', '/inventory', '/roasters', '/lab', '/journal', '/journal/cupping', '/explore', '/intelligence', '/search?q=Nyeri']
  const seen = []
  for (const u of pages) { await go(page, u); const t = await text(page); for (const c of A_COFFEES) if (t.includes(c)) seen.push(`${u}: ${c}`) }
  await go(page, '/library'); await shot('b-library-empty', page)
  return { ok: seen.length === 0, msg: seen.join('; ') || `${pages.length} pages show none of A's records` }
})

await step('10-b-cannot-open-a-records-by-url', async () => {
  await go(page, '/coffees/1'); const t1 = await text(page)
  await go(page, '/journal/cupping/1'); const t2 = await text(page); await shot('b-foreign-url', page)
  const photo = await page.evaluate(async () => (await fetch('/api/v1/photos/1/file')).status)
  return { ok: !A_COFFEES.some((c) => (t1 + t2).includes(c)) && /not found|does not exist|could not/i.test(t1) && photo === 404, msg: `photo status ${photo}` }
})

await step('11-sign-out-everywhere-ends-other-browsers', async () => {
  const other = await mkctx(); await go(other.page, '/'); await signIn(other.page, B)
  await go(page, '/account')
  revoked = true
  await page.getByRole('button', { name: 'Sign out of all devices' }).click()
  await signInScreen(page).waitFor()
  await other.page.evaluate(() => fetch('/api/v1/coffees?after-revoke=1', { headers: { 'X-BeanLog-CSRF': '1' } }))
  await other.page.getByRole('link', { name: 'Library' }).first().click()
  await signInScreen(other.page).waitFor({ timeout: 8000 })
  await other.ctx.close()
  revoked = false
  return { ok: true, msg: 'other browser shown the sign-in screen after its next request' }
})

await step('12-mobile-and-dark-sign-in-layout', async () => {
  const m = await mkctx({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' })
  await go(m.page, '/'); await signInScreen(m.page).waitFor()
  const o = await m.page.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }))
  await shot('sign-in-mobile-dark', m.page)
  await signIn(m.page, A); await go(m.page, '/account'); await shot('account-mobile-dark', m.page)
  const o2 = await m.page.evaluate(() => ({ sw: document.documentElement.scrollWidth, w: window.innerWidth }))
  await m.page.getByRole('button', { name: 'Sign out', exact: true }).last().click(); await signInScreen(m.page).waitFor()
  await m.ctx.close()
  return { ok: o.sw <= o.w && o2.sw <= o2.w, msg: `sign-in ${o.sw}/${o.w}, account ${o2.sw}/${o2.w}` }
})

await step('13-keyboard-sign-in', async () => {
  const k = await mkctx(); await go(k.page, '/'); await signInScreen(k.page).waitFor()
  await k.page.keyboard.press('Tab'); const f1 = await k.page.evaluate(() => document.activeElement?.getAttribute('type'))
  await k.page.keyboard.type(A.email); await k.page.keyboard.press('Tab'); await k.page.keyboard.type(A.password); await k.page.keyboard.press('Enter')
  await k.page.locator('.shell').waitFor({ timeout: 8000 })
  await k.ctx.close()
  return { ok: f1 === 'email', msg: 'tab order email → password, Enter submits' }
})

await step('console-errors', async () => ({ ok: consoleErrors.length === 0, msg: consoleErrors.slice(0, 5).join(' || ') }))
await step('network-unexpected', async () => ({ ok: unexpected.length === 0, msg: unexpected.slice(0, 8).join('; ') }))
await browser.close()
const passed = results.filter((r) => r.ok).length
console.log(`\n${passed}/${results.length} passed`)
process.exit(passed === results.length ? 0 : 1)
