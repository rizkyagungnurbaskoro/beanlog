import { describe, expect, it } from 'vitest'
import { bagHeight, bagSize } from './bagHeight'

describe('bagHeight', () => {
  it('draws a 250 g bag with 98.8 g left 130 px tall', () => {
    expect(bagHeight(bagSize(250_000).height, 98_800, 250_000)).toBe(130)
  })
  it('runs from 24% when empty to the full height', () => {
    expect(bagHeight(100, 0, 250_000)).toBe(24)
    expect(bagHeight(100, 250_000, 250_000)).toBe(100)
  })
  it('holds more than 100% and less than nothing to the ends', () => {
    expect(bagHeight(100, 300_000, 250_000)).toBe(100)
    expect(bagHeight(100, -5_000, 250_000)).toBe(24)
  })
  it.each([0, -1, NaN, null, undefined])('draws full when the purchased weight is %s', (bought) => {
    expect(bagHeight(100, 50_000, bought)).toBe(100)
  })
  it.each([NaN, null, undefined])('treats %s left as empty', (left) => {
    expect(bagHeight(100, left, 250_000)).toBe(24)
  })
})

describe('bagSize', () => {
  it.each([
    [100, 160, 80], [200, 215, 96], [250, 240, 102], [340, 255, 106], [500, 300, 114], [1000, 370, 120],
  ])('%s g is %s by %s', (grams, height, width) => {
    expect(bagSize(grams * 1000)).toEqual({ height, width })
  })
  it('interpolates between sizes and clamps outside them', () => {
    expect(bagSize(150_000)).toEqual({ height: 188, width: 88 })
    expect(bagSize(50_000)).toEqual(bagSize(100_000))
    expect(bagSize(2_000_000)).toEqual(bagSize(1_000_000))
  })
  it('uses the 250 g size when the weight is zero or missing', () => {
    expect(bagSize(0)).toEqual(bagSize(250_000))
    expect(bagSize(undefined)).toEqual(bagSize(250_000))
  })
})
