import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, request } from './client'

const reply = (status: number, body?: unknown) =>
  vi.stubGlobal('fetch', vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status })))

afterEach(() => vi.unstubAllGlobals())

async function failure(): Promise<ApiError> {
  try {
    await request('/api/v1/bags/1/consumption', { method: 'POST', body: {} })
  } catch (e) {
    return e as ApiError
  }
  throw new Error('expected a failure')
}

describe('error classification for safe retries', () => {
  it('treats a body-less 5xx from the dev proxy as an unknown outcome (retry with the same key)', async () => {
    reply(500)
    const e = await failure()
    expect(e.kind).toBe('network')
    expect(e.retryable).toBe(true)
  })
  it('treats 502/504 as unknown outcome and 503 database_busy as retryable', async () => {
    reply(504)
    expect((await failure()).retryable).toBe(true)
    reply(503, { detail: 'The database is busy; retry shortly.', code: 'database_busy' })
    const busy = await failure()
    expect(busy.kind).toBe('busy')
    expect(busy.retryable).toBe(true)
  })
  it('does not offer a retry for a BeanLog 500, a validation error or a conflict', async () => {
    reply(500, { detail: 'Internal error', code: 'app_error' })
    expect((await failure()).retryable).toBe(false)
    reply(422, { detail: 'Validation failed', code: 'validation_error', errors: [{ in: 'body', field: 'weight_mg', code: 'x', message: 'Too much' }] })
    const v = await failure()
    expect(v.retryable).toBe(false)
    expect(v.fieldMessage('weight_mg')).toBe('Too much')
    reply(409, { detail: 'Closed', code: 'bag_closed' })
    expect((await failure()).kind).toBe('conflict')
  })
  it('reports an unreachable server as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    expect((await failure()).kind).toBe('network')
  })
})

describe('messages shown to people', () => {
  it('never shows the server detail of a 5xx', async () => {
    reply(500, { detail: 'Traceback: sqlite3.OperationalError', code: 'app_error' })
    expect((await failure()).message).toBe('The server could not complete the request.')
  })
  it('keeps the detail of a 4xx, which is written for the user', async () => {
    reply(409, { detail: 'This bag is closed.', code: 'bag_closed' })
    expect((await failure()).message).toBe('This bag is closed.')
  })
})
