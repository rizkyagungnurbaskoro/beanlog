import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// node has no localStorage or Web Locks; the module falls back to an in-tab promise.
const store = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, v),
})

const { request, ApiError } = await import('../api/client')
const { onAuthNotice } = await import('./session')
const { deviceLabel } = await import('../api/auth')

type Call = { url: string; method: string; headers: Record<string, string> }
let calls: Call[] = []

function server(handler: (call: Call, n: number) => [number, unknown?]) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call = { url, method: init.method ?? 'GET', headers: (init.headers ?? {}) as Record<string, string> }
      calls.push(call)
      const [status, body] = handler(call, calls.length)
      return new Response(body === undefined ? null : JSON.stringify(body), { status })
    }),
  )
}

const expired = [401, { detail: 'expired', code: 'access_expired' }] as [number, unknown]
const invalid = [401, { detail: 'signed out', code: 'session_invalid' }] as [number, unknown]

beforeEach(() => {
  calls = []
  store.clear()
})
afterEach(() => store.clear())

describe('session-aware requests', () => {
  it('sends the CSRF header on every request', async () => {
    server(() => [200, { ok: true }])
    await request('/api/v1/roasters', { method: 'POST', body: {} })
    expect(calls[0].headers['X-BeanLog-CSRF']).toBe('1')
  })

  it('refreshes once and retries after an expired access token', async () => {
    let refreshed = false
    server((c) => {
      if (c.url.endsWith('/auth/refresh')) {
        refreshed = true
        return [200, {}]
      }
      return refreshed ? [200, { items: [] }] : expired
    })
    await expect(request('/api/v1/coffees')).resolves.toEqual({ items: [] })
    expect(calls.map((c) => c.url)).toEqual(['/api/v1/coffees', '/api/v1/auth/refresh', '/api/v1/coffees'])
  })

  it('shares one refresh among concurrent requests', async () => {
    let refreshed = false
    server((c) => {
      if (c.url.endsWith('/auth/refresh')) {
        refreshed = true
        return [200, {}]
      }
      return refreshed ? [200, {}] : expired
    })
    await Promise.all([request('/api/v1/a'), request('/api/v1/b'), request('/api/v1/c')])
    expect(calls.filter((c) => c.url.endsWith('/refresh'))).toHaveLength(1)
  })

  it('announces sign-out when the session is gone or the refresh fails', async () => {
    const notices: string[] = []
    const off = onAuthNotice((n) => notices.push(n.type))
    server(() => invalid)
    await expect(request('/api/v1/coffees')).rejects.toBeInstanceOf(ApiError)
    server((c) => (c.url.endsWith('/refresh') ? invalid : expired))
    const e = (await request('/api/v1/coffees').catch((x) => x)) as InstanceType<typeof ApiError>
    expect(e.kind).toBe('unauthorized')
    expect(notices).toEqual(['signed-out', 'signed-out'])
    off()
  })

  it('never refreshes for wrong credentials and never retries twice', async () => {
    server(() => [401, { detail: 'The email or password is incorrect.', code: 'invalid_credentials' }])
    await expect(request('/api/v1/auth/login', { method: 'POST', body: {} })).rejects.toThrow('incorrect')
    expect(calls).toHaveLength(1)
    calls = []
    server((c) => (c.url.endsWith('/refresh') ? [200, {}] : expired))
    await expect(request('/api/v1/coffees')).rejects.toBeInstanceOf(ApiError)
    expect(calls.map((c) => c.url)).toEqual(['/api/v1/coffees', '/api/v1/auth/refresh', '/api/v1/coffees'])
  })

  it('never retries a request after the identity changed mid-flight', async () => {
    const { announce } = await import('./session')
    server((c) => {
      if (c.url.endsWith('/auth/refresh')) {
        announce({ type: 'signed-in', account: 'someone-else' }) // another tab signed in meanwhile
        return [200, {}]
      }
      return expired
    })
    await expect(request('/api/v1/roasters', { method: 'POST', body: { name: 'x' } })).rejects.toBeInstanceOf(ApiError)
    expect(calls.map((c) => c.url)).toEqual(['/api/v1/roasters', '/api/v1/auth/refresh'])
  })

  it('classifies 403 and 429', async () => {
    server(() => [403, { detail: 'no', code: 'csrf_header_missing' }])
    expect(((await request('/api/v1/x').catch((x) => x)) as InstanceType<typeof ApiError>).kind).toBe('forbidden')
    server(() => [429, { detail: 'slow down', code: 'too_many_attempts' }])
    expect(((await request('/api/v1/x').catch((x) => x)) as InstanceType<typeof ApiError>).kind).toBe('rate_limited')
  })
})

describe('device label', () => {
  it('is coarse and contains no version or identifier', () => {
    const mac = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'
    expect(deviceLabel(mac)).toBe('Safari on macOS')
    expect(deviceLabel('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36')).toBe('Chrome on Android')
  })
})
