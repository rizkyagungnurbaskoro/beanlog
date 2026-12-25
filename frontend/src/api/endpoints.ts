import { request, uploadFile, withQuery, type Query } from './client'
import type {
  ArchiveStatus, Bag, BagCreateResult, BagInput, BagOperationResult, BagSort, BagStatusFilter, BagWriteResult,
  Coffee, CoffeeFacets, CoffeeInput, CoffeeSort, CoffeeWrite, Disposition, EventType, InventoryEvent, InventorySummary, Page,
  Photo, PhotoKind, PhotoList, Repurchase, Roaster, RoasterInput, RoasterWrite,
} from './types'

const API = '/api/v1'

// --- roasters -------------------------------------------------------------------

export interface RoasterQuery {
  q?: string
  country?: string
  is_favorite?: boolean
  status?: ArchiveStatus
  sort?: 'name' | '-name' | 'created_at' | '-created_at'
  limit?: number
  offset?: number
}

export const roasters = {
  list: (query: RoasterQuery = {}) => request<Page<Roaster>>(withQuery(`${API}/roasters`, query as Query)),
  get: (id: number) => request<Roaster>(`${API}/roasters/${id}`),
  create: (data: RoasterInput) => request<RoasterWrite>(`${API}/roasters`, { method: 'POST', body: data }),
  update: (id: number, data: RoasterInput) =>
    request<RoasterWrite>(`${API}/roasters/${id}`, { method: 'PATCH', body: data }),
  remove: (id: number) => request<void>(`${API}/roasters/${id}`, { method: 'DELETE' }),
  archive: (id: number) => request<Roaster>(`${API}/roasters/${id}/archive`, { method: 'POST' }),
  restore: (id: number) => request<Roaster>(`${API}/roasters/${id}/restore`, { method: 'POST' }),
}

// --- coffees --------------------------------------------------------------------

export interface CoffeeQuery {
  q?: string
  roaster_id?: number
  country?: string
  process?: string
  variety?: string
  roast_level?: string
  is_favorite?: boolean
  wishlisted?: boolean
  repurchase?: Repurchase
  min_rating?: number
  in_stock?: boolean
  status?: ArchiveStatus
  sort?: CoffeeSort
  limit?: number
  offset?: number
}

export const coffees = {
  list: (query: CoffeeQuery = {}) => request<Page<Coffee>>(withQuery(`${API}/coffees`, query as Query)),
  facets: () => request<CoffeeFacets>(`${API}/coffees/facets`),
  get: (id: number) => request<Coffee>(`${API}/coffees/${id}`),
  create: (data: CoffeeInput) => request<CoffeeWrite>(`${API}/coffees`, { method: 'POST', body: data }),
  update: (id: number, data: CoffeeInput) =>
    request<CoffeeWrite>(`${API}/coffees/${id}`, { method: 'PATCH', body: data }),
  remove: (id: number) => request<void>(`${API}/coffees/${id}`, { method: 'DELETE' }),
  archive: (id: number) => request<Coffee>(`${API}/coffees/${id}/archive`, { method: 'POST' }),
  restore: (id: number) => request<Coffee>(`${API}/coffees/${id}/restore`, { method: 'POST' }),
}

// --- bags and ledger ------------------------------------------------------------

export interface BagQuery {
  status?: BagStatusFilter
  coffee_id?: number
  roaster_id?: number
  opened?: boolean
  sort?: BagSort
  limit?: number
  offset?: number
}

const keyed = (key: string) => ({ 'Idempotency-Key': key })

export const bags = {
  summary: () => request<InventorySummary>(`${API}/inventory/summary`),
  list: (query: BagQuery = {}) => request<Page<Bag>>(withQuery(`${API}/bags`, query as Query)),
  get: (id: number) => request<Bag>(`${API}/bags/${id}`),
  create: (coffeeId: number, data: BagInput, key: string) =>
    request<BagCreateResult>(`${API}/coffees/${coffeeId}/bags`, { method: 'POST', body: data, headers: keyed(key) }),
  update: (id: number, data: BagInput) => request<BagWriteResult>(`${API}/bags/${id}`, { method: 'PATCH', body: data }),
  open: (id: number, openedOn?: string) =>
    request<BagWriteResult>(`${API}/bags/${id}/open`, { method: 'POST', body: openedOn ? { opened_on: openedOn } : {} }),
  consume: (id: number, data: { weight_mg: number; reason?: string | null }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/consumption`, { method: 'POST', body: data, headers: keyed(key) }),
  discard: (id: number, data: { weight_mg: number; reason?: string | null }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/discard`, { method: 'POST', body: data, headers: keyed(key) }),
  adjust: (id: number, data: { delta_mg: number; reason: string }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/adjustment`, { method: 'POST', body: data, headers: keyed(key) }),
  correct: (id: number, eventId: number, data: { delta_mg: number; reason: string }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/events/${eventId}/correction`, {
      method: 'POST', body: data, headers: keyed(key),
    }),
  finish: (id: number, data: { disposition?: Disposition; reason?: string | null }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/finish`, { method: 'POST', body: data, headers: keyed(key) }),
  reopen: (id: number, data: { restore_weight_mg?: number; reason?: string | null }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/reopen`, { method: 'POST', body: data, headers: keyed(key) }),
  cancel: (id: number, data: { reason?: string | null }, key: string) =>
    request<BagOperationResult>(`${API}/bags/${id}/cancel`, { method: 'POST', body: data, headers: keyed(key) }),
  events: (id: number, query: { event_type?: EventType; sort?: string; limit?: number; offset?: number } = {}) =>
    request<Page<InventoryEvent>>(withQuery(`${API}/bags/${id}/events`, query as Query)),
}

// --- photos -----------------------------------------------------------------------

export interface PhotoUploadParams {
  kind: PhotoKind
  bag_id?: number
  caption?: string
  primary?: boolean
}

export const photos = {
  list: (coffeeId: number) => request<PhotoList>(`${API}/coffees/${coffeeId}/photos`),
  upload: (coffeeId: number, file: File, params: PhotoUploadParams, onProgress?: (f: number) => void, signal?: AbortSignal) =>
    uploadFile<Photo>(
      withQuery(`${API}/coffees/${coffeeId}/photos`, { ...params, filename: file.name } as Query),
      file,
      onProgress,
      signal,
    ),
  get: (id: number) => request<Photo>(`${API}/photos/${id}`),
  update: (
    id: number,
    data: { kind?: PhotoKind; caption?: string | null; bag_id?: number | null; is_primary?: true; outline?: Photo['outline'] },
  ) =>
    request<Photo>(`${API}/photos/${id}`, { method: 'PATCH', body: data }),
  remove: (id: number) => request<void>(`${API}/photos/${id}`, { method: 'DELETE' }),
}

export const photoUrl = (id: number) => `${API}/photos/${id}/file`
