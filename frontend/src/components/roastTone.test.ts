import { describe, expect, it } from 'vitest'
import { roastTone } from './roastTone'

describe('roastTone', () => {
  it.each([
    ['light', '--roast-light'],
    ['medium-light', '--roast-medium-light'],
    ['medium', '--roast-medium'],
    ['medium-dark', '--roast-medium-dark'],
    ['dark', '--roast-dark'],
  ])('maps %s to its roast field token', (roastLevel, token) => {
    expect(roastTone(roastLevel)).toBe(token)
  })

  it.each([
    ['LIGHT', '--roast-light'],
    [' Medium-Light ', '--roast-medium-light'],
    ['medium light', '--roast-medium-light'],
    ['MEDIUM - LIGHT', '--roast-medium-light'],
    ['Medium--Dark', '--roast-medium-dark'],
    ['medium dark', '--roast-medium-dark'],
    ['DARK', '--roast-dark'],
  ])('accepts case, space, and hyphen variants: %s', (roastLevel, token) => {
    expect(roastTone(roastLevel)).toBe(token)
  })

  it.each(['', '   ', 'omni', 'medium_dark', 'extra-dark'])('returns null for unknown roast %s', (roastLevel) => {
    expect(roastTone(roastLevel)).toBeNull()
  })

  it('returns null for missing roast data', () => {
    expect(roastTone(null)).toBeNull()
    expect(roastTone(undefined)).toBeNull()
  })
})
