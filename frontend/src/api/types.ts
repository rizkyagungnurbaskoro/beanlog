// Mirrors backend response/request schemas (backend/app/*/schemas.py).
// Weights are integer milligrams; prices are exact decimal strings.

export type ISODate = string // YYYY-MM-DD
export type ISODateTime = string

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface ResponseWarning {
  code: string
  detail: string
  existing_id?: number | null
}

export interface RoasterSummary {
  id: number
  name: string
  is_archived: boolean
}

export interface Roaster {
  id: number
  name: string
  country: string | null
  city: string | null
  website: string | null
  notes: string | null
  is_favorite: boolean
  archived_at: ISODateTime | null
  is_archived: boolean
  created_at: ISODateTime
  updated_at: ISODateTime
}

export type RoasterWrite = Roaster & { warnings: ResponseWarning[] }

export interface RoasterInput {
  name?: string
  country?: string | null
  city?: string | null
  website?: string | null
  notes?: string | null
  is_favorite?: boolean
}

export type Repurchase = 'yes' | 'maybe' | 'no'

export interface TastingNote {
  id: number
  note: string
  position: number
}

export interface Coffee {
  id: number
  roaster_id: number | null
  roaster: RoasterSummary | null
  name: string
  country: string | null
  region: string | null
  farm: string | null
  producer: string | null
  cooperative: string | null
  lot: string | null
  variety: string | null
  process: string | null
  process_detail: string | null
  altitude_min_m: number | null
  altitude_max_m: number | null
  harvest_year: number | null
  harvest_note: string | null
  roast_level: string | null
  is_blend: boolean
  blend_description: string | null
  roaster_description: string | null
  personal_notes: string | null
  default_rest_days: number | null
  enjoyment_rating: number | null
  repurchase: Repurchase | null
  is_favorite: boolean
  wishlisted_at: ISODateTime | null
  wishlist_note: string | null
  is_wishlisted: boolean
  archived_at: ISODateTime | null
  is_archived: boolean
  tasting_notes: TastingNote[]
  active_bag_count: number
  remaining_weight_mg: number
  purchased_weight_mg: number
  primary_photo_id: number | null
  photo_count: number
  created_at: ISODateTime
  updated_at: ISODateTime
}

export type CoffeeWrite = Coffee & { warnings: ResponseWarning[] }

export interface CoffeeFacets {
  countries: string[]
  processes: string[]
  roast_levels: string[]
  varieties: string[]
}

export interface CoffeeInput {
  roaster_id?: number | null
  name?: string
  country?: string | null
  region?: string | null
  farm?: string | null
  producer?: string | null
  cooperative?: string | null
  lot?: string | null
  variety?: string | null
  process?: string | null
  process_detail?: string | null
  altitude_min_m?: number | null
  altitude_max_m?: number | null
  harvest_year?: number | null
  harvest_note?: string | null
  roast_level?: string | null
  is_blend?: boolean
  blend_description?: string | null
  roaster_description?: string | null
  personal_notes?: string | null
  default_rest_days?: number | null
  enjoyment_rating?: number | null
  repurchase?: Repurchase | null
  is_favorite?: boolean
  is_wishlisted?: boolean
  wishlist_note?: string | null
  tasting_notes?: string[]
}

export type CoffeeSort =
  | 'name' | '-name' | 'created_at' | '-created_at' | 'updated_at' | '-updated_at'
  | 'enjoyment_rating' | '-enjoyment_rating' | 'harvest_year' | '-harvest_year'

export type ArchiveStatus = 'active' | 'archived' | 'all'

// --- inventory ---------------------------------------------------------------

export type BagStatus = 'active' | 'finished' | 'cancelled'
export type OpeningState = 'opened' | 'opened_date_unknown' | 'unopened'
export type RestSource = 'bag' | 'coffee'
export type EventType = 'purchase' | 'consumption' | 'discard' | 'adjustment' | 'correction' | 'cancellation'
export type Disposition = 'consumed' | 'discarded' | 'adjusted'
export type BagStatusFilter = BagStatus | 'all'
export type BagSort =
  | 'purchased_on' | '-purchased_on' | 'roast_date' | '-roast_date'
  | 'remaining_weight_mg' | '-remaining_weight_mg' | 'created_at' | '-created_at'

export interface BagCoffee {
  id: number
  name: string
  roaster_id: number | null
  is_archived: boolean
  roaster_name: string | null
  primary_photo_id: number | null
  country: string | null
}

export interface Freshness {
  days_since_roast: number | null
  effective_rest_days: number | null
  rest_source: RestSource | null
  ready_from: ISODate | null
  rest_period_reached: boolean | null
}

export interface Bag {
  id: number
  coffee: BagCoffee
  purchased_weight_mg: number
  remaining_weight_mg: number
  status: BagStatus
  opening_state: OpeningState
  purchased_on: ISODate | null
  roast_date: ISODate | null
  opened_on: ISODate | null
  rest_days: number | null
  price: string | null
  price_minor: number | null
  currency: string | null
  notes: string | null
  finished_at: ISODateTime | null
  cancelled_at: ISODateTime | null
  freshness: Freshness
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface InventoryEvent {
  id: number
  bag_id: number
  event_type: EventType
  delta_mg: number
  reason: string | null
  corrects_event_id: number | null
  occurred_at: ISODateTime
  created_at: ISODateTime
  effective_delta_mg: number | null
  /** Set when the event is a brew's consumption or one of its corrections. */
  brew_session_id?: number | null
}

export interface BagWriteResult {
  bag: Bag
  warnings: ResponseWarning[]
}

export interface BagOperationResult extends BagWriteResult {
  events: InventoryEvent[]
}

export interface BagCreateResult extends BagOperationResult {
  wishlist_cleared: boolean
}

export interface BagInput {
  purchased_weight_mg?: number
  purchased_on?: ISODate | null
  roast_date?: ISODate | null
  opened_on?: ISODate | null
  rest_days?: number | null
  price?: string | null
  currency?: string | null
  notes?: string | null
  clear_wishlist?: boolean
}

export interface InventorySummary {
  active_bag_count: number
  coffees_in_stock: number
  remaining_weight_mg: number
  resting_bag_count: number
  ready_bag_count: number
  unknown_freshness_count: number
  low_stock_bag_count: number
  low_stock_fraction: number
  low_stock: Bag[]
  resting: Bag[]
}

// --- photos -------------------------------------------------------------------

export type PhotoKind = 'package' | 'label' | 'other'

export interface Photo {
  id: number
  coffee_id: number
  bag_id: number | null
  kind: PhotoKind
  caption: string | null
  content_type: string
  byte_size: number
  width: number
  height: number
  original_filename: string | null
  is_primary: boolean
  position: number
  created_at: ISODateTime
  file_url: string
  /** Six points around the bag, as fractions of the photo (features/photos/photoOutline). */
  outline: { x: number; y: number }[] | null
}

export interface PhotoList {
  items: Photo[]
  total: number
  limit: number
}
