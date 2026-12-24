import { queryOptions } from '@tanstack/react-query'
import { coffees, type CoffeeQuery } from '../../api/endpoints'
import type { ArchiveStatus, Coffee, CoffeeSort } from '../../api/types'
import { flavourFamily, type FlavourFamily } from '../shelf/flavourFamily'
import { allPages } from '../shelf/shelfItems'

/** In the order of the strip. */
export const FAMILIES: { value: FlavourFamily; label: string; starts: string }[] = [
  { value: 'floral', label: 'Floral', starts: 'floral' },
  { value: 'citrus', label: 'Citrus', starts: 'with citrus' },
  { value: 'orchard', label: 'Orchard and stone fruit', starts: 'with orchard or stone fruit' },
  { value: 'berry', label: 'Berry', starts: 'with berry' },
  { value: 'dried', label: 'Dried fruit', starts: 'with dried fruit' },
  { value: 'sugar', label: 'Sugar', starts: 'with sugar' },
  { value: 'cocoa', label: 'Cocoa and nut', starts: 'with cocoa or nut' },
  { value: 'spice', label: 'Spice, wood', starts: 'with spice or wood' },
  // Also holds first notes the mapping doesn't know, whatever follows them.
  { value: 'none', label: 'No recognised first note', starts: '' },
]

export function firstNote(coffee: Coffee): string | null {
  const first = [...coffee.tasting_notes].sort((a, b) => a.position - b.position)[0]
  return first?.note.trim() || null
}

export const familyOf = (coffee: Coffee): FlavourFamily => flavourFamily(firstNote(coffee))

/** The URL value for coffees without a process. */
export const NO_PROCESS = 'not-recorded'

export const processKey = (process: string | null) => process?.trim().toLowerCase() || NO_PROCESS

/** The chips under the strip, most common first, "Not recorded" last. */
export function processCounts(list: Coffee[]): { key: string; label: string; count: number }[] {
  const counts = new Map<string, { key: string; label: string; count: number }>()
  for (const coffee of list) {
    const key = processKey(coffee.process)
    const entry = counts.get(key) ?? { key, label: coffee.process?.trim() || 'Not recorded', count: 0 }
    entry.count++
    counts.set(key, entry)
  }
  const last = (e: { key: string }) => Number(e.key === NO_PROCESS)
  return [...counts.values()].sort((a, b) => last(a) - last(b) || b.count - a.count || a.label.localeCompare(b.label))
}

export interface Filters {
  flavour: FlavourFamily | null
  process: string | null
  stock: 'in' | 'out' | null
  q: string
  roaster: number | null
  country: string | null
  favorite: boolean
  status: ArchiveStatus
  sort: CoffeeSort
}

const SORT_VALUES: CoffeeSort[] = ['name', '-created_at', '-updated_at', '-enjoyment_rating', '-harvest_year']

/** The filters an address asks for; values it can't mean are ignored. */
export function readFilters(params: URLSearchParams): Filters {
  const flavour = params.get('flavour')
  const stock = params.get('stock')
  const status = params.get('status')
  const sort = params.get('sort') as CoffeeSort
  const roaster = Number(params.get('roaster'))
  return {
    flavour: FAMILIES.find((f) => f.value === flavour)?.value ?? null,
    process: params.get('process')?.trim() || null,
    stock: stock === 'in' || stock === 'out' ? stock : null,
    q: params.get('q')?.trim() ?? '',
    roaster: Number.isInteger(roaster) && roaster > 0 ? roaster : null,
    country: params.get('country') || null,
    favorite: params.get('fav') === '1',
    status: status === 'all' || status === 'archived' ? status : 'active',
    sort: SORT_VALUES.includes(sort) ? sort : 'name',
  }
}

/** Every param that narrows the list. Sort and archived records are not among them. */
export const FILTER_KEYS = ['flavour', 'process', 'stock', 'q', 'roaster', 'country', 'fav'] as const
export type FilterKey = (typeof FILTER_KEYS)[number]

export function withChanges(params: URLSearchParams, changes: Record<string, string | null>): URLSearchParams {
  const next = new URLSearchParams(params)
  // Left over from the paged grid and table.
  next.delete('offset')
  next.delete('view')
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === '') next.delete(key)
    else next.set(key, value)
  }
  return next
}

/** Removes every filter except `keep`. */
export const without = (keep?: FilterKey): Record<string, null> =>
  Object.fromEntries(FILTER_KEYS.filter((key) => key !== keep).map((key) => [key, null]))

export function activeFilters(f: Filters, roasterName?: string): { key: FilterKey; label: string }[] {
  const all: [FilterKey, string | null][] = [
    ['flavour', f.flavour && FAMILIES.find((x) => x.value === f.flavour)!.label],
    ['process', f.process && (f.process === NO_PROCESS ? 'Process not recorded' : capitalise(f.process))],
    ['stock', f.stock && (f.stock === 'in' ? 'On the shelf' : 'None left')],
    ['q', f.q ? `Search “${f.q}”` : null],
    ['roaster', f.roaster === null ? null : roasterName ?? 'Roaster'],
    ['country', f.country],
    ['fav', f.favorite ? 'Favorites' : null],
  ]
  return all.flatMap(([key, label]) => (label ? [{ key, label }] : []))
}

/** What the server filters and sorts. It knows nothing of flavour families. */
export function serverQuery(f: Filters): CoffeeQuery {
  return {
    q: f.q || undefined,
    roaster_id: f.roaster ?? undefined,
    country: f.country ?? undefined,
    is_favorite: f.favorite || undefined,
    status: f.status,
    sort: f.sort,
    limit: 200,
  }
}

export const libraryQuery = (query: CoffeeQuery) =>
  queryOptions({
    queryKey: ['coffees', { library: true }, query],
    queryFn: () => allPages((offset) => coffees.list({ ...query, offset })),
    networkMode: 'always',
  })

/** Flavour, process and stock, applied to what the server returned. */
export function applyFilters(list: Coffee[], f: Filters): Coffee[] {
  return list.filter(
    (c) =>
      (!f.flavour || familyOf(c) === f.flavour) &&
      (!f.process || processKey(c.process) === f.process.toLowerCase()) &&
      (!f.stock || (c.remaining_weight_mg > 0) === (f.stock === 'in')),
  )
}

const REGIONS: [name: string, countries: string][] = [
  ['Africa', 'angola|burundi|cameroon|central african republic|congo|democratic republic of the congo|dr congo|drc|cote d’ivoire|cote d\'ivoire|ivory coast|ethiopia|guinea|kenya|madagascar|malawi|nigeria|rwanda|sierra leone|south sudan|tanzania|togo|uganda|zambia|zimbabwe'],
  ['The Americas', 'bolivia|brazil|colombia|costa rica|cuba|dominican republic|ecuador|el salvador|guatemala|haiti|hawaii|honduras|jamaica|mexico|nicaragua|panama|paraguay|peru|puerto rico|united states|united states of america|usa|us|brasil|venezuela'],
  ['Asia and Arabia', 'cambodia|china|east timor|india|indonesia|laos|malaysia|myanmar|nepal|oman|philippines|saudi arabia|sri lanka|taiwan|thailand|timor-leste|vietnam|viet nam|yemen'],
  ['The Pacific', 'australia|fiji|new caledonia|papua new guinea|vanuatu'],
]
const ELSEWHERE = 'Other origins'
const OTHER = 'Blends and unknown origin'

export function regionOf(coffee: Coffee): string {
  const country = coffee.country?.trim().toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
  if (coffee.is_blend || !country) return OTHER
  return REGIONS.find(([, countries]) => countries.split('|').includes(country))?.[0] ?? ELSEWHERE
}

/** By region, keeping the order within each. Empty regions are left out. */
export function byRegion(list: Coffee[]): { region: string; coffees: Coffee[] }[] {
  return [...REGIONS.map(([name]) => name), ELSEWHERE, OTHER]
    .map((region) => ({ region, coffees: list.filter((c) => regionOf(c) === region) }))
    .filter((group) => group.coffees.length > 0)
}

export const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

const NUMBERS = [
  'No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve',
  'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen', 'Twenty',
]
const count = (n: number) => `${NUMBERS[n] ?? n} ${n === 1 ? 'coffee' : 'coffees'}`

export function headline(shown: number, f: Filters): string {
  const active = activeFilters(f)
  const family = FAMILIES.find((x) => x.value === f.flavour)
  if (shown > 0) {
    if (family && active.length === 1) {
      if (family.value === 'none') return `${count(shown)} ${shown === 1 ? 'has' : 'have'} no recognised first note`
      return `${count(shown)} ${shown === 1 ? 'starts' : 'start'} ${family.starts}`
    }
    if (active.length > 0) return `${count(shown)} ${shown === 1 ? 'matches' : 'match'}`
    return f.status === 'archived' ? `${count(shown)} archived` : count(shown)
  }

  const process = !f.process || f.process === NO_PROCESS ? null : f.process.toLowerCase()
  const described = process && `${process === 'honey' ? 'honey-process' : process} coffee`
  const starts = family && family.value !== 'none' ? family.starts : null
  if (active.length === 0) return f.status === 'archived' ? 'No archived coffees' : 'No coffees yet'
  if (active.length === 1) {
    if (starts) return `No coffee starts ${starts}`
    if (described) return `No ${described}`
    if (f.q) return `No coffee matches “${f.q}”`
    return 'No coffee matches this filter'
  }
  if (active.length === 2) {
    return starts && described ? `No ${described} starts ${starts}` : 'No coffee matches both filters'
  }
  return 'No coffee matches these filters'
}
