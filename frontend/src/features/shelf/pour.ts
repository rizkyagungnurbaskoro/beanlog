import type { Step, Version } from '../../api/brewing'
import { formatGrams } from '../../lib/format'
import { STEP_LABELS } from '../brewing/brewFormat'

/** A brew time with its seconds, past the hour too: "0:45", "1:00:45". */
export function clock(seconds: number): string {
  const total = Math.round(seconds)
  const two = (n: number) => String(n).padStart(2, '0')
  const [h, m, s] = [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60]
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`
}

/** How long a pour is drawn to take. Recipes record when a pour starts, not how long it lasts. */
const POUR_S = 15

/**
 * The pours in the order they happen, with where each is drawn. A pour with no saved start
 * time is still drawn, in its saved order: shortly after the step before it, timed waits
 * included, and ahead of the next timed step. Its place is approximate, so it gets no time
 * label. When no pour has a saved start time there is no chart, only the step list.
 * An estimate never moves a saved finishing time: see below.
 */
function scheduledPours(steps: Step[], targetS: number | null) {
  if (!steps.some((s) => s.water_target_mg !== null && s.start_s !== null)) return []
  // `stop` is when the next step saved with a later time begins: the pour is over by then.
  const pours: { at: number; stop: number | undefined; timed: boolean; kind: Step['kind']; water_target_mg: number }[] = []
  let before: number | null = null
  for (const [i, step] of steps.entries()) {
    let at = step.start_s
    if (at === null) {
      if (step.water_target_mg === null) continue
      const next = steps.slice(i + 1).find((s) => s.start_s !== null)?.start_s
      const soon: number = before === null ? 0 : before + POUR_S
      at = next === undefined || next === null ? soon : Math.min(soon, ((before ?? 0) + next) / 2)
    }
    before = Math.max(before ?? at, at)
    if (step.water_target_mg !== null) {
      const from = at
      const stop = steps.slice(i + 1).find((s) => s.start_s !== null && s.start_s > from)?.start_s ?? undefined
      pours.push({ at, stop, timed: step.start_s !== null, kind: step.kind, water_target_mg: step.water_target_mg })
    }
  }
  // A target later than every saved start is the finish, so estimates that would reach it are
  // spread evenly over the time between the last saved start and the target.
  const saved = Math.max(...steps.map((s) => s.start_s ?? 0))
  if (targetS !== null && targetS > saved) {
    const after = pours.filter((p) => !p.timed && p.at > saved)
    const gap = (targetS - saved) / (after.length + 1)
    if (gap < POUR_S) after.forEach((pour, i) => { pour.at = saved + gap * (i + 1) })
  }
  return pours.sort((a, b) => a.at - b.at)
}

/* Label sizes in px, rounded up, on the narrowest chart (a 360 px phone). Positions are
   percentages and text does not scale, so what fits here fits any wider chart. */
/* These are px at the default 16 px text size; shelf.css states the same sizes in rem. */
export const CHART = { width: 320, height: 96, line: 20, char: 8, pad: 8 }

/** Where a label sits along the chart; `end` sets it to finish at `left` rather than start there. */
function placed(left: number, text: string) {
  const width = text.length * CHART.char + CHART.pad
  const x = (left / 100) * CHART.width
  const end = x + width > CHART.width
  return { left, text, end, from: end ? x - width : x, to: end ? x : x + width }
}

/**
 * Chart labels as percentages: a weight over each pour's level and a time under its
 * start, plus the finishing time if the recipe saves one. A weight that would touch another
 * is left out; a time that would takes a second row, and is left out only if that is full
 * too. The step list under the chart has everything. The last weight and the finishing time
 * are placed first, so they are never the ones left out.
 */
export function pourLabels(steps: Step[], end: number, top: number, targetS: number | null) {
  const pours = scheduledPours(steps, targetS)
  const weights: (ReturnType<typeof placed> & { bottom: number; key: number })[] = []
  const numbered = pours.map((pour, key) => ({ ...pour, key }))
  for (const pour of [...numbered.slice(-1), ...numbered.slice(0, -1)]) {
    const kind = pour.kind === 'bloom' ? ' bloom' : ''
    const label = placed((pour.at / end) * 100, `${formatGrams(pour.water_target_mg)}${kind}`)
    const bottom = (pour.water_target_mg / top) * 100
    const clash = weights.some(
      (w) => label.from < w.to && w.from < label.to && (Math.abs(bottom - w.bottom) / 100) * CHART.height < CHART.line,
    )
    if (!clash) weights.push({ ...label, bottom, key: pour.key })
  }
  const times: (ReturnType<typeof placed> & { row: number })[] = []
  for (const at of [...(targetS === null ? [] : [targetS]), ...pours.filter((p) => p.timed).map((p) => p.at)]) {
    const label = placed((at / end) * 100, clock(at))
    if (times.some((t) => t.text === label.text)) continue
    const row = [0, 1].find((r) => !times.some((t) => t.row === r && label.from < t.to && t.from < label.to))
    if (row !== undefined) times.push({ ...label, row })
  }
  return { weights, times: times.sort((a, b) => a.left - b.left) }
}

/** One step as a sentence: "0:45 Pour to 150 g. Keep the bed level". */
export function stepLine(step: Step): string {
  const water = step.water_target_mg === null ? '' : ` to ${formatGrams(step.water_target_mg)}`
  const at = step.start_s === null ? '' : `${clock(step.start_s)} `
  const what = `${at}${STEP_LABELS[step.kind]}${water}`
  return step.instruction ? `${what}. ${step.instruction}` : what
}

/** The area under the water on the scale over time, as SVG polygon points (y grows downwards). */
export function pourPath(steps: Step[], targetS: number | null) {
  const pours = scheduledPours(steps, targetS)
  if (pours.length === 0) return null
  // The chart ends at the saved finishing time. Without one, or when a saved step starts
  // after it, or the last pour at or after it, it runs on past them, and the finish is that
  // end: the chart and the text say the same, and never a finish before a saved step.
  const last = pours[pours.length - 1].at
  const later = Math.max(last, ...steps.map((s) => s.start_s ?? 0))
  const end = targetS === null ? later + POUR_S * 2 : targetS > last && targetS >= later ? targetS : Math.max(last + POUR_S, later)
  const top = Math.max(1, ...pours.map((s) => s.water_target_mg))
  const points = [`0,${top}`]
  let level = 0
  pours.forEach((pour, i) => {
    points.push(`${pour.at},${top - level}`)
    level = pour.water_target_mg
    points.push(`${Math.min(pour.at + POUR_S, pours[i + 1]?.at ?? end, pour.stop ?? end)},${top - level}`)
  })
  points.push(`${end},${top - level}`, `${end},${top}`)
  return { end, top, finish: targetS === null ? null : end, approximate: pours.some((p) => !p.timed), points: points.join(' ') }
}

/** "15 g coffee, 250 g water at 94 °C, 21 clicks". */
export function recipeLine(v: Pick<Version, 'dose_mg' | 'water_mg' | 'water_temp_c' | 'grind_setting'>): string {
  const water = `${formatGrams(v.water_mg)} water${v.water_temp_c === null ? '' : ` at ${v.water_temp_c} °C`}`
  const grind = v.grind_setting?.trim()
  return [`${formatGrams(v.dose_mg)} coffee`, water, grind && (/^\d+(\.\d+)?$/.test(grind) ? `grind ${grind}` : grind)]
    .filter(Boolean)
    .join(', ')
}
