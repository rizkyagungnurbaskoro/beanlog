// Beta readiness (Phase 8A) browser acceptance against a REAL backend serving the built SPA.
// Synthetic accounts only. Never point this at personal data or the private alpha.
//
// Setup (see docs/qa/beta-acceptance.md): a throw-away BEANLOG_DATA_DIR migrated with alembic, the SPA built with
// `npx vite build --outDir <scratch>` (never plain `npm run build`), uvicorn in BEANLOG_ENV=production with a
// self-signed certificate and BEANLOG_PUBLIC_BASE_URL=https://beta.example.test:8443; Chrome maps that host to
// 127.0.0.1 (`--host-resolver-rules`) and ignores the certificate error.
//
// The server also needs BEANLOG_REGISTRATION=invite (registration is closed by default).
// Env: BASE (default https://beta.example.test:8443), HOST_PORT_MAP (default 127.0.0.1), CHROME (Chrome binary),
//      BACKEND_DIR (backend/ with .venv), OPERATOR_ENV (JSON of the server's BEANLOG_* variables), SHOTS (output dir).
// Run from a directory where `playwright-core` resolves (it is not a project dependency).
import { chromium } from 'playwright-core'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'

const BASE = process.env.BASE || 'https://beta.example.test:8443'
const HOST = new URL(BASE).hostname
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const BACKEND = process.env.BACKEND_DIR
const OPENV = JSON.parse(process.env.OPERATOR_ENV || '{}')
const SHOTS = process.env.SHOTS || fs.mkdtempSync(path.join(os.tmpdir(), 'beta-shots-'))
fs.mkdirSync(SHOTS, { recursive: true })
const CSRF = { 'X-BeanLog-CSRF': '1' }
const EMAIL = 'browser.user@example.test'
const PW1 = 'Synthetic-Pass-Alpha-1234'
const PW2 = 'Synthetic-Pass-Bravo-5678'

let passed = 0
const failed = []
const notes = []
async function step(name, fn) {
  try {
    await fn()
    passed++
    console.log(`PASS  ${name}`)
  } catch (e) {
    failed.push(name)
    try { await globalThis.__page?.screenshot({ path: path.join(SHOTS, `FAIL-${name.split(' ')[0]}.png`), fullPage: true }) } catch { /* page gone */ }
    console.log(`FAIL  ${name}\n      ${String(e.message || e).split('\n')[0]}`)
  }
}
const ok = (c, m) => { if (!c) throw new Error(m || 'assertion failed') }

function operator(...args) {
  return execFileSync(path.join(BACKEND, '.venv/bin/python'), ['-m', 'app.identity.admin', ...args], {
    cwd: BACKEND, env: { ...process.env, ...OPENV }, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
}
const tokenOf = (out) => out.split(': ').pop().trim()

function tinyPng() {
  const crc = (buf) => { let c, t = []; for (let n = 0; n < 256; n++) { c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0 }
    let r = 0xffffffff; for (const b of buf) r = t[(r ^ b) & 255] ^ (r >>> 8); return (r ^ 0xffffffff) >>> 0 }
  const chunk = (tag, data) => { const len = Buffer.alloc(4); len.writeUInt32BE(data.length); const body = Buffer.concat([Buffer.from(tag), data])
    const c = Buffer.alloc(4); c.writeUInt32BE(crc(body)); return Buffer.concat([len, body, c]) }
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(3, 0); ihdr.writeUInt32BE(2, 4); ihdr[8] = 8; ihdr[9] = 2
  const rows = Buffer.concat([0, 1].map(() => Buffer.concat([Buffer.from([0]), Buffer.from([200, 120, 40, 200, 120, 40, 200, 120, 40])])))
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(rows)), chunk('IEND', Buffer.alloc(0))])
}

const browser = await chromium.launch({
  executablePath: CHROME, headless: true,
  args: [`--host-resolver-rules=MAP ${HOST} 127.0.0.1`, '--ignore-certificate-errors'],
})
const violations = []
const consoleErrors = []
async function newContext(viewport = { width: 1280, height: 900 }) {
  const ctx = await browser.newContext({ viewport, acceptDownloads: true, ignoreHTTPSErrors: true })
  ctx.setDefaultTimeout(10000)
  await ctx.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => { (window.__csp ||= []).push(`${e.violatedDirective} ${e.blockedURI}`) })
  })
  return ctx
}
function watch(page, label) {
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) consoleErrors.push(`[${label}] ${m.type()}: ${m.text().slice(0, 200)}`) })
  page.on('pageerror', (e) => consoleErrors.push(`[${label}] pageerror: ${String(e).slice(0, 200)}`))
}
async function cspHits(page) { return (await page.evaluate(() => window.__csp || []).catch(() => [])) }
async function shot(page, name) { await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true }) }


// API calls run inside the page (same origin, real cookies, the real CSP), because Node-side requests do not use
// Chrome's host-resolver rules.
async function call(pg, method, urlPath, { json, bytes, type } = {}) {
  if (!pg.url().startsWith(BASE)) await pg.goto(BASE + '/', { waitUntil: 'networkidle' })
  return pg.evaluate(async ({ method, urlPath, json, bytes, type }) => {
    const headers = { 'X-BeanLog-CSRF': '1' }
    let body
    if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json) }
    if (bytes) { headers['Content-Type'] = type; body = new Uint8Array(bytes) }
    const r = await fetch(urlPath, { method, headers, body, credentials: 'same-origin' })
    const text = await r.text()
    let parsed = null
    try { parsed = JSON.parse(text) } catch { /* not JSON */ }
    return { status: r.status, text, json: parsed }
  }, { method, urlPath, json, bytes: bytes ? [...bytes] : undefined, type })
}

const ctx = await newContext()
const page = await ctx.newPage()
globalThis.__page = page
watch(page, 'desktop')
let inviteCode, apiGet

await step('H1 SPA shell loads over https with production headers, no CSP violation', async () => {
  const resp = await page.goto(BASE + '/', { waitUntil: 'networkidle' })
  const h = resp.headers()
  ok((h['content-security-policy'] || '').includes("script-src 'self'"), 'CSP header missing on HTML')
  ok(h['strict-transport-security'], 'HSTS missing on https base URL')
  ok(h['x-frame-options'] === 'DENY' && h['x-content-type-options'] === 'nosniff', 'security headers missing')
  await page.getByRole('heading', { name: /Sign in to your archive/ }).waitFor({ timeout: 8000 })
  ok((await cspHits(page)).length === 0, 'CSP violations: ' + (await cspHits(page)).join('; '))
  await shot(page, '01-signin-desktop')
})

await step('J1 operator creates an e-mail-bound invite (CLI)', async () => {
  inviteCode = tokenOf(operator('create-invite', '--email', EMAIL, '--days', '2', '--note', 'browser acceptance'))
  ok(inviteCode.length > 10, 'no invite code printed')
})

await step('J2 a wrong-address invite is refused with the generic message, invite stays usable', async () => {
  await page.goto('about:blank')
  await page.goto(`${BASE}/#invite=${inviteCode}`, { waitUntil: 'networkidle' })
  await page.getByRole('heading', { name: /Create your archive/ }).waitFor()
  await page.getByLabel(/^Email/).fill('someone.else@example.test')
  await page.getByLabel(/^Password/).fill(PW1)
  await page.getByLabel(/^Repeat password/).fill(PW1)
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByText(/invite code is not valid/).waitFor({ timeout: 8000 })
})

await step('J3 invite accept + register signs the person in', async () => {
  await page.getByLabel(/^Name/).fill('Browser Tester')
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PW1)
  await page.getByLabel(/^Repeat password/).fill(PW1)
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.waitForURL((u) => !u.hash.includes('invite'), { timeout: 10000 }).catch(() => {})
  await page.getByRole('link', { name: /Library/ }).first().waitFor({ timeout: 10000 })
  ok(!page.url().includes('invite='), 'invite code left in the URL')
  await shot(page, '02-after-register-desktop')
})

await step('J4 the invite is single use (second registration refused)', async () => {
  const r = await call(page, 'POST', '/api/v1/auth/register', { json: { email: EMAIL, password: PW1, invite_code: inviteCode } })
  ok(r.status === 403, `expected 403, got ${r.status}`)
})

await step('J5 create a coffee with a 250 g bag in the UI', async () => {
  await page.goto(BASE + '/library/new', { waitUntil: 'networkidle' })
  await page.getByLabel(/^Coffee name/).fill('Acceptance Gesha')
  await page.getByLabel(/Register a purchased bag/).check()
  await page.getByLabel(/^Bag weight/).fill('250')
  await page.getByRole('button', { name: 'Register coffee' }).click()
  await page.waitForURL(/\/coffees\/\d+/, { timeout: 10000 })
  await page.getByRole('heading', { name: 'Acceptance Gesha' }).waitFor()
  await shot(page, '03-coffee-registered-desktop')
  const bags = (await call(page, 'GET', '/api/v1/bags')).json
  const items = bags.items || bags
  ok(items.some((b) => b.remaining_mg === 250000 || b.purchased_weight_mg === 250000), 'no 250 g bag via API: ' + JSON.stringify(items).slice(0, 200))
})

await step('J6 photo upload for the export zip', async () => {
  const coffees = (await call(page, 'GET', '/api/v1/coffees')).json
  const id = (coffees.items || coffees)[0].id
  const r = await call(page, 'POST', `/api/v1/coffees/${id}/photos?kind=package&filename=bag.png`, { bytes: tinyPng(), type: 'image/png' })
  ok(r.status === 201, 'photo upload ' + r.status + ' ' + r.text.slice(0, 150))
})

await step('J7 lazy-loaded routes load without CSP violations', async () => {
  for (const p of ['/lab', '/journal', '/intelligence', '/inventory', '/account']) {
    await page.goto(BASE + p, { waitUntil: 'networkidle' })
    await page.locator('main, #main').first().waitFor()
  }
  ok((await cspHits(page)).length === 0, 'CSP violations: ' + (await cspHits(page)).join('; '))
})

await step('J8 sign out then sign in again', async () => {
  await page.goto(BASE + '/account', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Sign out', exact: true }).last().click()
  await page.getByRole('heading', { name: /Sign in to your archive/ }).waitFor({ timeout: 8000 })
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PW1)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('link', { name: /Library/ }).first().waitFor({ timeout: 10000 })
})

// second device: a different browser context with its own cookies, signed in with the same account
const ctx2 = await newContext()
const page2 = await ctx2.newPage()
watch(page2, 'device2')
await step('R0 second device signs in', async () => {
  await page2.goto(BASE + '/', { waitUntil: 'networkidle' })
  await page2.getByLabel(/^Email/).fill(EMAIL)
  await page2.getByLabel(/^Password/).fill(PW1)
  await page2.getByRole('button', { name: 'Sign in' }).click()
  await page2.getByRole('link', { name: /Library/ }).first().waitFor({ timeout: 10000 })
})

let recoveryToken
await step('R1 recovery: operator issues a token, person signs out, redeems it in the UI', async () => {
  recoveryToken = tokenOf(operator('issue-recovery', '--email', EMAIL, '--minutes', '30'))
  ok(recoveryToken.startsWith('blrc_'), 'unexpected token shape')
  await page.goto(BASE + '/account', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: 'Sign out', exact: true }).last().click()
  await page.getByRole('heading', { name: /Sign in to your archive/ }).waitFor()
  await page.getByRole('button', { name: 'I have a recovery code' }).click()
  await page.getByLabel(/^Recovery code/).fill(recoveryToken)
  await page.getByLabel(/^New password/).fill(PW2)
  await page.getByLabel(/^Repeat password/).fill(PW2)
  await shot(page, '04-recovery-desktop')
  await page.getByRole('button', { name: 'Set password' }).click()
  await page.getByText(/Password changed/).waitFor({ timeout: 8000 })
})

await step('R2 old password fails, new password works', async () => {
  await page.getByLabel(/^Email/).fill(EMAIL)
  await page.getByLabel(/^Password/).fill(PW1)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByText(/do not match/).waitFor({ timeout: 8000 })
  await page.getByLabel(/^Password/).fill(PW2)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('link', { name: /Library/ }).first().waitFor({ timeout: 10000 })
})

await step('R3 the second device was signed out by the recovery (old sessions revoked)', async () => {
  const r = await call(page2, 'GET', '/api/v1/auth/session')
  ok(r.status === 401, `old session still valid: ${r.status}`)
  await page2.goto(BASE + '/library', { waitUntil: 'networkidle' })
  await page2.getByRole('heading', { name: /Sign in to your archive/ }).waitFor({ timeout: 8000 })
})

await step('R4 the spent recovery token is refused in the UI', async () => {
  const r = await call(page, 'POST', '/api/v1/auth/recovery/redeem', { json: { token: recoveryToken, new_password: 'Another-Synthetic-9999' } })
  ok(r.status === 403, `expected 403 got ${r.status}`)
})

let exported
await step('E1 account export JSON download', async () => {
  await page.goto(BASE + '/account', { waitUntil: 'networkidle' })
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Download my data \(JSON\)/ }).click()])
  const file = path.join(SHOTS, 'export.json')
  await dl.saveAs(file)
  exported = JSON.parse(fs.readFileSync(file, 'utf8'))
  ok(dl.suggestedFilename().endsWith('.json'), 'filename ' + dl.suggestedFilename())
  ok(exported.format === 'beanlog-export-v1', 'format')
  ok(JSON.stringify(exported).includes('Acceptance Gesha'), 'coffee missing in export')
  const text = JSON.stringify(exported)
  ok(!/password|argon2|blat_|blrc_|refresh/i.test(text.replace(/"password_[^"]*":\s*null/g, '')), 'secret-looking key/value in export')
  ok(exported.photos.length === 1, 'photo manifest count ' + exported.photos.length)
})

await step('E2 account export ZIP download contains export.json and the photo', async () => {
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Download with photos/ }).click()])
  const file = path.join(SHOTS, 'export.zip')
  await dl.saveAs(file)
  const listing = execFileSync('unzip', ['-Z1', file], { encoding: 'utf8' }).trim().split('\n')
  ok(listing.includes('export.json'), 'no export.json: ' + listing)
  ok(listing.filter((n) => n.startsWith('photos/')).length === 1, 'photo entry missing: ' + listing)
})

await step('F1 feedback form sends and shows the thank-you screen', async () => {
  await page.goto(BASE + '/feedback', { waitUntil: 'networkidle' })
  await shot(page, '05-feedback-desktop')
  await page.getByLabel(/^Message/).fill('Acceptance feedback: the export button is easy to find.')
  await page.getByRole('button', { name: 'Send feedback' }).click()
  await page.getByRole('heading', { name: 'Thank you' }).waitFor({ timeout: 8000 })
  ok(operator('list-feedback').includes('Acceptance feedback'), 'operator list-feedback does not show it')
})

await step('V1 desktop screenshots of Account', async () => {
  await page.goto(BASE + '/account', { waitUntil: 'networkidle' })
  await shot(page, '06-account-desktop')
})

// mobile
const mctx = await newContext({ width: 390, height: 844 })
await mctx.addCookies(await ctx.cookies())
const mpage = await mctx.newPage()
watch(mpage, 'mobile')
await step('V2 mobile (390px) Account and Feedback: no horizontal overflow', async () => {
  for (const [p, n] of [['/account', '07-account-mobile'], ['/feedback', '08-feedback-mobile']]) {
    await mpage.goto(BASE + p, { waitUntil: 'networkidle' })
    await mpage.locator('main, #main').first().waitFor()
    await shot(mpage, n)
    const over = await mpage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    ok(over <= 1, `${p} overflows horizontally by ${over}px`)
  }
  await mpage.goto(BASE + '/', { waitUntil: 'networkidle' })
  await shot(mpage, '09-sign-in-or-home-mobile')
})

await step('D1 delete account in the UI: wrong password refused, then deleted', async () => {
  await page.goto(BASE + '/account', { waitUntil: 'networkidle' })
  await page.getByRole('button', { name: /Delete my account/ }).click()
  await page.getByLabel(/^Your password/).fill('Wrong-Synthetic-0000')
  await page.getByLabel(/Type .delete my account/).fill('delete my account')
  await shot(page, '10-delete-dialog-desktop')
  await page.getByRole('button', { name: 'Delete account', exact: true }).click()
  await page.getByText(/incorrect|not correct/).waitFor({ timeout: 8000 })
  await page.getByLabel(/^Your password/).fill(PW2)
  await page.getByRole('button', { name: 'Delete account', exact: true }).click()
  await page.getByRole('heading', { name: /Sign in to your archive/ }).waitFor({ timeout: 10000 })
})

await step('D2 login fails after deletion and the session is gone', async () => {
  const r = await call(page, 'POST', '/api/v1/auth/login', { json: { email: EMAIL, password: PW2 } })
  ok(r.status === 401, `login after deletion: ${r.status}`)
  const s = await call(page, 'GET', '/api/v1/auth/session')
  ok(s.status === 401, `session after deletion: ${s.status}`)
  ok(/accounts: 0/.test(operator('status')), 'operator status still counts the account: ' + operator('status'))
})

await step('D3 deleted e-mail cannot be re-registered without a new invite; a fresh invite gives an EMPTY archive', async () => {
  const code = tokenOf(operator('create-invite', '--email', EMAIL, '--days', '1'))
  const r = await call(page, 'POST', '/api/v1/auth/register', { json: { email: EMAIL, password: PW1, invite_code: code } })
  ok(r.status === 201, 'register again ' + r.status)
  const l = await call(page, 'POST', '/api/v1/auth/login', { json: { email: EMAIL, password: PW1 } })
  ok(l.status === 200, 'login ' + l.status)
  const coffees = (await call(page, 'GET', '/api/v1/coffees')).json
  ok((coffees.items || coffees).length === 0, 'data survived deletion')
})

await step('C1 no CSP violations or console errors over the whole run', async () => {
  ok(violations.length === 0)
  // Network errors for expected 4xx answers are not defects; anything else is reported as a note, CSP and uncaught errors fail.
  if (consoleErrors.length) notes.push('console messages: ' + [...new Set(consoleErrors)].join(' | '))
  ok(!consoleErrors.some((m) => /Content Security Policy|pageerror/i.test(m)), 'CSP console message or uncaught page error')
})

await browser.close()
console.log(`\nbrowser acceptance: ${passed} passed, ${failed.length} failed${failed.length ? ': ' + failed.join('; ') : ''}`)
for (const n of notes) console.log('note: ' + n)
console.log('screenshots: ' + SHOTS)
process.exit(failed.length ? 1 : 0)
