import { describe, expect, it } from 'vitest'
import { cssRules, declared } from './cssRules.testutil'
import { CHART, clock, pourLabels, pourPath, recipeLine, stepLine } from './pour'

const points = (path: { points: string }) => path.points.split(' ').map((p) => p.split(',').map(Number))

describe('pour chart', () => {
  const step = (kind: 'bloom' | 'pour', start_s: number, water_target_mg: number, instruction: string | null = null) =>
    ({ kind, start_s, water_target_mg, instruction })
  const steps = [step('bloom', 0, 45_000, 'Wet all the grounds'), step('pour', 45, 150_000), step('pour', 75, 250_000)]

  it('labels the pour chart and writes each step with spaces', () => {
    const labels = pourLabels(steps, 180, 250_000, 180)
    expect(labels.weights.map((w) => w.text).sort()).toEqual(['150 g', '250 g', '45 g bloom'])
    expect(labels.times.map((t) => t.text)).toEqual(['0:00', '0:45', '1:15', '3:00'])
    expect(stepLine(steps[0])).toBe('0:00 Bloom to 45 g. Wet all the grounds')
    expect(stepLine(steps[1])).toBe('0:45 Pour to 150 g')
  })

  it('keeps the seconds of times past an hour', () => {
    expect([45, 3645, 3695].map(clock)).toEqual(['0:45', '1:00:45', '1:01:35'])
    const long = { kind: 'pour' as const, start_s: 3645, water_target_mg: 250_000, instruction: null }
    expect(stepLine(long)).toBe('1:00:45 Pour to 250 g')
    // Too close to share a row on a phone, so the pour time drops to the second one.
    expect(pourLabels([long], 3695, 250_000, 3695).times.map((t) => [t.text, t.row])).toEqual([['1:00:45', 1], ['1:01:35', 0]])
  })

  it('finishes the chart at the saved time, and claims no finish without one', () => {
    expect(pourPath(steps, 90)?.end).toBe(90)
    expect(pourLabels(steps, 90, 250_000, 90).times.at(-1)).toMatchObject({ text: '1:30', left: 100 })
    const path = pourPath(steps, null)!
    expect(pourLabels(steps, path.end, path.top, null).times.map((t) => t.text)).toEqual(['0:00', '0:45', '1:15'])
  })

  it.each([
    [[step('pour', 120, 150_000), step('pour', 152, 155_000)], 200],
    [[step('bloom', 0, 45_000), step('pour', 5, 50_000), step('pour', 10, 60_000)], 180],
    [[step('pour', 0, 250_000), step('pour', 130, 255_000), step('pour', 170, 260_000)], 180],
    [[step('bloom', 0, 45_000), step('pour', 30, 100_000), step('pour', 60, 160_000), step('pour', 90, 200_000)], 180],
  ])('never places two labels over each other (%#)', (pours, end) => {
    const labels = pourLabels(pours, end, pours.at(-1)!.water_target_mg, end)
    for (const width of [CHART.width, 358, 1116]) {
      const box = (l: { left: number; text: string; end: boolean }) => {
        const size = l.text.length * CHART.char + CHART.pad
        const x = (l.left / 100) * width - (l.end ? size : 0)
        return { from: x, to: x + size }
      }
      for (const [row, stacked] of [[labels.weights, true], [labels.times, false]] as const) {
        row.forEach((a, i) => {
          expect(box(a).from).toBeGreaterThanOrEqual(0)
          expect(box(a).to).toBeLessThanOrEqual(width)
          for (const b of row.slice(i + 1)) {
            const sameLine = !stacked ? (a as typeof labels.times[number]).row === (b as typeof labels.times[number]).row : (Math.abs((a as typeof labels.weights[number]).bottom - (b as typeof labels.weights[number]).bottom) / 100) * CHART.height < CHART.line
            if (sameLine) expect(box(a).to <= box(b).from || box(b).to <= box(a).from).toBe(true)
          }
        })
      }
    }
    expect(labels.weights[0].text).toContain(`${pours.at(-1)!.water_target_mg / 1000} g`)
  })

  it('writes the brewing parameters and draws the pours in time order', () => {
    const version = { dose_mg: 15_000, water_mg: 250_000, water_temp_c: 94, grind_setting: '21 clicks' }
    expect(recipeLine(version)).toBe('15 g coffee, 250 g water at 94 °C, 21 clicks')
    expect(recipeLine({ ...version, water_temp_c: null, grind_setting: '21' })).toBe('15 g coffee, 250 g water, grind 21')
    const step = (start_s: number | null, water_target_mg: number | null) => ({ kind: 'pour' as const, start_s, water_target_mg, instruction: null })
    expect(pourPath([step(45, 150_000), step(0, 45_000), step(null, 200_000)], 180)).toEqual({
      end: 180,
      finish: 180,
      top: 200_000,
      approximate: true,
      points: '0,200000 0,200000 15,155000 45,155000 60,50000 60,50000 75,0 180,0 180,200000',
    })
    expect(pourPath([step(null, null)], 180)).toBeNull()
  })

  it('never finishes before a saved step, a wait included', () => {
    const wait = { kind: 'wait' as const, start_s: 135, water_target_mg: null, instruction: null }
    const late = [step('bloom', 0, 45_000), step('pour', 105, 250_000), wait]
    expect(pourPath(late, 90)).toMatchObject({ end: 135, finish: 135 })
    expect(pourPath(late, 130)).toMatchObject({ end: 135, finish: 135 })
    expect(pourPath(late, 135)).toMatchObject({ end: 135, finish: 135 })
    expect(pourPath(late, null)).toMatchObject({ end: 165, finish: null })
  })

  it('ends chart and finish together after the last pour when the saved target is before it', () => {
    for (const target of [90, 105]) {
      const late = [step('bloom', 0, 45_000), step('pour', 105, 250_000)]
      const path = pourPath(late, target)!
      expect(path).toMatchObject({ end: 120, finish: 120 })
      const [from, to] = points(path).slice(-4, -2)
      expect(to[0]).toBeGreaterThan(from[0])
      expect(pourLabels(late, path.end, path.top, path.finish).times.at(-1)).toMatchObject({ text: '2:00', left: 100 })
    }
    expect(pourPath(steps, 180)).toMatchObject({ end: 180, finish: 180 })
    expect(pourPath(steps, null)!.finish).toBeNull()
  })

  it.each([
    ['one, after a pour at 1:45', [105], 1, 120],
    ['two, after a pour at 0:00', [], 2, 28],
  ])('keeps a saved target that estimated pours would overrun: %s', (_, later: number[], untimed, target) => {
    const pour = (start_s: number | null, water_target_mg: number) => ({ kind: 'pour' as const, start_s, water_target_mg, instruction: null })
    const saved = [0, ...later]
    const steps = [
      ...saved.map((at, i) => pour(at, (i + 1) * 50_000)),
      ...Array.from({ length: untimed }, (_, i) => pour(null, (saved.length + i + 1) * 50_000)),
    ]
    const path = pourPath(steps, target)!
    expect(path).toMatchObject({ end: target, finish: target, approximate: true })
    // Every pour still rises over some time, in order, between the last saved start and the finish.
    const xs = points(path).map((p) => p[0])
    expect(xs).toEqual([...xs].sort((a, b) => a - b))
    for (let i = 1; i < xs.length - 2; i += 2) expect(xs[i + 1]).toBeGreaterThan(xs[i])
    const labels = pourLabels(steps, path.end, path.top, path.finish)
    expect(labels.times.at(-1)).toMatchObject({ text: clock(target), left: 100 })
    const final = labels.weights.find((w) => w.text === `${steps.length * 50} g`)!
    expect(final.left).toBeGreaterThan((saved.at(-1)! / target) * 100)
    expect(final.left).toBeLessThan(100)
  })

  it('draws a pour with no saved time up to the same final water as the list', () => {
    const untimed = [step('bloom', 0, 45_000), { kind: 'pour' as const, start_s: null, water_target_mg: 250_000, instruction: null }]
    const path = pourPath(untimed, 180)!
    expect(path).toMatchObject({ top: 250_000, approximate: true })
    expect(points(path).at(-2)).toEqual([180, 0])
    const labels = pourLabels(untimed, path.end, path.top, 180)
    expect(labels.weights.map((w) => w.text)).toContain('250 g')
    expect(labels.times.map((t) => t.text)).toEqual(['0:00', '3:00'])
    expect(stepLine(untimed[1])).toBe('Pour to 250 g')
  })

  it('leaves the step list alone when every pour is untimed, whatever else is timed', () => {
    const water = (kind: 'bloom' | 'pour', water_target_mg: number) => ({ kind, start_s: null, water_target_mg, instruction: null })
    const wait = { kind: 'wait' as const, start_s: 45, water_target_mg: null, instruction: null }
    expect(pourPath([water('bloom', 45_000), wait, water('pour', 250_000)], 180)).toBeNull()
    expect(pourPath([water('pour', 250_000)], 180)).toBeNull()
  })

  it('places an untimed pour after a timed wait that precedes it', () => {
    const at = (kind: 'bloom' | 'wait' | 'pour', start_s: number | null, water_target_mg: number | null) => ({ kind, start_s, water_target_mg, instruction: null })
    const steps = [at('bloom', 0, 45_000), at('wait', 45, null), at('pour', null, 250_000)]
    const path = pourPath(steps, 180)!
    // Flat at 45 g until after the wait, then up to 250 g.
    expect(path.points).toBe('0,250000 0,250000 15,205000 60,205000 75,0 180,0 180,250000')
  })

  it('finishes an untimed pour before the timed wait that follows it', () => {
    const at = (kind: 'bloom' | 'wait' | 'pour', start_s: number | null, water_target_mg: number | null) => ({ kind, start_s, water_target_mg, instruction: null })
    const steps = [at('bloom', 0, 45_000), at('pour', null, 150_000), at('wait', 10, null), at('pour', 45, 250_000)]
    // Rises from 0:05 and is at 150 g by 0:10, where the wait begins.
    expect(pourPath(steps, 180)!.points).toContain(' 5,205000 10,100000 45,100000 ')
  })

  it('sizes the chart in rem, so labels do not close up at larger text sizes', async () => {
    const rules = await cssRules('shelf.css')
    const rem = (px: number) => `${px / 16}rem;`
    expect(declared(rules, '.pour__plot')).toContain(`min-width: ${rem(CHART.width)}`)
    expect(declared(rules, '.pour__plot')).toContain(`height: ${rem(CHART.height)}`)
    for (const label of ['.pour__weight', '.pour__time']) expect(declared(rules, label)).toContain(`line-height: ${rem(CHART.line)}`)
    expect(declared(rules, '.pour')).toContain('overflow-x: auto;')
  })
})
