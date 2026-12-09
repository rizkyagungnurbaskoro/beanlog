// Sensory Journal, cupping and exploration API (backend/app/sensory, ADR-8).
// Scales: intensities 0..5 (null = not assessed), balance 1..5 (subjective), enjoyment 1..10.
// None of these is a quality score; nulls are unknown, never zero.
import { request, uploadFile, withQuery, type Query } from './client'
import type { ISODate, ISODateTime, Page } from './types'

const API = '/api/v1'

export type Context = 'home' | 'cafe' | 'roastery' | 'cupping' | 'event' | 'other'
export type JournalContext = Context | 'brew'
export type Origin = 'brew' | 'tasting' | 'cupping' | 'visit' | 'history'
export type VisitKind = 'roastery' | 'cafe' | 'festival' | 'cupping_event' | 'other'
export type CuppingStatus = 'draft' | 'completed'

export const INTENSITIES = ['aroma', 'sweetness', 'acidity', 'body', 'clarity', 'bitterness', 'astringency', 'aftertaste'] as const
export type IntensityKey = (typeof INTENSITIES)[number]
export type ProfileKey = IntensityKey | 'balance'

export interface Ref { id: number; name: string }

export interface Stage {
  label: string
  temperature_c: number | null
  observed_notes: string[]
  notes: string | null
}

type Intensities = { [K in IntensityKey]: number | null }

export interface Tasting extends Intensities {
  id: number
  tasted_at: ISODateTime
  time_known: boolean
  context: Context
  coffee: Ref | null
  roaster: Ref | null
  coffee_label: string | null
  roaster_label: string | null
  identity_hidden: boolean
  visit: Ref | null
  cupping: { id: number; title: string; blind: boolean; revealed: boolean; status: CuppingStatus } | null
  sample_label: string | null
  sample_position: number
  is_preferred: boolean
  method: string | null
  preparation: string | null
  balance: number | null
  enjoyment: number | null
  observed_notes: string[]
  roaster_notes: string[]
  stages: Stage[]
  notes: string | null
  would_repeat: boolean | null
  would_buy: boolean | null
  purchased: boolean
  is_archived: boolean
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface TastingInput extends Partial<Intensities> {
  tasted_on?: ISODate | null
  tasted_at?: ISODateTime | null
  context?: Context
  coffee_id?: number | null
  roaster_id?: number | null
  coffee_label?: string | null
  roaster_label?: string | null
  visit_id?: number | null
  sample_label?: string
  method?: string | null
  preparation?: string | null
  balance?: number | null
  enjoyment?: number | null
  observed_notes?: string[]
  stages?: Stage[]
  notes?: string | null
  would_repeat?: boolean | null
  would_buy?: boolean | null
  purchased?: boolean
}

export interface JournalEntry extends Intensities {
  source: 'brew' | 'tasting' | 'observation'
  id: number
  origin: Origin
  tasted_at: ISODateTime
  time_known: boolean
  context: JournalContext
  coffee: Ref | null
  roaster: Ref | null
  coffee_label: string | null
  roaster_label: string | null
  identity_hidden: boolean
  detail: string | null
  visit: Ref | null
  cupping: Ref | null
  balance: number | null
  enjoyment: number | null
  observed_notes: string[]
  notes: string | null
  is_archived: boolean
}

export interface JournalQuery {
  q?: string
  coffee_id?: number
  roaster_id?: number
  context?: JournalContext
  origin?: Origin
  date_from?: ISODate
  date_to?: ISODate
  min_enjoyment?: number
  note?: string
  include_archived?: boolean
  limit?: number
  offset?: number
}

export interface Count { label: string; count: number }
export interface Highlight { source: 'brew' | 'tasting' | 'observation'; id: number; tasted_at: ISODateTime; name: string; enjoyment: number; origin: Origin }

export interface Summary {
  entries: number
  brew_reviews: number
  tastings: number
  rated: number
  coffees_tasted: number
  unidentified: number
  cupping_sessions: number
  visits: number
  descriptors_basis: number
  top_descriptors: Count[]
  countries: Count[]
  processes: Count[]
  highest_rated: Highlight[]
  recent_enjoyed: Highlight[]
  favorite_coffees: Ref[]
}

export interface Descriptor { text: string; source: 'yours' | 'roaster' | 'common'; count: number }

export interface ProfileStat { dimension: ProfileKey; mean: string | null; n: number }
export interface Evidence {
  kind: 'brew' | 'tasting' | 'cupping'
  count: number
  rated: number
  mean_enjoyment: string | null
  profile: ProfileStat[]
  first: ISODateTime | null
  last: ISODateTime | null
}
export interface CompareColumn {
  kind: 'coffee' | 'tasting'
  id: number
  name: string
  roaster: string | null
  country: string | null
  region: string | null
  variety: string | null
  process: string | null
  roast_level: string | null
  roaster_notes: string[]
  observed_notes: Count[]
  contexts: Count[]
  evidence: Evidence[]
  entries: number
}
export interface Comparison { columns: CompareColumn[]; caution: string }

export interface CoffeeSensory {
  coffee_id: number
  entries: JournalEntry[]
  brew_review_count: number
  observed_notes: Count[]
  enjoyment_history: Highlight[]
  visits: Ref[]
  cupping: Ref[]
}

export interface CuppingSummary {
  id: number
  title: string
  held_at: ISODateTime
  location: string | null
  status: CuppingStatus
  blind: boolean
  sample_count: number
  visit: Ref | null
  is_archived: boolean
}

export interface Cupping {
  id: number
  title: string
  held_at: ISODateTime
  location: string | null
  visit: Ref | null
  purpose: string | null
  notes: string | null
  blind: boolean
  revealed_at: ISODateTime | null
  identity_hidden: boolean
  dose_mg: number | null
  water_mg: number | null
  water_temp_c: number | null
  grind_setting: string | null
  prep_notes: string | null
  ratio: string | null
  status: CuppingStatus
  completed_at: ISODateTime | null
  conclusion: string | null
  preferred_sample_id: number | null
  sample_count: number
  assessed_count: number
  is_archived: boolean
  created_at: ISODateTime
  updated_at: ISODateTime
  samples: Tasting[]
}

export interface CuppingInput {
  title?: string
  held_at?: ISODateTime
  location?: string | null
  visit_id?: number | null
  purpose?: string | null
  notes?: string | null
  blind?: boolean
  dose_mg?: number | null
  water_mg?: number | null
  water_temp_c?: number | null
  grind_setting?: string | null
  prep_notes?: string | null
  conclusion?: string | null
  preferred_sample_id?: number | null
}

export interface SampleInput {
  sample_label?: string
  coffee_id?: number | null
  roaster_id?: number | null
  coffee_label?: string | null
  roaster_label?: string | null
  preparation?: string | null
}

export interface VisitPhoto {
  id: number
  visit_id: number
  caption: string | null
  content_type: string
  byte_size: number
  width: number
  height: number
  original_filename: string | null
  position: number
  created_at: ISODateTime
}

export interface Visit {
  id: number
  venue_name: string
  kind: VisitKind
  roaster: Ref | null
  visited_on: ISODate
  city: string | null
  country: string | null
  address: string | null
  website: string | null
  notes: string | null
  enjoyment: number | null
  would_return: boolean | null
  is_favorite: boolean
  is_archived: boolean
  tasting_count: number
  photo_count: number
  cover_photo_id: number | null
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface VisitDetail extends Visit {
  tastings: Tasting[]
  cupping: CuppingSummary[]
  photos: VisitPhoto[]
}

export interface VisitInput {
  venue_name?: string
  kind?: VisitKind
  roaster_id?: number | null
  visited_on?: ISODate
  city?: string | null
  country?: string | null
  address?: string | null
  website?: string | null
  notes?: string | null
  enjoyment?: number | null
  would_return?: boolean | null
  is_favorite?: boolean
}

export interface VisitQuery {
  q?: string
  kind?: VisitKind
  city?: string
  country?: string
  date_from?: ISODate
  date_to?: ISODate
  favorite?: boolean
  status?: 'active' | 'archived' | 'all'
  limit?: number
  offset?: number
}

const json = (method: string, body?: unknown) => ({ method, body })

export const journal = {
  list: (q: JournalQuery = {}) => request<Page<JournalEntry>>(withQuery(`${API}/journal`, q as Query)),
  summary: () => request<Summary>(`${API}/journal/summary`),
  descriptors: (q: string, coffeeId?: number | null) =>
    request<Descriptor[]>(withQuery(`${API}/journal/descriptors`, { q, coffee_id: coffeeId ?? undefined, limit: 12 })),
  compare: (coffeeIds: number[], tastingIds: number[]) => {
    const parts = [...coffeeIds.map((id) => `coffee=${id}`), ...tastingIds.map((id) => `tasting=${id}`)]
    return request<Comparison>(`${API}/journal/compare?${parts.join('&')}`)
  },
  coffee: (coffeeId: number) => request<CoffeeSensory>(`${API}/coffees/${coffeeId}/sensory`),
}

export const tastings = {
  get: (id: number) => request<Tasting>(`${API}/tastings/${id}`),
  create: (data: TastingInput) => request<Tasting>(`${API}/tastings`, json('POST', data)),
  update: (id: number, data: TastingInput) => request<Tasting>(`${API}/tastings/${id}`, json('PATCH', data)),
  archive: (id: number) => request<Tasting>(`${API}/tastings/${id}/archive`, json('POST')),
  restore: (id: number) => request<Tasting>(`${API}/tastings/${id}/restore`, json('POST')),
  remove: (id: number) => request<void>(`${API}/tastings/${id}`, json('DELETE')),
}

export const cupping = {
  list: (q: { status?: CuppingStatus; include_archived?: boolean; limit?: number; offset?: number } = {}) =>
    request<Page<CuppingSummary>>(withQuery(`${API}/cupping`, q as Query)),
  get: (id: number) => request<Cupping>(`${API}/cupping/${id}`),
  create: (data: CuppingInput) => request<Cupping>(`${API}/cupping`, json('POST', data)),
  update: (id: number, data: CuppingInput) => request<Cupping>(`${API}/cupping/${id}`, json('PATCH', data)),
  addSample: (id: number, data: SampleInput) => request<Cupping>(`${API}/cupping/${id}/samples`, json('POST', data)),
  reveal: (id: number) => request<Cupping>(`${API}/cupping/${id}/reveal`, json('POST')),
  complete: (id: number, data: { conclusion?: string | null; preferred_sample_id?: number | null }) =>
    request<Cupping>(`${API}/cupping/${id}/complete`, json('POST', data)),
  archive: (id: number) => request<Cupping>(`${API}/cupping/${id}/archive`, json('POST')),
  restore: (id: number) => request<Cupping>(`${API}/cupping/${id}/restore`, json('POST')),
  remove: (id: number) => request<void>(`${API}/cupping/${id}`, json('DELETE')),
}

export const visits = {
  list: (q: VisitQuery = {}) => request<Page<Visit>>(withQuery(`${API}/visits`, q as Query)),
  get: (id: number) => request<VisitDetail>(`${API}/visits/${id}`),
  create: (data: VisitInput) => request<VisitDetail>(`${API}/visits`, json('POST', data)),
  update: (id: number, data: VisitInput) => request<VisitDetail>(`${API}/visits/${id}`, json('PATCH', data)),
  archive: (id: number) => request<VisitDetail>(`${API}/visits/${id}/archive`, json('POST')),
  restore: (id: number) => request<VisitDetail>(`${API}/visits/${id}/restore`, json('POST')),
  remove: (id: number) => request<void>(`${API}/visits/${id}`, json('DELETE')),
  upload: (id: number, file: File, caption: string | null, onProgress?: (f: number) => void) =>
    uploadFile<VisitPhoto>(withQuery(`${API}/visits/${id}/photos`, { caption: caption ?? undefined, filename: file.name }), file, onProgress),
  updatePhoto: (photoId: number, caption: string | null) =>
    request<VisitPhoto>(`${API}/visit-photos/${photoId}`, json('PATCH', { caption })),
  removePhoto: (photoId: number) => request<void>(`${API}/visit-photos/${photoId}`, json('DELETE')),
}

export const visitPhotoUrl = (id: number) => `${API}/visit-photos/${id}/file`
