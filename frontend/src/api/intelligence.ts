// Coffee Intelligence API (backend/app/intelligence, ADR-9). Read-only; every figure is derived from
// existing records. Missing values are null, never zero. Money is integer minor units per currency.
import { request, withQuery } from './client'

const API = '/api/v1/intelligence'

export interface Range { date_from?: string; date_to?: string }
export interface Action { label: string; href: string }
export interface EvidenceLink { label: string; href: string }
export interface Period { date_from: string | null; date_to: string | null; today: string }

export interface Insight { id: string; severity: 'info' | 'attention'; title: string; text: string; evidence: EvidenceLink[]; action: Action }
export interface Money { currency: string; exponent: number; minor: number; display: string }

export interface Overview {
  period: Period
  explored: { coffees: number; countries: number; processes: number; varieties: number; roasters: number; visits: number }
  brewing: { completed: number; reviewed: number; voided_excluded: number }
  tasting: { brew_reviews: number; tastings: number; cupping_samples: number; rated: number }
  consumption: { total_mg: number; events: number; note: string }
  enjoyment_trend: { month: string; kind: 'brew' | 'tasting' | 'cupping'; n: number; mean: number | null }[]
  insights: Insight[]
  data_notes: { cancelled_purchases_excluded: number; hidden_blind_samples: number }
}

export interface Evidence { coffee_id: number; name: string; score: number | null }
export interface DnaRow {
  label: string; coffees: number; assessments: number; mean_score: number | null; highly_enjoyed: number; sparse: boolean
  catalogue_mean: number | null; catalogue_n: number; evidence: Evidence[]
}
export interface Descriptor {
  label: string; mentions: number; coffees: number; rated: number; high: number
  mean_enjoyment: number | null; vs_overall: number | null; kinds: Record<string, number>
}
export interface Characteristic {
  dimension: string; high_mean: number | null; high_n: number; other_mean: number | null; other_n: number
  difference: number | null; comparable: boolean
}
export interface Spread { distinct: number; known: number; unknown: number; evenness: number | null }
export interface TasteDna {
  period: Period; caution: string
  sample: { assessments: number; rated: number; by_kind: Record<string, number>; coffees: number; coffees_scored: number; highly_enjoyed_coffees: number; hidden_blind_samples: number }
  sparse: boolean; sparse_note: string | null
  method: { coffee_score: string; highly_enjoyed: string; min_sample: string }
  origins: DnaRow[]; varieties: DnaRow[]; processes: DnaRow[]; roast_levels: DnaRow[]; roasters: DnaRow[]
  descriptors: { baseline_enjoyment: number | null; assessments_with_notes: number; frequent: Descriptor[]; enjoyed: Descriptor[]; min_rated: number }
  characteristics: Characteristic[]
  diversity: { coffees: number; countries: Spread; processes: Spread; varieties: Spread; roast_levels: Spread; roasters: Spread; evenness_note: string }
  top_coffees: { coffee_id: number; name: string; score: number; assessments: number; brews: number; tastings: number; cupping: number; catalogue_rating: number | null }[]
}

export interface Reason { component: string; points: number; max: number; text: string; basis: string }
export interface CoffeeRef { coffee_id: number; name: string; roaster: string | null }
export interface RecipeRef { version_id: number; label: string; source: string; reviewed: number; mean: number | null }
export interface BrewNext {
  kind: 'evidence' | 'hypothesis'; score: number; coffee: CoffeeRef; bag_id: number; remaining_mg: number; resting: boolean
  recipe: RecipeRef | null; reasons: Reason[]; mean: number | null; action: Action
}
export interface Recommendations {
  method: string; scored_coffees: number
  brew_next: { items: BrewNext[]; candidates: number; overall_mean: number | null }
  repeat: { kind: 'evidence'; coffee: CoffeeRef; score: number; assessments: number; in_stock: boolean; recipe: RecipeRef | null; text: string; action: Action }[]
  wishlist: {
    items: { kind: 'evidence'; coffee: CoffeeRef; score: number; matches: { attribute: string; label: string; coffees: number; mean_score: number | null; points: number }[]; text: string; action: Action }[]
    wishlisted: number; without_match: number
  }
  underexplored: { kind: 'hypothesis'; dimension: string; label: string; assessed_coffees: number; text: string; examples: CoffeeRef[]; action: Action }[]
  experiments: { kind: 'hypothesis'; coffee: CoffeeRef; recipe: string; version_id: number; objective: string; variable: string; direction: string; text: string; evidence: { reviewed: number; mean: number }; action: Action }[]
  scoring: { brew_next: string[]; tie_break: string; missing_data: string }
}

export interface Spread2 { brews: number; reviewed: number; mean: number | null; min: number | null; max: number | null; sd: number | null; range: number | null; would_repeat: number; provisional: boolean }
export interface BrewingIntel {
  period: Period; caution: string; min_reviews: number
  most_enjoyed: (Spread2 & { coffee_id: number; name: string; last_brewed: string })[]
  best_recipes: (Spread2 & { coffee_id: number; coffee: string; version_id: number; recipe: string; last_brewed: string })[]
  repeatability: (Spread2 & { coffee_id: number; coffee: string; version_id: number; recipe: string; label: string })[]
  frequency: { brews: number; days: number; per_week: number | null; reviewed: number; voided_excluded: number; monthly: { month: string; brews: number }[]; methods: { method: string; brews: number }[] }
  dose_ratio: { month: string; method: string; brews: number; dose_n: number; mean_dose_g: number | null; ratio_n: number; mean_ratio: number | null }[]
  grinders: { grinder: string; method: string; comparable: boolean; settings: (Spread2 & { setting: string })[] }[]
  grinder_unassigned: number
  experiments: {
    active: number; concluded_total: number
    concluded: { id: number; title: string; coffee_id: number; coffee: string; objective: string; concluded_at: string | null; conclusion: string | null; preferred_version_id: number | null; brews: number; arms: { label: string; role: string; changed: string[]; brews: number; reviewed: number; mean_enjoyment: string | null; preferred: boolean }[] }[]
  }
}

export interface SpendRow { id: number | null; label: string; currency: string; purchases: number; total: Money; weight_mg: number; cost_per_gram: string | null }
export interface Spending {
  period: Period; method: string; brew_cost_method: string
  purchases: { valid: number; priced: number; unknown_price: number; cancelled_excluded: number; weight_mg: number; priced_weight_mg: number }
  coverage: { price_share: number | null; weight_share: number | null }
  unknown_price_bags: { bag_id: number; coffee_id: number; coffee: string; purchased_on: string | null }[]
  by_currency: { currency: string; purchases: number; total: Money; weight_mg: number; cost_per_gram: string | null }[]
  monthly: { month: string; currency: string; purchases: number; total: Money }[]
  by_coffee: SpendRow[]; by_roaster: SpendRow[]
  brew_cost: {
    by_currency: { currency: string; brews: number; total: Money; average: Money }[]
    by_coffee: { coffee_id: number; label: string; currency: string; brews: number; average: Money }[]
    brews_in_range: number; brews_without_cost: number
  }
}

export interface BagRow {
  bag_id: number; coffee_id: number; coffee: string; roaster: string | null; remaining_mg: number; purchased_mg: number
  remaining_fraction: number | null; roast_date: string | null; days_since_roast: number | null; ready_from: string | null
  rest_period_reached: boolean | null; rest_source: string | null
}
export interface StockIntel {
  period: Period; method: string; low_stock_fraction: number
  totals: { active_bags: number; remaining_mg: number; low: number; resting: number; ready: number; unknown_freshness: number }
  low_stock: BagRow[]; resting: BagRow[]; ready: BagRow[]; unknown_freshness: BagRow[]
  consumption: { total_mg: number; events: number; monthly: { month: string; mg: number }[]; discard_mg: number; adjustment_mg: number; corrections: number }
  depletion: { coffee_id: number; coffee: string; remaining_mg: number; status: 'estimated' | 'insufficient_data'; events: number; note: string; days_early?: number; days_late?: number; observed_days?: number; from_date?: string }[]
  depletion_method: string
  unused: { coffee_id: number; coffee: string; remaining_mg: number; last_used: string | null; days_idle: number | null }[]
  unused_days: number
  repurchase: { coffee_id: number; coffee: string; roaster: string | null; last_purchased: string; reasons: string[]; score: number | null }[]
}

export interface ExplorationIntel {
  period: Period; note: string
  totals: { visits: number; venues: number; cities: number; countries: number; tastings: number; cupping_sessions: number; discoveries: number }
  would_return: { yes: number; no: number; unanswered: number }
  countries: { label: string | null; visits: number; venues: number; mean_enjoyment: number | null; rated: number }[]
  cities: { label: string | null; country: string | null; visits: number; venues: number }[]
  venues: { label: string; visit_id: number; kind: string; city: string | null; country: string | null; visits: number; last_visited: string; mean_enjoyment: number | null; rated: number; would_return: boolean | null }[]
  discoveries: { coffee_id: number; name: string; roaster: string | null; country: string | null; first_assessed: string }[]
}

export interface CoffeeInsight {
  coffee_id: number
  assessments: { score: number | null; assessments: number; rated: number; brews: number; tastings: number; cupping: number; last: string } | null
  catalogue_rating: number | null
  brews: { completed: number; reviewed: number; last: string | null }
  recipe: RecipeRef | null
  stock: { bags: number; remaining_mg: number; ready: (boolean | null)[]; depletion: StockIntel['depletion'][number] | null }
  consumed_mg: number
  bean_cost_per_brew: { brews: number; average: Money }[]
  brew_next: BrewNext | null
  wishlist_match: Recommendations['wishlist']['items'][number] | null
  basis: string
}

const get = <T,>(path: string, range?: Range) => request<T>(withQuery(`${API}/${path}`, range as Record<string, string | undefined>))

export const intelligence = {
  overview: (r?: Range) => get<Overview>('overview', r),
  tasteDna: (r?: Range) => get<TasteDna>('taste-dna', r),
  recommendations: () => get<Recommendations>('recommendations'),
  brewing: (r?: Range) => get<BrewingIntel>('brewing', r),
  spending: (r?: Range) => get<Spending>('spending', r),
  inventory: (r?: Range) => get<StockIntel>('inventory', r),
  exploration: (r?: Range) => get<ExplorationIntel>('exploration', r),
  coffee: (id: number) => get<CoffeeInsight>(`coffees/${id}`),
}
