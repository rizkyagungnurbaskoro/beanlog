import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { cssRules, declared } from './cssRules.testutil'
import { pourLabels } from './pour'
import { PourSchedule } from './PourSchedule'

function render(instruction: string, steps?: object[], target = 180): string {
  const client = new QueryClient()
  client.setQueryData(['recipe-version', 1], {
    dose_mg: 15_000,
    water_mg: 250_000,
    water_temp_c: 94,
    grind_setting: '21 clicks',
    target_time_s: target,
    steps: steps ?? [
      { position: 0, kind: 'bloom', start_s: 0, water_target_mg: 45_000, instruction },
      { position: 1, kind: 'pour', start_s: 45, water_target_mg: 250_000, instruction: null },
    ],
  })
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <PourSchedule versionId={1} label="Morning" />
    </QueryClientProvider>,
  )
}

const rows = (html: string) => [...html.matchAll(/<li>(.*?)<\/li>/g)].map(([, row]) => row.replace(/<[^>]*>/g, ''))

describe('PourSchedule', () => {
  it('writes a step row with its time, name, target and instruction spaced apart', () => {
    expect(rows(render('Wet all the grounds'))).toEqual(['0:00 Bloom to 45 g. Wet all the grounds', '0:45 Pour to 250 g'])
  })

  it('labels weights and times on the chart', () => {
    const chart = render('').match(/<div class="pour" .*?<\/svg>.*?<\/div><\/div>/)?.[0] ?? ''
    // Reachable by keyboard so it can be scrolled; only the drawing is hidden from screen readers.
    expect(chart).toContain('<div class="pour" role="group" aria-label="Pour chart" tabindex="0"><div class="pour__plot" aria-hidden="true">')
    for (const label of ['45 g bloom', '250 g', '0:00', '0:45', '3:00']) expect(chart).toContain(`>${label}</span>`)
  })

  it('gives the chart and the finish line the same end when the target precedes the last pour', () => {
    const html = render('', [
      { position: 0, kind: 'bloom', start_s: 0, water_target_mg: 45_000, instruction: null },
      { position: 1, kind: 'pour', start_s: 105, water_target_mg: 250_000, instruction: null },
    ], 90)
    expect(html).toContain('>2:00</span>')
    expect(html).toContain('Finish at 2:00.')
    expect(html).not.toContain('1:30')
  })

  it.each([
    ['with a chart', 105],
    ['without one', null],
  ])('finishes no earlier than a saved wait, %s', (_, pourAt) => {
    const html = render('', [
      { position: 0, kind: 'pour', start_s: pourAt, water_target_mg: 250_000, instruction: null },
      { position: 1, kind: 'wait', start_s: 135, water_target_mg: null, instruction: null },
    ], 90)
    expect(html).toContain('Finish at 2:15.')
    expect(html.includes('class="pour"')).toBe(pourAt !== null)
  })

  it('keeps the seconds past an hour in the chart, the step list and the finish', () => {
    const html = render('', [{ position: 0, kind: 'pour', start_s: 3645, water_target_mg: 250_000, instruction: null }], 3695)
    expect(rows(html)).toEqual(['1:00:45 Pour to 250 g'])
    expect(html).toContain('>1:01:35</span>')
    expect(html).toMatch(/class="pour__time pour__time--end pour__time--low"[^>]*>1:00:45<\/span>/)
    expect(html).toContain('Finish at 1:01:35.')
    expect(html).not.toContain('1 h')
  })

  it('keys two pours that start together apart, without a key warning', () => {
    const steps = [
      { kind: 'bloom' as const, start_s: 0, water_target_mg: 45_000, instruction: null },
      { kind: 'pour' as const, start_s: 0, water_target_mg: 250_000, instruction: null },
    ]
    const keys = pourLabels(steps, 180, 250_000, 180).weights.map((w) => w.key)
    expect(keys).toHaveLength(2)
    expect(new Set(keys).size).toBe(2)
    const warn = vi.spyOn(console, 'error')
    render('', steps.map((s, position) => ({ ...s, position })))
    expect(warn).not.toHaveBeenCalled()
    warn.mockRestore()
  })

  it('wraps a 200-character instruction instead of widening the page', async () => {
    const long = 'a'.repeat(200)
    expect(rows(render(long))[0]).toBe(`0:00 Bloom to 45 g. ${long}`)
    const rules = await cssRules('shelf.css')
    for (const selector of ['.pour-steps', '.pour-steps li']) expect(declared(rules, selector)).toContain('min-width: 0;')
    expect(declared(rules, '.pour-steps li')).toContain('overflow-wrap: anywhere;')
  })
})
