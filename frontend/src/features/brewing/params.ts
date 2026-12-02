// Brewing Lab helpers shared by the pages: cache invalidation, data hooks, parameter drafts.
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { equipment as equipmentApi, type Parameters, type Step, type StepKind, type Version } from '../../api/brewing'
import { coffees } from '../../api/endpoints'
import { mgToGramsInput, parseGramsToMg } from '../../lib/format'
import { durationInput, parseDuration, parseTemp } from './brewFormat'

export function invalidateBrewing(qc: QueryClient) {
  for (const key of ['lab', 'recipes', 'recipe', 'versions', 'brews', 'brew', 'experiments', 'experiment', 'coffee-brewing', 'equipment', 'intel']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
}

export function useInvalidateBrewing() {
  const qc = useQueryClient()
  return () => invalidateBrewing(qc)
}

export function useEquipment(includeArchived = false) {
  return useQuery({
    queryKey: ['equipment', includeArchived ? 'all' : 'active'],
    queryFn: () => equipmentApi.list({ status: includeArchived ? 'all' : 'active' }),
  })
}

// --- parameter form ------------------------------------------------------------------

export interface StepDraft {
  kind: StepKind
  start: string
  water: string
  instruction: string
}

export interface ParamDraft {
  dose: string
  water: string
  temp: string
  grind: string
  time: string
  brewer: string
  grinder: string
  filter: string
  water_note: string
  notes: string
  steps: StepDraft[]
}

export type Errors = Record<string, string | undefined>

export const EMPTY_PARAMS: ParamDraft = {
  dose: '15', water: '250', temp: '93', grind: '', time: '3:00', brewer: '', grinder: '', filter: '', water_note: '', notes: '', steps: [],
}

const idStr = (v: number | null | undefined) => (v ? String(v) : '')

export function draftFromVersion(v: Pick<Version, 'dose_mg' | 'water_mg' | 'water_temp_c' | 'grind_setting' | 'target_time_s' | 'brewer_id' | 'grinder_id' | 'filter_id' | 'water_note' | 'notes'> & { steps: Step[] }): ParamDraft {
  return {
    dose: mgToGramsInput(v.dose_mg),
    water: mgToGramsInput(v.water_mg),
    temp: v.water_temp_c === null ? '' : String(v.water_temp_c),
    grind: v.grind_setting ?? '',
    time: durationInput(v.target_time_s),
    brewer: idStr(v.brewer_id),
    grinder: idStr(v.grinder_id),
    filter: idStr(v.filter_id),
    water_note: v.water_note ?? '',
    notes: v.notes ?? '',
    steps: v.steps.map((s) => ({
      kind: s.kind,
      start: durationInput(s.start_s),
      water: s.water_target_mg === null ? '' : mgToGramsInput(s.water_target_mg),
      instruction: s.instruction ?? '',
    })),
  }
}

const GRAMS = 'Enter grams, e.g. 15 or 15.5 (dot as decimal separator).'

export function validateParams(d: ParamDraft): Errors {
  const e: Errors = {}
  const dose = parseGramsToMg(d.dose)
  const water = parseGramsToMg(d.water)
  if (!d.dose.trim()) e.dose = 'Enter the coffee dose.'
  else if (dose === null || dose <= 0 || dose > 2_000_000) e.dose = GRAMS
  if (!d.water.trim()) e.water = 'Enter the water quantity.'
  else if (water === null || water <= 0 || water > 50_000_000) e.water = GRAMS
  if (d.temp.trim() && parseTemp(d.temp) === null) e.temp = 'Whole degrees from 0 to 100.'
  if (d.time.trim() && (parseDuration(d.time) ?? 0) <= 0) e.time = 'Use m:ss (3:00) or seconds.'
  d.steps.forEach((s, i) => {
    if (s.start.trim() && parseDuration(s.start) === null) e[`step${i}`] = 'Step time: use m:ss or seconds.'
    else if (s.water.trim() && parseGramsToMg(s.water) === null) e[`step${i}`] = `Step water: ${GRAMS}`
  })
  return e
}

const num = (s: string) => (s ? Number(s) : null)
const txt = (s: string) => s.trim() || null

export function paramsFromDraft(d: ParamDraft): Parameters {
  return {
    dose_mg: parseGramsToMg(d.dose) ?? 0,
    water_mg: parseGramsToMg(d.water) ?? 0,
    water_temp_c: d.temp.trim() ? parseTemp(d.temp) : null,
    grind_setting: txt(d.grind),
    target_time_s: d.time.trim() ? parseDuration(d.time) : null,
    brewer_id: num(d.brewer),
    grinder_id: num(d.grinder),
    filter_id: num(d.filter),
    water_note: txt(d.water_note),
    notes: txt(d.notes),
    steps: d.steps.map((s) => ({
      kind: s.kind,
      start_s: s.start.trim() ? parseDuration(s.start) : null,
      water_target_mg: s.water.trim() ? parseGramsToMg(s.water) : null,
      instruction: txt(s.instruction),
    })),
  }
}


export function useParamDraft(initial: ParamDraft = EMPTY_PARAMS) {
  const [d, setD] = useState<ParamDraft>(initial)
  return { d, set: (patch: Partial<ParamDraft>) => setD((prev) => ({ ...prev, ...patch })), replace: setD }
}

export function useCoffeeOptions() {
  return useQuery({ queryKey: ['coffees', 'options'], queryFn: () => coffees.list({ limit: 200, sort: 'name' }) })
}
