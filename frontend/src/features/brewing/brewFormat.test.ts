import { describe, expect, it } from 'vitest'
import type { Session, Step } from '../../api/brewing'
import { durationInput, formatDuration, objectiveLabel, parseDuration, parseTemp, ratioText, stepClock, ticketName, ticketParams, timedSteps } from './brewFormat'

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

describe('ticket parameters', () => {
  const session = (patch: Partial<Session>) => ({
    status: 'completed', dose_mg: null, water_mg: null, ratio: null, water_temp_c: null, brew_time_s: null,
    planned_dose_mg: null, planned_water_mg: null, planned_ratio: null, planned_temp_c: null, planned_time_s: null,
    ...patch,
  }) as Session
  const labels = (s: Session) => ticketParams(s).map((p) => p.label)

  it('leaves out missing values and zero weights or times, without falling back to the plan', () => {
    expect(ticketParams(session({ planned_dose_mg: 15_000 }))).toEqual([])
    expect(labels(session({ dose_mg: 15_000, water_mg: 0, brew_time_s: 0 }))).toEqual(['Dose'])
  })
  it('lists the actual values in order and keeps 0 °C', () => {
    const s = session({ dose_mg: 15_000, water_mg: 250_000, ratio: '1:16.7', water_temp_c: 0, brew_time_s: 185 })
    expect(labels(s)).toEqual(['Dose', 'Water', 'Ratio', 'Temperature', 'Time'])
    expect(ticketParams(s).slice(2).map((p) => p.value)).toEqual(['1:16.7', '0 °C', '3:05'])
  })
  it('keeps seconds in a time of an hour or more', () => {
    const time = (brew_time_s: number) => ticketParams(session({ brew_time_s }))[0].value
    expect([time(3600), time(3659)]).toEqual(['1:00:00', '1:00:59'])
  })
  it('shows saved actual values on a draft with no plan', () => {
    const s = session({ status: 'draft', dose_mg: 15_000, brew_time_s: 200 })
    expect(ticketParams(s).map((p) => [p.label, p.planned])).toEqual([['Dose', false], ['Time', false]])
  })
  it('fills a draft\'s gaps from the plan, marks them and drops a ratio that no longer applies', () => {
    const plan = { status: 'draft', planned_water_mg: 250_000, planned_ratio: '1:16.7', planned_time_s: 180 } as const
    expect(labels(session(plan))).toEqual(['Water', 'Ratio', 'Time'])
    const s = session({ ...plan, dose_mg: 18_000 })
    expect(ticketParams(s).map((p) => [p.label, p.planned])).toEqual([['Dose', false], ['Water', true], ['Time', true]])
  })
})

describe('ticket name', () => {
  it('uses the recipe name, else the coffee and brew number', () => {
    const s = { id: 7, coffee_name: 'Guji', recipe_name: null } as Session
    expect(ticketName(s)).toBe('Guji · manual brew #7')
    expect(ticketName({ ...s, recipe_name: 'Morning V60' })).toBe('Morning V60')
  })
})

describe('step clock', () => {
  it('keeps seconds past one hour', () => {
    expect(stepClock(185)).toBe('3:05')
    expect(stepClock(3600)).toBe('1:00:00')
    expect(stepClock(3659)).toBe('1:00:59')
    expect(stepClock(172_800)).toBe('48:00:00')
  })
})

describe('timeline steps', () => {
  it('keeps only steps with recorded seconds, including zero, in order', () => {
    const step = (start_s: number | null): Step => ({ kind: 'pour', start_s, water_target_mg: null, instruction: null })
    expect(timedSteps([step(0), step(null), step(45)]).map((s) => s.start_s)).toEqual([0, 45])
    expect(timedSteps([step(null)])).toEqual([])
  })
})
