// What the running brew shows: which step is current, what to pour to, how wide the clock is.
import type { Step } from '../../api/brewing'
import { formatGrams } from '../../lib/format'
import { STEP_LABELS, stepClock } from './brewFormat'

/** The last step whose start time has passed; -1 before the brew has begun or before the
    first step is due. An untimed first step is current as soon as the clock runs, at 0:00 too. */
export function currentStep(steps: Step[], seconds: number, running = false): number {
  let current = -1
  steps.forEach((s, i) => { if (s.start_s !== null && s.start_s <= seconds) current = i })
  if (current === -1 && (running || seconds > 0) && steps[0]?.start_s === null) current = 0
  return current
}

/** Only a bloom or a pour adds water; other steps just state the water already in. */
const pours = (step: Step) => step.kind === 'pour' || step.kind === 'bloom'

export function stepTitle(step: Step): string {
  const name = STEP_LABELS[step.kind]
  if (step.water_target_mg === null) return name
  return `${name}${pours(step) ? ' to' : ', water at'} ${formatGrams(step.water_target_mg)}`
}

/** The large callout: the shown step's water, else its name. Without steps, the planned water. */
export function pourCallout(step: Step | undefined, plannedWaterMg: number | null, seconds: number): { lead: string; grams: string | null } | null {
  if (step) {
    // Not due yet: say when, so nothing reads as an instruction to act now.
    if (step.start_s !== null && step.start_s > seconds) {
      const now = pourCallout({ ...step, start_s: null }, plannedWaterMg, seconds)!
      return { ...now, lead: `At ${stepClock(step.start_s)}, ${now.lead.toLowerCase()}` }
    }
    const name = STEP_LABELS[step.kind]
    if (step.water_target_mg === null) return { lead: name, grams: null }
    return { lead: pours(step) ? `${name} to` : `${name}, water at`, grams: formatGrams(step.water_target_mg) }
  }
  return plannedWaterMg === null ? null : { lead: 'Water', grams: formatGrams(plannedWaterMg) }
}

/* Advance widths of Archivo bold with tabular digits, in em, rounded up. */
const EM_80: Record<string, number> = { ':': 0.28, ' ': 0.16, ',': 0.26, '.': 0.26, g: 0.5 }
const EM_62: Record<string, number> = { ':': 0.23, ' ': 0.13, ',': 0.21, '.': 0.21, g: 0.39 }

/** Width of a figure in em at 80% or 62% font width, so it can be sized to fit. It depends
    only on the shape of the text, so ticking never resizes it. */
export function figureEm(text: string, width: 80 | 62 = 80): number {
  const [table, digit] = width === 80 ? [EM_80, 0.51] : [EM_62, 0.43]
  return Number([...text].reduce((em, c) => em + (table[c] ?? digit), 0).toFixed(2))
}

/** Puts the pinned line back at its top when it first shows a new step. Ticks within a step
    leave the reader's scroll alone, and the box itself stays, so keyboard focus is kept. */
export function startAtTop(box: { scrollTop: number; dataset: Record<string, string | undefined> } | null, step: number) {
  if (!box || box.dataset.step === String(step)) return
  box.dataset.step = String(step)
  box.scrollTop = 0
}
