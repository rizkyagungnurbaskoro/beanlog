// Mobile sync results and historical Brew Bench import (backend/app/sync). Every id here is a
// public UUID. Weights are integer milligrams; `rating_5` is Brew Bench's original 1-5 rating
// (null = unrated), never converted to BeanLog's 1-10 enjoyment.
import { request, withQuery } from './client'
import type { ISODateTime } from './types'

const API = '/api/v1'

export type StockStatus = 'historical' | 'not_tracked' | 'pending' | 'resolved_deducted' | 'resolved_no_deduction'
export type StockConflict = 'insufficient_stock' | 'bag_finished' | 'bag_cancelled'

export interface SourceRef {
  system: string
  kind: string
  source_id: string
  batch_id: string
}

export interface Observation {
  id: string
  rev: number
  origin: 'import' | 'mobile'
  stock_status: StockStatus
  coffee_id: string | null
  coffee_name: string | null
  bag_id: string | null
  template_id: string | null
  template_name: string | null
  template_known: boolean | null
  method: string | null
  dose_mg: number | null
  water_mg: number | null
  ratio_milli: number | null
  water_temp_c: number | null
  brew_time_s: number | null
  grind_clicks: number | null
  grind_setting: string | null
  grinder_name: string | null
  brewed_at: ISODateTime
  rating_5: number | null
  enjoyment: number | null
  tags: string[]
  note: string | null
  stock_conflict: StockConflict | null
  resolved_brew_id: string | null
  resolution_reason: string | null
  resolved_at: ISODateTime | null
  source: SourceRef | null
}

export interface ObservationList {
  items: Observation[]
  total: number
}

export interface BagOption {
  id: string
  status: 'active' | 'finished' | 'cancelled'
  remaining_mg: number
  purchased_weight_mg: number
  roast_date: string | null
  purchased_on: string | null
  can_cover: boolean
}

export type Resolution =
  | { action: 'deduct'; bag_id: string; dose_mg?: number }
  | { action: 'record_without_deduction'; reason: string }

export interface ImportIssue {
  record: string
  source_id: string
  code: string
  detail: string
}

export interface ImportCounts {
  beans: number
  brews: number
  favorites: number
  coffees_created: number
  coffees_matched: number
  roasters_created: number
  roasters_matched: number
  observations_created: number
  favorites_created: number
  unchanged: number
  changed_in_source: number
  skipped_deleted: number
  skipped_invalid: number
  unknown_templates: number
  doses_rounded: number
  unrated: number
}

export interface ImportReport {
  dry_run: boolean
  status: 'validated' | 'committed' | 'no_changes'
  batch_id?: string | null
  counts: ImportCounts
  errors: ImportIssue[]
  warnings: ImportIssue[]
  can_commit: boolean
}

export interface ImportOptions {
  skip_invalid?: boolean
  grinder_id?: string
}

export interface ImportBatch {
  id: string
  source_system: string
  source_app: string | null
  source_exported_at: ISODateTime | null
  created_at: ISODateTime
  records: number
  report: ImportReport
}

export const observations = {
  list: (q: { status?: StockStatus; origin?: 'import' | 'mobile'; batch_id?: string; limit?: number; offset?: number }) =>
    request<ObservationList>(withQuery(`${API}/brew-observations`, q)),
  get: (id: string) => request<Observation>(`${API}/brew-observations/${id}`),
  bagOptions: (id: string) => request<BagOption[]>(`${API}/brew-observations/${id}/bag-options`),
  resolve: (id: string, body: Resolution, key: string) =>
    request<{ observation: Observation; brew_id: string | null }>(`${API}/brew-observations/${id}/resolve`, {
      method: 'POST', body, headers: { 'Idempotency-Key': key },
    }),
}

export const imports = {
  validate: (exportJson: unknown, options: ImportOptions) =>
    request<ImportReport>(`${API}/imports/brewbench/validate`, { method: 'POST', body: { export: exportJson, options } }),
  commit: (exportJson: unknown, options: ImportOptions) =>
    request<ImportReport>(`${API}/imports/brewbench`, { method: 'POST', body: { export: exportJson, options } }),
  batches: () => request<{ items: ImportBatch[] }>(`${API}/imports`),
}
