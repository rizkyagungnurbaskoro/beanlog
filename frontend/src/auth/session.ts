// Browser session plumbing (ADR-10). Tokens live only in HttpOnly cookies the page
// cannot read; this module never sees them. It coordinates three things:
//  - one refresh at a time, across every tab (Web Locks; an in-tab promise as fallback),
//  - cross-tab sign-in/sign-out notices (BroadcastChannel; no credentials in messages),
//  - a local "signed out" signal the AuthProvider turns into the sign-in screen.

export const CSRF_HEADER = { 'X-BeanLog-CSRF': '1' } as const
const AUTH = '/api/v1/auth'
const LAST_REFRESH = 'beanlog.lastRefreshAt' // a timestamp, not a credential

export type AuthNotice = { type: 'signed-in'; account: string } | { type: 'signed-out' }

type Listener = (notice: AuthNotice, local: boolean) => void
const listeners = new Set<Listener>()

// Bumped on every sign-in or sign-out seen by this tab. A request started under one
// identity is never retried under another (the shared cookie may already belong to a
// different account after another tab signed in).
let epoch = 0
export const identityEpoch = (): number => epoch
const channel: BroadcastChannel | null = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('beanlog-auth')
channel?.addEventListener('message', (event: MessageEvent<AuthNotice>) => {
  epoch++
  for (const l of listeners) l(event.data, false)
})

export function onAuthNotice(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Tell this tab's listeners and every other tab. */
export function announce(notice: AuthNotice): void {
  epoch++
  for (const l of listeners) l(notice, true)
  channel?.postMessage(notice)
}

let inflight: Promise<boolean> | null = null

async function refreshOnce(): Promise<boolean> {
  // Another tab may have refreshed while we waited for the lock: the shared cookie is
  // then already fresh, and a second rotation would only waste a token.
  const last = Number(localStorage.getItem(LAST_REFRESH) ?? 0)
  if (Date.now() - last < 5_000) return true
  let response: Response
  try {
    response = await fetch(`${AUTH}/refresh`, { method: 'POST', headers: { ...CSRF_HEADER, Accept: 'application/json' }, credentials: 'same-origin' })
  } catch {
    return false // offline: keep the session, the next request will try again
  }
  await response.text().catch(() => '') // drain the body so the connection is released
  if (response.ok) {
    localStorage.setItem(LAST_REFRESH, String(Date.now()))
    return true
  }
  if (response.status === 401) announce({ type: 'signed-out' })
  return false
}

/** Exchange the refresh cookie for a new access cookie; concurrent callers share one attempt. */
export function refreshSession(): Promise<boolean> {
  if (!inflight) {
    const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined
    const run = locks ? locks.request('beanlog-auth-refresh', refreshOnce) : refreshOnce()
    inflight = run.finally(() => {
      inflight = null
    })
  }
  return inflight
}

/** Access tokens last 15 minutes. Refreshing every 12 keeps <img> loads (which cannot
 *  retry) working; tabs that are hidden skip it and recover reactively. */
export function startProactiveRefresh(intervalMs = 12 * 60_000): () => void {
  const tick = () => {
    const last = Number(localStorage.getItem(LAST_REFRESH) ?? 0)
    if (document.visibilityState === 'visible' && Date.now() - last > intervalMs - 30_000) void refreshSession()
  }
  const timer = window.setInterval(tick, 60_000)
  const onVisible = () => tick()
  document.addEventListener('visibilitychange', onVisible)
  return () => {
    window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisible)
  }
}

export function markRefreshed(): void {
  localStorage.setItem(LAST_REFRESH, String(Date.now()))
}

// True while the user is deliberately ending the session (sign out, account deletion), so the
// sign-in screen can tell that apart from a session that expired or was revoked elsewhere.
let leaving = false
export const setLeaving = (value: boolean): void => {
  leaving = value
}
export const isLeaving = (): boolean => leaving
