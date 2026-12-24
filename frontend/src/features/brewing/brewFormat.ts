// Brewing display/parse helpers. Exact: integer mg, whole °C, integer seconds; no floats.
import type { Basis, Category, Method, Objective, ObjectiveResult, Session, Step, StepKind } from '../../api/brewing'
import { formatGrams } from '../../lib/format'

export const METHOD_LABELS: Record<Method, string> = {
  pour_over: 'Pour-over', immersion: 'Immersion', aeropress: 'AeroPress',
  espresso: 'Espresso', cold_brew: 'Cold brew', other: 'Other',
}
export const CATEGORY_LABELS: Record<Category, string> = {
  brewer: 'Brewer', grinder: 'Grinder', filter: 'Filter', scale: 'Scale', kettle: 'Kettle', other: 'Other',
}
export const STEP_LABELS: Record<StepKind, string> = {
  bloom: 'Bloom', pour: 'Pour', stir: 'Stir', swirl: 'Swirl', wait: 'Wait', press: 'Press', drawdown: 'Drawdown', other: 'Step',
}
export const OBJECTIVE_LABELS: Record<Objective, string> = {
  sweetness: 'More sweetness', clarity: 'More clarity', floral: 'Floral expression', acidity: 'Brighter acidity',
  body: 'Fuller body', less_bitterness: 'Less bitterness', less_astringency: 'Less astringency',
  tasting_note: 'A roaster tasting note', custom: 'Custom objective',
}
export const BASIS_LABELS: Record<Basis, string> = {
  general_guidance: 'General guidance',
  coffee_information: 'From this coffee’s record',
  your_preference: 'Your preference',
  personal_history: 'Your previous brews',
  hypothesis: 'Hypothesis to test',
}
export const RESULT_LABELS: Record<ObjectiveResult, string> = { yes: 'Achieved', partly: 'Partly', no: 'Not achieved' }
export const SENSORY = ['aroma', 'sweetness', 'acidity', 'body', 'clarity', 'bitterness', 'astringency'] as const
export type SensoryKey = (typeof SENSORY)[number]
export const INTENSITY_WORDS = ['not perceived', 'faint', 'light', 'moderate', 'strong', 'very strong']

export function objectiveLabel(objective: Objective | null, text: string | null): string | null {
  if (!objective) return null
  if (objective === 'tasting_note') return `Tasting note: ${text ?? ''}`
  if (objective === 'custom') return text
  return OBJECTIVE_LABELS[objective]
}

/** 185 → "3:05"; 57600 → "16 h 0 min". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  if (seconds >= 3600) {
    const h = Math.floor(seconds / 3600)
    const m = Math.floor((seconds % 3600) / 60)
    return `${h} h ${m} min`
  }
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

const CLOCK = /^\s*(?:(\d{1,2}):)?(\d{1,3}):(\d{2})\s*$/
const PLAIN = /^\s*(\d{1,6})\s*$/

/** "3:05" | "1:00:00" | "185" (seconds) → seconds; null when unparseable. */
export function parseDuration(input: string): number | null {
  const plain = PLAIN.exec(input)
  if (plain) return Number(plain[1])
  const clock = CLOCK.exec(input)
  if (!clock) return null
  const [, h, m, s] = clock
  if (Number(s) > 59) return null
  if (h !== undefined && Number(m) > 59) return null
  return Number(h ?? 0) * 3600 + Number(m) * 60 + Number(s)
}

/** Whole degrees Celsius 0–100, or null. */
export function parseTemp(input: string): number | null {
  if (!/^\s*\d{1,3}\s*$/.test(input)) return null
  const v = Number(input)
  return v >= 0 && v <= 100 ? v : null
}

/** Same rule as the backend: water/dose rounded half-up to one decimal, integer arithmetic. */
export function ratioText(doseMg: number | null | undefined, waterMg: number | null | undefined): string | null {
  if (!doseMg || !waterMg) return null
  const tenths = Math.floor((waterMg * 20 + doseMg) / (2 * doseMg))
  return `1:${Math.floor(tenths / 10)}.${tenths % 10}`
}

export function durationInput(seconds: number | null | undefined): string {
  return seconds === null || seconds === undefined ? '' : formatDuration(seconds).includes('h') ? String(seconds) : formatDuration(seconds)
}

/** Same wording as the server's changed_variables (experiments.VARIABLE_LABELS). */
export const VARIABLE_LABELS: Record<string, string> = {
  dose_mg: 'dose', water_mg: 'water', water_temp_c: 'temperature', grind_setting: 'grind setting', target_time_s: 'target time',
  brewer_id: 'brewer', grinder_id: 'grinder', filter_id: 'filter', water_note: 'water', steps: 'pouring steps',
}

/** The recipe's name; a manual brew is told apart by its coffee and number. */
export function ticketName(s: Session): string {
  return s.recipe_name ?? `${s.coffee_name} · manual brew #${s.id}`
}

/**
 * Values for the brew ticket line. Saved actual values come first; a draft fills the gaps from
 * the plan and marks those. A missing value is left out. 0 °C is real; a zero weight or time is not.
 */
export function ticketParams(s: Session): { label: string; value: string; planned: boolean }[] {
  const draft = s.status === 'draft'
  const pick = <T,>(actual: T | null, plan: T | null) =>
    actual === null && draft ? { v: plan, planned: true } : { v: actual, planned: false }
  const weight = (mg: number) => (mg ? formatGrams(mg) : null)
  const item = <T,>(label: string, { v, planned }: { v: T | null; planned: boolean }, format: (v: T) => string | null) => {
    const value = v === null ? null : format(v)
    return value ? [{ label, value, planned }] : []
  }
  // A planned ratio describes only the planned weights.
  const planRatio = s.dose_mg === null && s.water_mg === null ? s.planned_ratio : null
  return [
    ...item('Dose', pick(s.dose_mg, s.planned_dose_mg), weight),
    ...item('Water', pick(s.water_mg, s.planned_water_mg), weight),
    ...item('Ratio', pick(s.ratio, planRatio), (r) => r),
    ...item('Temperature', pick(s.water_temp_c, s.planned_temp_c), (c) => `${c} °C`),
    ...item('Time', pick(s.brew_time_s, s.planned_time_s), (sec) => (sec ? stepClock(sec) : null)),
  ]
}

/** A step offset to the second: "3:05", or "1:00:59" from one hour. */
export function stepClock(seconds: number): string {
  if (seconds < 3600) return formatDuration(seconds)
  const two = (n: number) => String(n).padStart(2, '0')
  return `${Math.floor(seconds / 3600)}:${two(Math.floor((seconds % 3600) / 60))}:${two(seconds % 60)}`
}

/** Only steps with a recorded start time can be placed on a timeline; recorded order is kept. */
export function timedSteps<T extends Step>(steps: T[]): (T & { start_s: number })[] {
  return steps.filter((s): s is T & { start_s: number } => s.start_s !== null)
}
