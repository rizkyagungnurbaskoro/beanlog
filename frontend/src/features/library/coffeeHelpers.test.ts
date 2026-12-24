import { describe, expect, it } from 'vitest'
import { LOW_STOCK_FRACTION, stockFraction } from './coffeeHelpers'

describe('stockFraction', () => {
  it('returns null when purchased weight is missing or not positive', () => {
    expect(stockFraction({ remaining_weight_mg: 100 })).toBeNull()
    expect(stockFraction({ remaining_weight_mg: 100, purchased_weight_mg: 0 })).toBeNull()
    expect(stockFraction({ remaining_weight_mg: 100, purchased_weight_mg: -1 })).toBeNull()
  })

  it('returns the remaining weight as a fraction of purchased weight', () => {
    expect(stockFraction({ remaining_weight_mg: 50_000, purchased_weight_mg: 100_000 })).toBe(0.5)
  })

  it('returns zero for an empty bag', () => {
    expect(stockFraction({ remaining_weight_mg: 0, purchased_weight_mg: 100_000 })).toBe(0)
  })

  it('clamps the fraction to the range from zero to one', () => {
    expect(stockFraction({ remaining_weight_mg: 150_000, purchased_weight_mg: 100_000 })).toBe(1)
    expect(stockFraction({ remaining_weight_mg: -1, purchased_weight_mg: 100_000 })).toBe(0)
  })

  it('uses one quarter as the low-stock boundary', () => {
    const fraction = stockFraction({ remaining_weight_mg: 25_000, purchased_weight_mg: 100_000 })
    expect(LOW_STOCK_FRACTION).toBe(0.25)
    expect(fraction).toBe(LOW_STOCK_FRACTION)
    expect(fraction).toBeLessThanOrEqual(LOW_STOCK_FRACTION)
  })
})
