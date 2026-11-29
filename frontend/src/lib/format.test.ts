import { describe, expect, it } from 'vitest'
import { formatDate, formatDelta, formatGrams, formatMoney, mgToGramsInput, parseGramsToMg, parseSignedGramsToMg, priceProblem } from './format'
import { freshnessSummary, restState } from './freshness'

describe('weights are exact integer milligrams', () => {
  it('parses gram input without floating point error', () => {
    expect(parseGramsToMg('18')).toBe(18_000)
    expect(parseGramsToMg('18.5')).toBe(18_500)
    expect(parseGramsToMg('0.1')).toBe(100)
    expect(parseGramsToMg('250.001')).toBe(250_001)
    expect(parseGramsToMg('0.3')! + parseGramsToMg('0.6')!).toBe(900) // 0.3 + 0.6 !== 0.9 in floats
  })
  it('rejects ambiguous or over-precise input', () => {
    for (const bad of ['', 'abc', '1.2345', '-5', '1e3', '1,000', '16,25', '12 g']) expect(parseGramsToMg(bad)).toBeNull()
    expect(parseSignedGramsToMg('-12.5')).toBe(-12_500)
    expect(parseSignedGramsToMg('+3')).toBe(3_000)
  })
  it('formats grams and signed deltas', () => {
    expect(formatGrams(250_000)).toBe('250 g')
    expect(formatGrams(212_350)).toBe('212.35 g')
    expect(formatGrams(1_250_000)).toBe('1,250 g')
    expect(formatGrams(1)).toBe('0.001 g')
    expect(formatDelta(-18_000)).toBe('−18 g')
    expect(formatDelta(250_000)).toBe('+250 g')
    expect(mgToGramsInput(1_250_500)).toBe('1250.5')
  })
})

describe('money keeps the original currency and precision', () => {
  it('formats the exact decimal string', () => {
    expect(formatMoney('150000.00', 'IDR')).toBe('IDR 150,000.00')
    expect(formatMoney('1800', 'JPY')).toBe('JPY 1,800')
    expect(formatMoney('4.250', 'KWD')).toBe('KWD 4.250')
    expect(formatMoney(null, null)).toBeNull()
  })
  it('mirrors the backend exponent rule', () => {
    expect(priceProblem('18.5', 'USD')).toBeNull()
    expect(priceProblem('18.505', 'USD')).toMatch(/at most 2/)
    expect(priceProblem('1000.00', 'JPY')).toMatch(/no decimal/)
    expect(priceProblem('$18', 'USD')).not.toBeNull()
    expect(priceProblem('18', 'XYZ')).not.toBeNull()
  })
})

describe('dates and freshness', () => {
  it('formats calendar dates without timezone shifts', () => {
    expect(formatDate('2026-01-01')).toBe('1 Jan 2026')
    expect(formatDate(null)).toBe('—')
  })
  it('describes resting as a preference, never expiry', () => {
    const resting = { days_since_roast: 5, effective_rest_days: 14, rest_source: 'coffee' as const, ready_from: '2026-11-20', rest_period_reached: false }
    expect(restState(resting)).toBe('resting')
    expect(freshnessSummary(resting, '2026-11-06').detail).toContain('your 14-day preference')
    const unknown = { days_since_roast: null, effective_rest_days: 14, rest_source: 'coffee' as const, ready_from: null, rest_period_reached: null }
    expect(freshnessSummary(unknown, null).label).toBe('Freshness unknown')
    const ready = { ...resting, days_since_roast: 30, rest_period_reached: true }
    const text = JSON.stringify(freshnessSummary(ready, '2026-10-01')).toLowerCase()
    expect(text).not.toMatch(/expired|stale|peak/)
  })
})
