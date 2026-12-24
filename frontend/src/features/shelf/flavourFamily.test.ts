import { describe, expect, it } from 'vitest'
import { flavourFamily } from './flavourFamily'

describe('flavourFamily', () => {
  it.each([
    ['jasmine', 'floral'], ['mandarin', 'citrus'], ['red apple', 'orchard'], ['apricot', 'orchard'],
    ['strawberry', 'berry'], ['blackcurrant', 'berry'], ['red grape', 'berry'], ['Cherries', 'berry'],
    ['raisin', 'dried'], ['dried mango', 'dried'], ['brown sugar', 'sugar'], ['chocolate', 'cocoa'],
    ['hazelnuts', 'cocoa'], ['cedar', 'spice'], ['orange blossom', 'floral'], ['passion fruit', 'orchard'], ['Passion-fruit', 'orchard'], ['stone fruit', 'orchard'], ['  Dark Chocolate ', 'cocoa'],
  ])('%s is %s', (note, family) => {
    expect(flavourFamily(note)).toBe(family)
  })
  it.each(['', '   ', null, undefined])('has no family for an empty note (%j)', (note) => {
    expect(flavourFamily(note)).toBe('none')
  })
  it.each(['umami', 'juicy', 'pineapplesque', 'constructor', '🍓'])('has no family for the unknown note %s', (note) => {
    expect(flavourFamily(note)).toBe('none')
  })
})
