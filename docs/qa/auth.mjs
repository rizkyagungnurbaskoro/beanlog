// Shared sign-in for the browser acceptance suites (Phase 7A). Fictional accounts only.
//
// Credentials come from ACCEPT_EMAIL / ACCEPT_PASSWORD, or from the preview account file
// that `app.devtools.preview seed` writes (ACCEPT_CREDENTIALS=<data dir>/preview-account.txt).
// Node-side API calls use a mobile bearer session; browser contexts sign in through the
// real login endpoint so they hold the HttpOnly cookies exactly as a person would.
import fs from 'node:fs'

export const CSRF = { 'X-BeanLog-CSRF': '1' }

export function credentials() {
  if (process.env.ACCEPT_EMAIL && process.env.ACCEPT_PASSWORD) return { email: process.env.ACCEPT_EMAIL, password: process.env.ACCEPT_PASSWORD }
  const file = process.env.ACCEPT_CREDENTIALS
  if (!file) throw new Error('set ACCEPT_CREDENTIALS (preview-account.txt) or ACCEPT_EMAIL and ACCEPT_PASSWORD')
  const text = fs.readFileSync(file, 'utf8')
  const field = (k) => text.match(new RegExp(`^${k}: (.+)$`, 'm'))?.[1]
  return { email: field('email'), password: field('password') }
}

/** Make every Node `fetch` to API carry a bearer token for `who` (default: the preview account). */
export async function authorizeNodeFetch(API, who = credentials()) {
  const raw = globalThis.fetch
  const r = await raw(API + '/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...CSRF },
    body: JSON.stringify({ ...who, client: 'mobile', device_label: 'acceptance script' }),
  })
  if (!r.ok) throw new Error(`acceptance sign-in failed: ${r.status}`)
  const { access_token } = await r.json()
  globalThis.fetch = (url, init = {}) =>
    String(url).startsWith(API)
      ? raw(url, { ...init, headers: { ...(init.headers ?? {}), Authorization: `Bearer ${access_token}` } })
      : raw(url, init)
  return access_token
}

/** Sign a browser context in through the SPA's own origin (cookies land on that origin). */
export async function signInContext(ctx, BASE, who = credentials()) {
  const r = await ctx.request.post(BASE + '/api/v1/auth/login', { headers: CSRF, data: { ...who, client: 'web' } })
  if (!r.ok()) throw new Error(`browser sign-in failed: ${r.status()}`)
  return r.json()
}
