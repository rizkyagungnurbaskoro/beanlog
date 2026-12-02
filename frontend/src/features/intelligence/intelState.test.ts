import { describe, expect, it } from 'vitest'
import { mean1, rangeFor } from './intelState'

describe('rangeFor', () => {
  it('is open for all time', () => expect(rangeFor('all', '', '', '2026-06-30')).toEqual({}))
  it('counts the last 30 days inclusively of today', () => {
    expect(rangeFor('30', '', '', '2026-06-30')).toEqual({ date_from: '2026-06-01', date_to: '2026-06-30' })
  })
  it('crosses month and year boundaries on local calendar days', () => {
    expect(rangeFor('90', '', '', '2026-01-15')).toEqual({ date_from: '2025-10-18', date_to: '2026-01-15' })
  })
  it('starts this year on 1 January', () => expect(rangeFor('year', '', '', '2026-06-30').date_from).toBe('2026-01-01'))
  it('passes a custom range through and leaves empty ends open', () => {
    expect(rangeFor('custom', '2026-02-01', '', '2026-06-30')).toEqual({ date_from: '2026-02-01', date_to: undefined })
  })
})

describe('mean1', () => {
  it('shows missing as a dash, never zero', () => expect(mean1(null)).toBe('—'))
  it('keeps a real zero', () => expect(mean1(0)).toBe('0.0'))
})
