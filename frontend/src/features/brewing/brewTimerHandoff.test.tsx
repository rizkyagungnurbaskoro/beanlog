/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Session, StepRead } from '../../api/brewing'
import { BrewTimer } from './BrewTimer'

const step = (position: number, kind: StepRead['kind'], start_s: number | null, grams: number | null, instruction: string): StepRead => ({
  position, kind, start_s, water_target_mg: grams === null ? null : grams * 1000, instruction,
})
const session = {
  id: 1, coffee_name: 'Guji Hambela', recipe_name: 'Daily V60', method: 'pour_over',
  steps: [
    step(1, 'bloom', 0, 45, 'Wet all the grounds'),
    step(2, 'pour', 45, 150, 'Slow spiral'),
    step(3, 'pour', 75, 250, 'Straight into the centre'),
    step(4, 'drawdown', 120, null, 'Swirl gently and wait'),
  ],
  planned_dose_mg: 15_000, planned_water_mg: 250_000, planned_temp_c: 94,
  planned_grind_setting: '21 clicks', planned_time_s: 180, planned_ratio: '1:16.7',
  dose_mg: null, water_mg: null, water_temp_c: null, grind_setting: null, brew_time_s: null, ratio: null,
} as unknown as Session
const noop = () => {}
const render = (changes: Partial<Session> = {}, seconds = 52) => renderToStaticMarkup(
  <MemoryRouter>
    <BrewTimer session={{ ...session, ...changes }} seconds={seconds} running onStart={noop} onPause={noop} onReset={noop} onUse={noop} />
  </MemoryRouter>,
)
const html = render()
const untimedHtml = render({ steps: [step(1, 'bloom', null, 45, 'Wet all the grounds'), step(2, 'pour', null, 150, 'Slow spiral')] }, 30)
const crowdedHtml = render({ steps: [step(1, 'bloom', 0, 45, ''), step(2, 'wait', 5, null, ''), step(3, 'pour', 10, 150, '')] }, 10)
const manualHtml = render({ steps: [] }, 200)
const css = readFileSync(new URL('./brewing.css', import.meta.url), 'utf8')

describe('brewTimerHandoff', () => {
  it('matches the running timer composition and keeps every action', () => {
    expect(html).toContain('role="timer"')
    expect(css).toContain('.brew-stage .timer__clock { font-size: min(var(--text-timer)')
    expect(html).toContain('>0:52</p>')
    expect(html).toContain('<span class="brew-stage__action">Pour to</span>')
    expect(html).toContain('>150 g</p>')

    // Saved targets are cumulative: 45 g, then 150 g, then 250 g. At 0:52 the
    // pour from 45 to 150 g is 7/15 complete: 94 g, not another 150 g added on.
    expect(html).toContain('viewBox="0 0 180 250000"')
    expect(html).toContain('class="brew-pour__plan" points="0,250000 0,250000 15,205000 45,205000 60,100000 75,100000 90,0 180,0 180,250000"')
    expect(html).toContain('class="brew-pour__marker"')
    expect(html).toContain('>94 g by now</span>')
    expect(html).toContain('aria-label="Pour schedule as text"')
    expect(html).toContain('At 0:52, 94 g cumulative water.')
    expect(html).toContain('0:00 Bloom to 45 g. Wet all the grounds')
    expect(html).toContain('1:15 Pour to 250 g. Straight into the centre')
    expect(html).toMatch(/class="brew-pour__time[^"]*brew-pour__time--detail[^"]*">2:00<\/span>/)

    expect(untimedHtml).toContain('viewBox="0 0 180 150000"')
    expect(untimedHtml).toContain('aria-label="Pour schedule as text"')
    expect(untimedHtml).toContain('Untimed Bloom to 45 g. Wet all the grounds')
    expect(untimedHtml).toContain('Untimed Pour to 150 g. Slow spiral')
    expect(untimedHtml).toContain('<span class="brew-stage__action">Bloom to</span>')
    expect(untimedHtml).toContain('>150 g estimated</span>')
    expect(untimedHtml).not.toContain('150 g by now')
    expect(untimedHtml).toContain('At 0:30, approximately 150 g cumulative water on the estimated schedule.')
    expect(untimedHtml).toContain('class="brew-pour__approximate"')
    expect(untimedHtml).toContain('Approximate schedule: untimed pours do not advance the target or confirm grams.')
    expect(untimedHtml).not.toContain('>0:15</span>')
    expect(crowdedHtml).toMatch(/class="brew-pour__time brew-pour__time--low[^"]*">0:10<\/span>/)
    expect(manualHtml).not.toContain('class="brew-pour"')
    expect(manualHtml).toContain('Planned 3:00, 0:20 over')
    expect(css).toContain('.brew-stage__meta { display: flex;')
    expect(css).toContain('.brew-stage__main:has(.brew-pour) .brew-stage__time { display: none; }')

    expect(css).toMatch(/\.brew-stage \{[^}]*border-radius: 0;/)
    expect(css).toMatch(/\.brew-stage \{[^}]*box-shadow: 0 0 0 100vmax var\(--color-hero\);/)
    const actions = /<div class="brew-stage__buttons">([\s\S]*?)<\/div>/.exec(html)?.[1]
    expect(actions).toContain('Pause')
    expect(actions).toContain('Start over')
    expect(actions).not.toContain('Use as brew time')
    expect(html).toContain('class="brew-stage__use link"')
    expect(html).toContain('>Use as brew time</button>')

    const order = ['>Close</a>', 'role="timer"', 'class="brew-stage__pour"', 'class="brew-pour"', 'class="brew-now__next"', 'class="brew-stage__buttons"']
    const positions = order.map((marker) => html.indexOf(marker))
    expect(positions.every((position) => position >= 0)).toBe(true)
    expect(positions).toEqual([...positions].sort((a, b) => a - b))
    expect(html).toContain('1:15')
    expect(html).toContain('Next step: ')
    expect(html).toContain('href="#actual-h"')
    expect(css).toMatch(/@media \(max-width: 859px\) \{[\s\S]*?\.brew-stage__steps, \.save-brew__timer > \.step-timeline, \.brew-pour__time--detail \{ display: none; \}/)
    expect(css).not.toMatch(/\.brew-now\s*\{[^}]*position:\s*fixed/)
    expect(css).not.toContain('padding-bottom: calc(30vh')
  })
})
