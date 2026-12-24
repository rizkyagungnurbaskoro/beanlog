/// <reference types="node" />
// Vitest empties imported CSS, so the style checks read the file.
import { readFileSync } from 'node:fs'
import { createElement, isValidElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Session, StepRead } from '../../api/brewing'
import type { Freshness } from '../../api/types'
import { BagRest, BrewTimer, DraftMeta } from './BrewTimer'
import { StepTimeline } from './parts'
import { currentStep, figureEm, pourCallout, stepTitle } from './timerSteps'

const step = (position: number, kind: StepRead['kind'], start_s: number | null, grams: number | null, instruction: string): StepRead => ({
  position, kind, start_s, water_target_mg: grams === null ? null : grams * 1000, instruction,
})
const steps = [
  step(1, 'bloom', 0, 45, 'Wet all the grounds'),
  step(2, 'pour', 45, 150, 'Slow spiral'),
  step(3, 'drawdown', 120, null, 'Swirl gently and wait'),
]
const session = {
  id: 1, coffee_name: 'Guji Hambela', recipe_name: 'Daily V60', method: 'pour_over', steps,
  status: 'draft', dose_mg: null, water_mg: null, water_temp_c: null, grind_setting: null, brew_time_s: null,
  ratio: null, planned_ratio: '1:16.7', planned_dose_mg: 15000, planned_water_mg: 250000, planned_temp_c: 94, planned_grind_setting: '21', planned_time_s: 180,
} as unknown as Session

const css = readFileSync(new URL('./brewing.css', import.meta.url), 'utf8')
const shared = readFileSync(new URL('../../styles/components.css', import.meta.url), 'utf8')
const noop = () => {}
const render = (seconds: number, running = true, changes: Partial<Session> = {}) => renderToStaticMarkup(createElement(BrewTimer, {
  session: { ...session, ...changes }, seconds, running, onStart: noop, onPause: noop, onReset: noop, onUse: noop,
}))
const clockText = (html: string) => /role="timer"[^>]*>([^<]*)</.exec(html)?.[1]
const currentText = (html: string) => /<li class="is-current" aria-current="step">(.*?)<\/li>/.exec(html)?.[1]

describe('BrewTimer', () => {
  it('shows elapsed time as minutes and two-digit seconds', () => {
    expect(clockText(render(0, false))).toBe('0:00')
    expect(clockText(render(52))).toBe('0:52')
    expect(clockText(render(605))).toBe('10:05')
  })

  it('shows the current step and its pour target', () => {
    const html = render(52)
    expect(currentText(html)).toContain('Pour to 150 g')
    expect(currentText(html)).toContain('Slow spiral')
    expect(html).toContain('>150 g</p>')
    expect(html).toContain('Now: step 2, Pour to 150 g. Slow spiral')
    expect(html).toContain('Planned 3:00, 2:08 to go')
  })

  it('moves on at each start time and marks nothing before the start', () => {
    expect(currentStep(steps, 0)).toBe(0)
    expect(currentStep(steps, 44)).toBe(0)
    expect(currentStep(steps, 45)).toBe(1)
    expect(currentText(render(121))).toContain('Drawdown')
  })

  it('names a step that has no water target instead of showing an old one', () => {
    expect(pourCallout(steps[2], 250000, 120)).toEqual({ lead: 'Drawdown', grams: null })
    expect(pourCallout(undefined, 250000, 0)).toEqual({ lead: 'Water', grams: '250 g' })
    expect(pourCallout(undefined, null, 0)).toBeNull()
  })

  it('does not call for a pour before the first step is due', () => {
    const later = { steps: [step(1, 'pour', 10, 50, '')] }
    for (const seconds of [0, 9]) {
      const html = render(seconds, seconds > 0, later)
      expect(html).toContain('<span class="brew-stage__action">At 0:10, pour to</span>')
      expect(currentText(html)).toBeUndefined()
      expect(html).not.toContain('brew-now')
      expect(html).not.toContain('Now: step')
    }
    expect(render(10, true, later)).toContain('<span class="brew-stage__action">Pour to</span>')
    expect(currentStep([step(1, 'pour', null, 50, '')], 1)).toBe(0)
  })

  it('shows the whole pinned instruction, wraps long text and keeps form controls tap sized', () => {
    expect(css).not.toMatch(/\.brew-now[^{]*\{[^}]*(ellipsis|nowrap)/)
    expect(css).toMatch(/\.brew-now \{[^}]*max-height: 30vh;\s*overflow-y: auto/)
    expect(css).toMatch(/\.brew-stage \{[^}]*overflow-wrap: anywhere/)
    expect(css).toMatch(/\.brew-stage p \{[^}]*min-width: 0/)
    expect(css).toContain('.brew-workspace > form :is(.btn, .input, .select) { min-height: var(--tap); }')
  })

  it('keeps every step on the page, to the second past an hour', () => {
    const html = render(3700, true, { steps: [...steps, step(4, 'wait', 3645, null, '')] })
    expect(html.match(/brew-stage__at/g)).toHaveLength(4)
    expect(html).toContain('1:00:45')
    expect(clockText(html)).toBe('1:01:40')
  })

  it('labels a bloom as a bloom in the large callout', () => {
    expect(render(10)).toContain('<span class="brew-stage__action">Bloom to</span>')
    expect(render(10)).not.toContain('Pour to</span>')
    expect(render(52)).toContain('<span class="brew-stage__action">Pour to</span>')
  })

  it('pins the current step for phones once the brew has started', () => {
    expect(render(0, false)).not.toContain('brew-now')
    // Running at 0:00 with a step due at once: its instruction is pinned already.
    expect(render(0, true)).toContain('<strong>Bloom to 45 g</strong><span>Wet all the grounds</span>')
    const html = render(52)
    expect(html).toContain('<div class="brew-now" role="region" aria-label="Current step" tabindex="0">')
    expect(html).toContain('<strong>Pour to 150 g</strong><span>Slow spiral</span>')
  })

  it('pins an untimed opening step as soon as the clock runs', () => {
    const untimed = { steps: [step(1, 'pour', null, 50, 'Start in the middle')] }
    expect(render(0, false, untimed)).not.toContain('brew-now')
    const html = render(0, true, untimed)
    expect(html).toContain('<strong>Pour to 50 g</strong><span>Start in the middle</span>')
    expect(currentText(html)).toContain('Pour to 50 g')
  })

  it('does not tell the brewer to pour during a stir or a wait', () => {
    const stir = step(3, 'stir', 90, 150, '')
    expect(pourCallout(stir, null, 90)).toEqual({ lead: 'Stir, water at', grams: '150 g' })
    expect(stepTitle(stir)).toBe('Stir, water at 150 g')
    const wait = step(4, 'wait', 100, 150, '')
    expect(pourCallout(wait, null, 100)).toEqual({ lead: 'Wait, water at', grams: '150 g' })
    expect(stepTitle(wait)).toBe('Wait, water at 150 g')
    expect(render(10, true, { steps: [] })).not.toContain('Pour')
    expect(stepTitle(steps[0])).toBe('Bloom to 45 g')
  })

  it('shows saved actual values over the plan, with the ratio', () => {
    expect(render(0, false)).toContain('<dt>Ratio</dt><dd>1:16.7<span> planned</span></dd>')
    const saved = render(0, false, { dose_mg: 16000, water_mg: 260000, ratio: '1:16.3' })
    expect(saved).toContain('<dt>Water</dt><dd>260 g</dd>')
    expect(saved).toContain('<dt>Dose</dt><dd>16 g</dd>')
    expect(saved).toContain('<dt>Ratio</dt><dd>1:16.3</dd>')
  })

  it('fits the clock at full size where the digits allow', () => {
    // 326 px is the readout on a 390 px phone; 540 px the narrowest two-column desktop one.
    expect(figureEm('1:11')).toBe(figureEm('0:52'))
    expect(figureEm('0:52') * 164).toBeLessThanOrEqual(326)
    expect(figureEm('10:00', 62) * 164).toBeLessThanOrEqual(326)
    expect(figureEm('10:00') * 232).toBeLessThanOrEqual(540)
    expect(render(600)).toContain('timer__clock timer__clock--long')
    expect(render(599)).not.toContain('timer__clock--long')
  })

  it('keeps the step timeline exact past one hour', () => {
    const html = renderToStaticMarkup(createElement(StepTimeline, { steps: [step(1, 'wait', 3645, null, '')] }))
    expect(html).toContain('>1:00:45</span>')
    expect(html).toContain('At 1:00:45, Wait')
    expect(html).not.toContain('1 h')
  })

  it('sizes a very large pour amount to fit a 390 px readout', () => {
    // Archivo sets "1,234.567 g" 4.688 em wide; the estimate must not be smaller.
    const em = figureEm('1,234.567 g')
    expect(em).toBeGreaterThanOrEqual(4.688)
    expect(Math.min(72, 326 / em) * 4.688).toBeLessThanOrEqual(326)
    expect(render(10, true, { steps: [step(1, 'pour', 0, 1234.567, '')] })).toContain(`style="--em:${em}">1,234.567 g</p>`)
    expect(css).toContain('.brew-stage__grams { font-size: min(var(--text-figure-lg), calc(100cqi / var(--em)));')
  })

  it('leaves the observations box taller than a tap target', () => {
    expect(shared).toMatch(/\.textarea \{\s*min-height: 96px;/)
    expect(css).not.toMatch(/textarea[^{}]*\{[^}]*min-height/)
  })

  it('lets a long unbroken custom objective wrap inside the timer surface', () => {
    const long = 'x'.repeat(200)
    const draft = { ...session, brewed_at: '2026-12-24T08:00:00Z', objective: 'custom', objective_text: long } as Session
    const html = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(BrewTimer, {
      session: draft, seconds: 0, running: false, onStart: noop, onPause: noop, onReset: noop, onUse: noop,
      children: createElement(DraftMeta, { s: draft }),
    })))
    // The objective sits in a paragraph of the surface's header, so these rules reach it.
    expect(html).toMatch(new RegExp(`<div class="brew-stage__meta">(<p>(?:(?!</p>).)*</p>)*<p>Aiming for [^<]*${long}`))
    expect(css).toMatch(/\.brew-stage \{[^}]*overflow-wrap: anywhere/)
    expect(css).toMatch(/\.brew-stage p \{[^}]*min-width: 0; max-width: 100%/)
    expect(css).toMatch(/\.brew-stage__head \{[^}]*min-width: 0/)
    expect(css).toContain('.brew-stage__head > * { min-width: 0; max-width: 100%; }')
    expect(css).not.toMatch(/\.brew-stage__meta[^{}]*\{[^}]*nowrap/)
  })

  it('shows the bag rest state without middle dots', () => {
    const rest = (rest_period_reached: boolean | null, effective_rest_days: number | null) => renderToStaticMarkup(createElement(BagRest, {
      freshness: { rest_period_reached, effective_rest_days, days_since_roast: 12, ready_from: null } as Freshness, roastDate: '2026-12-12',
    }))
    expect(rest(true, 7)).toContain('Day 12 since roast, your 7-day preference')
    expect(rest(null, null)).toContain('Day 12 since roast, set rest days to track readiness')
    expect(rest(true, 7) + rest(null, null)).not.toContain('·')
  })

  it('starts each new step at the top of the pinned readout, and keeps the scroll within one', () => {
    type Box = { scrollTop: number; dataset: Record<string, string | undefined> }
    type Pinned = { className?: string; ref?: (box: Box) => void; children?: ReactNode }
    const find = (node: ReactNode): Pinned | undefined => {
      if (Array.isArray(node)) return node.map(find).find(Boolean)
      if (!isValidElement<Pinned>(node)) return undefined
      return node.props.className === 'brew-now' ? node.props : find(node.props.children)
    }
    // BrewTimer has no hooks, so it can be called to reach the ref React would run.
    const box: Box = { scrollTop: 0, dataset: {} }
    const show = (seconds: number) =>
      find(BrewTimer({ session, seconds, running: true, onStart: noop, onPause: noop, onReset: noop, onUse: noop }))!.ref!(box)
    show(10)
    box.scrollTop = 120
    show(11)
    expect(box.scrollTop).toBe(120)
    show(45)
    expect(box.scrollTop).toBe(0)
  })
})
