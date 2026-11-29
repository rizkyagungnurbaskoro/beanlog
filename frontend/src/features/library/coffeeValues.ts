import type { Coffee, CoffeeInput, Repurchase } from '../../api/types'

export interface CoffeeValues {
  name: string
  roaster_id: string // '' = none, 'new' = create one
  country: string
  region: string
  farm: string
  producer: string
  cooperative: string
  lot: string
  variety: string
  process: string
  process_detail: string
  altitude_min_m: string
  altitude_max_m: string
  harvest_year: string
  harvest_note: string
  roast_level: string
  is_blend: boolean
  blend_description: string
  roaster_description: string
  personal_notes: string
  default_rest_days: string
  enjoyment_rating: number | null
  repurchase: Repurchase | ''
  is_favorite: boolean
  is_wishlisted: boolean
  wishlist_note: string
  tasting_notes: string[]
}

export const emptyCoffee = (): CoffeeValues => ({
  name: '', roaster_id: '', country: '', region: '', farm: '', producer: '', cooperative: '', lot: '', variety: '',
  process: '', process_detail: '', altitude_min_m: '', altitude_max_m: '', harvest_year: '', harvest_note: '',
  roast_level: '', is_blend: false, blend_description: '', roaster_description: '', personal_notes: '',
  default_rest_days: '', enjoyment_rating: null, repurchase: '', is_favorite: false, is_wishlisted: false,
  wishlist_note: '', tasting_notes: [],
})

const s = (v: string | null) => v ?? ''
const n = (v: number | null) => (v === null ? '' : String(v))

export function valuesFromCoffee(c: Coffee): CoffeeValues {
  return {
    name: c.name, roaster_id: c.roaster_id === null ? '' : String(c.roaster_id), country: s(c.country),
    region: s(c.region), farm: s(c.farm), producer: s(c.producer), cooperative: s(c.cooperative), lot: s(c.lot),
    variety: s(c.variety), process: s(c.process), process_detail: s(c.process_detail),
    altitude_min_m: n(c.altitude_min_m), altitude_max_m: n(c.altitude_max_m), harvest_year: n(c.harvest_year),
    harvest_note: s(c.harvest_note), roast_level: s(c.roast_level), is_blend: c.is_blend,
    blend_description: s(c.blend_description), roaster_description: s(c.roaster_description),
    personal_notes: s(c.personal_notes), default_rest_days: n(c.default_rest_days),
    enjoyment_rating: c.enjoyment_rating, repurchase: c.repurchase ?? '', is_favorite: c.is_favorite,
    is_wishlisted: c.is_wishlisted, wishlist_note: s(c.wishlist_note), tasting_notes: c.tasting_notes.map((t) => t.note),
  }
}

const text = (v: string) => (v.trim() ? v.trim() : null)
const int = (v: string) => (v.trim() ? Number(v) : null)

export function coffeeInput(v: CoffeeValues, roasterId: number | null): CoffeeInput {
  return {
    name: v.name.trim(), roaster_id: roasterId, country: text(v.country), region: text(v.region), farm: text(v.farm),
    producer: text(v.producer), cooperative: text(v.cooperative), lot: text(v.lot), variety: text(v.variety),
    process: text(v.process), process_detail: text(v.process_detail), altitude_min_m: int(v.altitude_min_m),
    altitude_max_m: int(v.altitude_max_m), harvest_year: int(v.harvest_year), harvest_note: text(v.harvest_note),
    roast_level: text(v.roast_level), is_blend: v.is_blend, blend_description: v.is_blend ? text(v.blend_description) : null,
    roaster_description: text(v.roaster_description), personal_notes: text(v.personal_notes),
    default_rest_days: int(v.default_rest_days), enjoyment_rating: v.enjoyment_rating,
    repurchase: v.repurchase || null, is_favorite: v.is_favorite, is_wishlisted: v.is_wishlisted,
    wishlist_note: v.is_wishlisted ? text(v.wishlist_note) : null, tasting_notes: v.tasting_notes,
  }
}

export type CoffeeErrors = Partial<Record<keyof CoffeeValues | 'new_roaster_name', string>>

function intProblem(v: string, min: number, max: number, label: string): string | undefined {
  if (!v.trim()) return undefined
  if (!/^\d+$/.test(v.trim())) return `${label} must be a whole number.`
  const x = Number(v)
  return x < min || x > max ? `${label} must be between ${min} and ${max}.` : undefined
}

export function validateCoffee(v: CoffeeValues): CoffeeErrors {
  const e: CoffeeErrors = {
    name: v.name.trim() ? (v.name.trim().length > 200 ? 'At most 200 characters.' : undefined) : 'Give the coffee a name, as on the bag.',
    altitude_min_m: intProblem(v.altitude_min_m, 0, 9000, 'Altitude'),
    altitude_max_m: intProblem(v.altitude_max_m, 0, 9000, 'Altitude'),
    harvest_year: intProblem(v.harvest_year, 1900, 2100, 'Harvest year'),
    default_rest_days: intProblem(v.default_rest_days, 0, 365, 'Rest days'),
  }
  if (!e.altitude_min_m && !e.altitude_max_m && v.altitude_min_m && v.altitude_max_m && Number(v.altitude_min_m) > Number(v.altitude_max_m)) {
    e.altitude_max_m = 'The upper altitude must not be below the lower one.'
  }
  return e
}
