import { describe, expect, it } from 'vitest'
import { newIdempotencyKey, OperationKey } from './idempotency'

describe('idempotency keys', () => {
  it('are valid for the backend header (8–64 chars of [A-Za-z0-9_-])', () => {
    const key = newIdempotencyKey()
    expect(key).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(newIdempotencyKey()).not.toBe(key)
  })

  it('reuses one key for every retry of the same logical operation', () => {
    let n = 0
    const op = new OperationKey(() => `key-${++n}-aaaaaaaa`)
    const first = op.current()
    expect(op.current()).toBe(first) // e.g. retry after a network error or 503
    expect(op.current()).toBe(first)
    expect(op.pending).toBe(true)
  })

  it('issues a new key after success, so a distinct operation is never replayed', () => {
    let n = 0
    const op = new OperationKey(() => `key-${++n}-aaaaaaaa`)
    const first = op.current()
    op.complete()
    expect(op.pending).toBe(false)
    expect(op.current()).not.toBe(first)
  })

  it('issues a new key after the user abandons the operation', () => {
    let n = 0
    const op = new OperationKey(() => `key-${++n}-aaaaaaaa`)
    const first = op.current()
    op.abandon()
    expect(op.current()).not.toBe(first)
  })
})
