// Brewing Lab API (backend/app/brewing). Units: *_mg integer milligrams, *_c whole °C,
// *_s seconds. Ratios arrive pre-formatted ("1:16.7") from integer arithmetic.
import { request, withQuery, type Query } from './client'
import type { Freshness, ISODateTime, Page, ResponseWarning } from './types'

const API = '/api/v1'
const keyed = (key: string) => ({ 'Idempotency-Key': key })

export type Category = 'brewer' | 'grinder' | 'filter' | 'scale' | 'kettle' | 'other'
export type Method = 'pour_over' | 'immersion' | 'aeropress' | 'espresso' | 'cold_brew' | 'other'
export type StepKind = 'bloom' | 'pour' | 'stir' | 'swirl' | 'wait' | 'press' | 'drawdown' | 'other'
export type Objective =
  | 'sweetness' | 'clarity' | 'floral' | 'acidity' | 'body'
  | 'less_bitterness' | 'less_astringency' | 'tasting_note' | 'custom'
export type ObjectiveResult = 'yes' | 'partly' | 'no'
export type SessionStatus = 'draft' | 'completed' | 'voided'
export type Basis = 'general_guidance' | 'coffee_information' | 'your_preference' | 'personal_history' | 'hypothesis'

export interface Equipment {
  id: number
  category: Category
  name: string
  brand: string | null
  model: string | null
  setting_convention: string | null
  calibration_notes: string | null
  notes: string | null
  is_archived: boolean
  archived_at: ISODateTime | null
  usage_count: number
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface EquipmentInput {
  category?: Category
  name?: string
  brand?: string | null
  model?: string | null
  setting_convention?: string | null
  calibration_notes?: string | null
  notes?: string | null
}

export interface Step {
  kind: StepKind
  start_s: number | null
  water_target_mg: number | null
  instruction: string | null
}

export interface StepRead extends Step {
  position: number
}

export interface Version {
  id: number
  recipe_id: number
  version_number: number
  dose_mg: number
  water_mg: number
  ratio: string | null
  water_temp_c: number | null
  grind_setting: string | null
  target_time_s: number | null
  brewer_id: number | null
  grinder_id: number | null
  filter_id: number | null
  brewer_name: string | null
  grinder_name: string | null
  filter_name: string | null
  water_note: string | null
  notes: string | null
  change_note: string | null
  steps: StepRead[]
  session_count: number
  created_at: ISODateTime
}

export interface RecipeRef {
  id: number
  name: string
}

export type Origin = 'original' | 'duplicate' | 'variation' | 'recommendation'

export interface Recipe {
  id: number
  name: string
  method: Method
  coffee_id: number | null
  coffee_name: string | null
  origin: Origin
  parent: RecipeRef | null
  description: string | null
  is_archived: boolean
  is_preferred: boolean
  version_count: number
  session_count: number
  current_version: Version
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface RecipeSummary {
  id: number
  name: string
  method: Method
  coffee_id: number | null
  coffee_name: string | null
  origin: Origin
  parent: RecipeRef | null
  is_archived: boolean
  is_preferred: boolean
  version_count: number
  session_count: number
  current_version_id: number
  current_version_number: number
  dose_mg: number
  water_mg: number
  ratio: string | null
  best_enjoyment: number | null
  updated_at: ISODateTime
}

export interface Parameters {
  dose_mg: number
  water_mg: number
  water_temp_c?: number | null
  grind_setting?: string | null
  target_time_s?: number | null
  brewer_id?: number | null
  grinder_id?: number | null
  filter_id?: number | null
  water_note?: string | null
  notes?: string | null
  steps?: Step[]
}

export interface RecipeInput extends Parameters {
  name: string
  method?: Method
  coffee_id?: number | null
  description?: string | null
  from_recommendation?: boolean
}

export interface PreferredRead {
  coffee_id: number
  recipe_id: number
  recipe_name: string
  recipe_version_id: number | null
  version: Version
  set_at: ISODateTime
}

export interface Review {
  aroma: number | null
  sweetness: number | null
  acidity: number | null
  body: number | null
  clarity: number | null
  bitterness: number | null
  astringency: number | null
  enjoyment: number | null
  /** Brew Bench 1–5 stars from the phone (read-only here; never converted to enjoyment). */
  rating_5: number | null
  observed_notes: string[]
  objective_met: ObjectiveResult | null
  would_repeat: boolean | null
  next_time: string | null
  notes: string | null
  compared_to_session_id: number | null
  created_at: ISODateTime
  updated_at: ISODateTime
}

export type ReviewInput = Partial<Omit<Review, 'created_at' | 'updated_at'>>

export interface Session {
  id: number
  status: SessionStatus
  coffee_id: number
  coffee_name: string
  roaster_name: string | null
  bag: {
    id: number
    status: string
    remaining_weight_mg: number
    purchased_weight_mg: number
    roast_date: string | null
    freshness: Freshness
  }
  recipe_id: number | null
  recipe_name: string | null
  recipe_version_id: number | null
  recipe_version_number: number | null
  experiment_id: number | null
  experiment_title: string | null
  arm_label: string | null
  method: Method
  objective: Objective | null
  objective_text: string | null
  planned_dose_mg: number | null
  planned_water_mg: number | null
  planned_temp_c: number | null
  planned_grind_setting: string | null
  planned_time_s: number | null
  planned_ratio: string | null
  dose_mg: number | null
  water_mg: number | null
  water_temp_c: number | null
  grind_setting: string | null
  brew_time_s: number | null
  ratio: string | null
  brewer_id: number | null
  grinder_id: number | null
  filter_id: number | null
  brewer_name: string | null
  grinder_name: string | null
  filter_name: string | null
  water_note: string | null
  observations: string | null
  brewed_at: ISODateTime
  roast_age_days: number | null
  consumption_event_id: number | null
  deducted_mg: number
  completed_at: ISODateTime | null
  voided_at: ISODateTime | null
  void_reason: string | null
  review: Review | null
  steps: StepRead[]
  created_at: ISODateTime
  updated_at: ISODateTime
}

export interface SessionCreate {
  bag_id: number
  recipe_version_id?: number | null
  experiment_id?: number | null
  method?: Method
  objective?: Objective | null
  objective_text?: string | null
  planned_dose_mg?: number | null
  planned_water_mg?: number | null
  planned_temp_c?: number | null
  planned_grind_setting?: string | null
  planned_time_s?: number | null
  brewer_id?: number | null
  grinder_id?: number | null
  filter_id?: number | null
  water_note?: string | null
  observations?: string | null
  brewed_at?: string
}

export interface Actuals {
  water_mg?: number | null
  water_temp_c?: number | null
  grind_setting?: string | null
  brew_time_s?: number | null
  brewer_id?: number | null
  grinder_id?: number | null
  filter_id?: number | null
  water_note?: string | null
  observations?: string | null
}

export interface SessionComplete extends Actuals {
  dose_mg: number
  brewed_at?: string
}

export type SessionUpdate = Actuals & Partial<Pick<SessionCreate,
  'bag_id' | 'planned_dose_mg' | 'planned_water_mg' | 'planned_temp_c' | 'planned_grind_setting' | 'planned_time_s' | 'brewed_at'
>> & { dose_mg?: number }

export interface SessionResult {
  session: Session
  bag_remaining_weight_mg: number
  inventory_event_ids: number[]
  warnings: ResponseWarning[]
}

export interface ArmStats {
  brew_count: number
  reviewed_count: number
  mean_enjoyment: string | null
  objective_met: Record<ObjectiveResult, number>
}

export interface Arm {
  role: 'baseline' | 'variant'
  variant_id: number | null
  label: string
  hypothesis: string | null
  recipe_id: number
  recipe_name: string
  version: Version
  changed_variables: string[]
  stats: ArmStats
  sessions: Session[]
}

export interface Experiment {
  id: number
  coffee_id: number
  coffee_name: string
  title: string
  objective: Objective
  objective_text: string | null
  hypothesis: string | null
  status: 'active' | 'concluded'
  conclusion: string | null
  preferred_version_id: number | null
  baseline_version_id: number
  concluded_at: ISODateTime | null
  created_at: ISODateTime
  updated_at: ISODateTime
  arm_count: number
  brew_count: number
  arms: Arm[]
  caution: string | null
}

export interface ExperimentInput {
  coffee_id: number
  title: string
  objective: Objective
  objective_text?: string | null
  hypothesis?: string | null
  baseline_version_id: number
}

export type ParameterChanges = Partial<Omit<Parameters, 'notes'>>

export interface VariantResult {
  experiment: Experiment
  variant_id: number
  recipe_id: number
  warnings: ResponseWarning[]
}

export interface Suggestion {
  variable: string
  direction: string
  change: Record<string, string | number>
  rationale: string
  basis: Basis
}

export interface Recommendation {
  coffee_id: number
  method: Method
  name: string
  is_generic: boolean
  dose_mg: number
  water_mg: number
  ratio: string
  water_temp_c: number | null
  grind_guidance: string
  grind_setting: string | null
  target_time_s: number | null
  brewer_id: number | null
  grinder_id: number | null
  filter_id: number | null
  steps: Step[]
  reasons: { parameter: string; basis: Basis; text: string }[]
  suggestions: Suggestion[]
  known: Record<string, string | null>
  missing: string[]
  cautions: string[]
}

export interface RecommendationRequest {
  coffee_id: number
  method?: Method
  objective?: Objective | null
  objective_text?: string | null
  bag_id?: number | null
  brewer_id?: number | null
  grinder_id?: number | null
  filter_id?: number | null
}

export interface Comparison {
  kind: 'sessions' | 'versions'
  ids: number[]
  columns: string[]
  rows: { key: string; label: string; unit: string | null; values: (string | number | boolean | null)[]; differs: boolean }[]
  caution: string
}

export interface CoffeeBrewing {
  coffee_id: number
  preferred: PreferredRead | null
  recipes: RecipeSummary[]
  recent_sessions: Session[]
  best_sessions: Session[]
  experiments: Experiment[]
  session_count: number
}

export interface LabOverview {
  recent_sessions: Session[]
  drafts: Session[]
  recipes: RecipeSummary[]
  active_experiments: Experiment[]
  preferred: PreferredRead[]
  equipment_count: number
  session_count: number
  reviewed_count: number
}

export interface RecipeQuery {
  coffee_id?: number
  include_general?: boolean
  method?: Method
  status?: 'active' | 'archived' | 'all'
  q?: string
  sort?: string
  limit?: number
  offset?: number
}

export interface SessionQuery {
  coffee_id?: number
  bag_id?: number
  recipe_id?: number
  experiment_id?: number
  status?: SessionStatus | 'all'
  reviewed?: boolean
  q?: string
  sort?: 'brewed_at' | '-brewed_at' | 'enjoyment' | '-enjoyment'
  limit?: number
  offset?: number
}

function ids(path: string, values: number[]): string {
  return `${path}?${values.map((v) => `ids=${encodeURIComponent(String(v))}`).join('&')}`
}

export const lab = {
  overview: () => request<LabOverview>(`${API}/brewing/overview`),
  coffee: (coffeeId: number) => request<CoffeeBrewing>(`${API}/coffees/${coffeeId}/brewing`),
  setPreferred: (coffeeId: number, recipeId: number, versionId?: number | null) =>
    request<PreferredRead>(`${API}/coffees/${coffeeId}/preferred-recipe`, {
      method: 'PUT', body: { recipe_id: recipeId, recipe_version_id: versionId ?? null },
    }),
  clearPreferred: (coffeeId: number) => request<void>(`${API}/coffees/${coffeeId}/preferred-recipe`, { method: 'DELETE' }),
  recommend: (data: RecommendationRequest) =>
    request<Recommendation>(`${API}/brew-recommendations`, { method: 'POST', body: data }),
}

export const equipment = {
  list: (query: { category?: Category; status?: 'active' | 'archived' | 'all'; q?: string } = {}) =>
    request<Equipment[]>(withQuery(`${API}/equipment`, query as Query)),
  create: (data: EquipmentInput) => request<Equipment>(`${API}/equipment`, { method: 'POST', body: data }),
  update: (id: number, data: EquipmentInput) => request<Equipment>(`${API}/equipment/${id}`, { method: 'PATCH', body: data }),
  archive: (id: number) => request<Equipment>(`${API}/equipment/${id}/archive`, { method: 'POST' }),
  restore: (id: number) => request<Equipment>(`${API}/equipment/${id}/restore`, { method: 'POST' }),
  remove: (id: number) => request<void>(`${API}/equipment/${id}`, { method: 'DELETE' }),
}

export const recipes = {
  list: (query: RecipeQuery = {}) => request<Page<RecipeSummary>>(withQuery(`${API}/recipes`, query as Query)),
  get: (id: number) => request<Recipe>(`${API}/recipes/${id}`),
  create: (data: RecipeInput) => request<Recipe>(`${API}/recipes`, { method: 'POST', body: data }),
  update: (id: number, data: { name?: string; description?: string | null }) =>
    request<Recipe>(`${API}/recipes/${id}`, { method: 'PATCH', body: data }),
  versions: (id: number) => request<Version[]>(`${API}/recipes/${id}/versions`),
  version: (versionId: number) => request<Version>(`${API}/recipe-versions/${versionId}`),
  addVersion: (id: number, data: Parameters & { change_note?: string | null }) =>
    request<Recipe>(`${API}/recipes/${id}/versions`, { method: 'POST', body: data }),
  duplicate: (id: number, data: { name: string; coffee_id?: number | null; version_id?: number }) =>
    request<Recipe>(`${API}/recipes/${id}/duplicate`, { method: 'POST', body: data }),
  archive: (id: number) => request<Recipe>(`${API}/recipes/${id}/archive`, { method: 'POST' }),
  restore: (id: number) => request<Recipe>(`${API}/recipes/${id}/restore`, { method: 'POST' }),
  remove: (id: number) => request<void>(`${API}/recipes/${id}`, { method: 'DELETE' }),
  compare: (versionIds: number[]) => request<Comparison>(ids(`${API}/recipe-versions/compare`, versionIds)),
}

export const brews = {
  list: (query: SessionQuery = {}) => request<Page<Session>>(withQuery(`${API}/brews`, query as Query)),
  get: (id: number) => request<Session>(`${API}/brews/${id}`),
  create: (data: SessionCreate, key: string) =>
    request<Session>(`${API}/brews`, { method: 'POST', body: data, headers: keyed(key) }),
  update: (id: number, data: SessionUpdate) => request<Session>(`${API}/brews/${id}`, { method: 'PATCH', body: data }),
  remove: (id: number) => request<void>(`${API}/brews/${id}`, { method: 'DELETE' }),
  complete: (id: number, data: SessionComplete, key: string) =>
    request<SessionResult>(`${API}/brews/${id}/complete`, { method: 'POST', body: data, headers: keyed(key) }),
  correctDose: (id: number, data: { dose_mg: number; reason: string }, key: string) =>
    request<SessionResult>(`${API}/brews/${id}/correct-dose`, { method: 'POST', body: data, headers: keyed(key) }),
  void: (id: number, data: { reason?: string | null }, key: string) =>
    request<SessionResult>(`${API}/brews/${id}/void`, { method: 'POST', body: data, headers: keyed(key) }),
  review: (id: number, data: ReviewInput) => request<Review>(`${API}/brews/${id}/review`, { method: 'PUT', body: data }),
  removeReview: (id: number) => request<void>(`${API}/brews/${id}/review`, { method: 'DELETE' }),
  compare: (sessionIds: number[]) => request<Comparison>(ids(`${API}/brews/compare`, sessionIds)),
}

export const experiments = {
  list: (query: { coffee_id?: number; status?: 'active' | 'concluded' | 'all'; limit?: number } = {}) =>
    request<Page<Experiment>>(withQuery(`${API}/experiments`, query as Query)),
  get: (id: number) => request<Experiment>(`${API}/experiments/${id}`),
  create: (data: ExperimentInput) => request<Experiment>(`${API}/experiments`, { method: 'POST', body: data }),
  update: (id: number, data: { title?: string; hypothesis?: string | null; conclusion?: string | null }) =>
    request<Experiment>(`${API}/experiments/${id}`, { method: 'PATCH', body: data }),
  addVariant: (id: number, data: { label: string; hypothesis?: string | null; changes: ParameterChanges }) =>
    request<VariantResult>(`${API}/experiments/${id}/variants`, { method: 'POST', body: data }),
  suggestions: (id: number) => request<Recommendation>(`${API}/experiments/${id}/suggestions`),
  conclude: (id: number, data: { conclusion: string; preferred_version_id?: number | null }) =>
    request<Experiment>(`${API}/experiments/${id}/conclude`, { method: 'POST', body: data }),
  reopen: (id: number) => request<Experiment>(`${API}/experiments/${id}/reopen`, { method: 'POST' }),
  remove: (id: number) => request<void>(`${API}/experiments/${id}`, { method: 'DELETE' }),
}
