import { describe, expect, it } from 'vitest'
import { durationInput, formatDuration, objectiveLabel, parseDuration, parseTemp, ratioText } from './brewFormat'

describe('durations', () => {
  it('formats minutes and hours', () => {
    expect(formatDuration(185)).toBe('3:05')
    expect(formatDuration(0)).toBe('0:00')
    expect(formatDuration(57_600)).toBe('16 h 0 min')
    expect(formatDuration(null)).toBe('—')
  })
  it('parses m:ss, h:mm:ss and plain seconds', () => {
    expect(parseDuration('3:05')).toBe(185)
    expect(parseDuration('1:00:00')).toBe(3600)
    expect(parseDuration('185')).toBe(185)
    expect(parseDuration('3:75')).toBeNull()
    expect(parseDuration('3.5')).toBeNull()
    expect(parseDuration('')).toBeNull()
  })
  it('round-trips through the input format', () => {
    expect(parseDuration(durationInput(185))).toBe(185)
    expect(parseDuration(durationInput(57_600))).toBe(57_600)
  })
})

describe('temperature', () => {
  it('accepts whole degrees 0..100 only', () => {
    expect(parseTemp('93')).toBe(93)
    expect(parseTemp('101')).toBeNull()
    expect(parseTemp('92.5')).toBeNull()
  })
})

describe('ratio', () => {
  it('matches the backend integer rounding', () => {
    expect(ratioText(15_000, 250_000)).toBe('1:16.7')
    expect(ratioText(15_375, 246_000)).toBe('1:16.0')
    expect(ratioText(18_000, 36_000)).toBe('1:2.0')
    expect(ratioText(0, 1)).toBeNull()
  })
})

describe('objective labels', () => {
  it('keeps descriptor text distinct from presets', () => {
    expect(objectiveLabel('tasting_note', 'jasmine')).toBe('Tasting note: jasmine')
    expect(objectiveLabel('sweetness', null)).toBe('More sweetness')
    expect(objectiveLabel(null, null)).toBeNull()
  })
})
