import { describe, expect, it } from 'vitest'
import { contextOptions, entryHref, entryName, hasProfile, normalizeNote } from './sensoryFormat'

describe('sensory format helpers', () => {
  it('normalises descriptor whitespace', () => {
    expect(normalizeNote('  peach   tea ')).toBe('peach tea')
    expect(normalizeNote('\tjasmine\n')).toBe('jasmine')
  })

  it('names entries honestly', () => {
    expect(entryName({ coffee: { id: 1, name: 'Kii' }, coffee_label: 'bar kenya', identity_hidden: false })).toBe('Kii')
    expect(entryName({ coffee: null, coffee_label: 'bar kenya', identity_hidden: false })).toBe('bar kenya')
    expect(entryName({ coffee: null, coffee_label: null, identity_hidden: false })).toBe('Unidentified coffee')
    expect(entryName({ coffee: { id: 1, name: 'Kii' }, coffee_label: 'x', identity_hidden: true })).toBe('Hidden sample')
  })

  it('links brew reviews to the Brewing Lab and tastings to the journal', () => {
    expect(entryHref({ source: 'brew', id: 4 })).toBe('/lab/brews/4')
    expect(entryHref({ source: 'tasting', id: 4 })).toBe('/journal/tastings/4')
  })

  it('treats zero as assessed and null as missing', () => {
    expect(hasProfile({ aroma: null, balance: null })).toBe(false)
    expect(hasProfile({ aroma: 0 })).toBe(true)
  })

  it('keeps cupping out of the plain tasting contexts', () => {
    expect(contextOptions()).not.toContain('cupping')
    expect(contextOptions(true)).toContain('cupping')
  })
})

describe('entryHref (Phase 7C history)', () => {
  it('sends brew history to its provenance page, never to a tasting', () => {
    expect(entryHref({ source: 'observation', id: 4, detail: '4:6 Method · Brew Bench history' })).toBe('/lab/imported')
    expect(entryHref({ source: 'observation', id: 5, detail: 'Brew · mobile, stock not deducted' })).toBe('/lab/mobile')
    expect(entryHref({ source: 'brew', id: 6 })).toBe('/lab/brews/6')
    expect(entryHref({ source: 'tasting', id: 7 })).toBe('/journal/tastings/7')
  })
})
