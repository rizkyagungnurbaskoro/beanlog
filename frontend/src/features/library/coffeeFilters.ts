import { queryOptions } from '@tanstack/react-query'
import { coffees, type CoffeeQuery } from '../../api/endpoints'
import type { ArchiveStatus, Coffee, CoffeeSort } from '../../api/types'
import { catalogueNumber } from '../../lib/format'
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

/**
 * No process recorded. In the address it is `noprocess=1`, not a `process` value: that is free text,
 * so each one there means exactly what it says.
 */
export const NO_PROCESS = ''

/** Case as the database folds it: ASCII letters only. */
export const foldAscii = (text: string) => text.replace(/[A-Z]/g, (c) => c.toLowerCase())

/**
 * A process is matched exactly as saved: `Honey` and `honey` are two. Never trimmed here: the API
 * has already cleaned it, and `trim()` would also drop characters it keeps, such as U+FEFF.
 */
export const processKey = (process: string | null) => process || NO_PROCESS

/** What a name looks like on screen: no hidden characters, one way of writing each accent. */
const looks = (text: string) => text.normalize('NFC').replace(/[\p{Cc}\p{Cf}]/gu, '').replace(/\s+/g, ' ').trim()

/** The chips under the strip, most common first, "Not recorded" last. */
export function processCounts(list: Coffee[]): { key: string; value: string; label: string; count: number }[] {
  const counts = new Map<string, { key: string; value: string; label: string; count: number }>()
  for (const coffee of list) {
    const key = processKey(coffee.process)
    const entry = counts.get(key) ?? { key, value: key, label: key || 'Not recorded', count: 0 }
    entry.count++
    counts.set(key, entry)
  }
  const last = (e: { key: string }) => Number(e.key === NO_PROCESS)
  // A process typed as "Not recorded" must not read the same as having none.
  const typed = [...counts.values()].filter((e) => counts.has(NO_PROCESS) && foldAscii(e.key) === 'not recorded')
  for (const entry of typed) {
    const taken = () => [...counts.values()].some((e) => e !== entry && e.label === entry.label)
    do entry.label = `${entry.label} (as written)`
    while (taken())
  }
  // Spellings that differ only in what cannot be seen: the plain one keeps the name, the others say so.
  const alike = [...counts.values()].sort((a, b) => Number(a.label !== looks(a.label)) - Number(b.label !== looks(b.label)))
  const seen = new Set<string>()
  for (const entry of alike) {
    const name = entry.label
    for (let n = 1; seen.has(looks(entry.label)); n++) entry.label = `${name} (other spelling${n > 1 ? ` ${n}` : ''})`
    seen.add(looks(entry.label))
  }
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

/** Every order the API offers, so that a saved link keeps its own. */
export const SORTS: { value: CoffeeSort; label: string }[] = [
  { value: 'name', label: 'Name A–Z' },
  { value: '-name', label: 'Name Z–A' },
  { value: '-created_at', label: 'Recently added' },
  { value: 'created_at', label: 'Added longest ago' },
  { value: '-updated_at', label: 'Recently edited' },
  { value: 'updated_at', label: 'Edited longest ago' },
  { value: '-enjoyment_rating', label: 'Your enjoyment' },
  { value: 'enjoyment_rating', label: 'Least enjoyed' },
  { value: '-harvest_year', label: 'Newest harvest' },
  { value: 'harvest_year', label: 'Oldest harvest' },
]

/** The filters an address asks for; values it can't mean are ignored. */
export function readFilters(params: URLSearchParams): Filters {
  const flavour = params.get('flavour')
  const stock = params.get('stock')
  const status = params.get('status')
  const sort = params.get('sort') as CoffeeSort
  const roaster = Number(params.get('roaster'))
  return {
    flavour: FAMILIES.find((f) => f.value === flavour)?.value ?? null,
    process: params.get('noprocess') === '1' ? NO_PROCESS : params.get('process') || null,
    stock: stock === 'in' || stock === 'out' ? stock : null,
    q: params.get('q')?.trim() ?? '',
    roaster: Number.isInteger(roaster) && roaster > 0 ? roaster : null,
    country: params.get('country') || null,
    favorite: params.get('fav') === '1',
    status: status === 'all' || status === 'archived' ? status : 'active',
    sort: SORTS.some((s) => s.value === sort) ? sort : 'name',
  }
}

/** A param that narrows the list. `status` does only as `archived`; `all` widens it. */
export type FilterKey = 'flavour' | 'process' | 'stock' | 'q' | 'roaster' | 'country' | 'fav' | 'status'

export function withChanges(params: URLSearchParams, changes: Record<string, string | null>): URLSearchParams {
  const next = new URLSearchParams(params)
  // Left over from the paged grid and table.
  next.delete('offset')
  next.delete('view')
  // Choosing or removing a process replaces either way of asking for one.
  if ('process' in changes) next.delete('noprocess')
  if (changes.noprocess) next.delete('process')
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === '') next.delete(key)
    else next.set(key, value)
  }
  return next
}

/** Removes every active filter except `keep`. */
export const without = (active: { key: FilterKey }[], keep?: FilterKey): Record<string, null> =>
  Object.fromEntries(active.filter((a) => a.key !== keep).map((a) => [a.key, null]))

export function activeFilters(f: Filters, roasterName?: string): { key: FilterKey; label: string }[] {
  const all: [FilterKey, string | null][] = [
    ['flavour', f.flavour && FAMILIES.find((x) => x.value === f.flavour)!.label],
    ['process', f.process === null ? null : f.process || 'Process not recorded'],
    ['stock', f.stock && (f.stock === 'in' ? 'On the shelf' : 'None left')],
    ['q', f.q ? `Search “${f.q}”` : null],
    ['roaster', f.roaster === null ? null : roasterName ?? 'Roaster'],
    ['country', f.country],
    ['fav', f.favorite ? 'Favorites' : null],
    ['status', f.status === 'archived' ? 'Archived' : null],
  ]
  const named = all.flatMap(([key, label]) => (label ? [{ key, label }] : []))
  // A roaster can be called "Flavour Berry", so naming the kind may need doing twice.
  for (;;) {
    const shared = named.filter((a) => named.some((b) => b !== a && b.label.toLowerCase() === a.label.toLowerCase()))
    if (shared.length === 0) return named
    for (const a of shared) a.label = `${KIND[a.key]} ${a.label}`
  }
}

const KIND: Record<FilterKey, string> = {
  flavour: 'Flavour', process: 'Process', stock: 'Stock', q: 'Search',
  roaster: 'Roaster', country: 'Origin', fav: 'Favorites', status: 'Archive',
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
      (f.process === null || processKey(c.process) === processKey(f.process)) &&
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
  const narrowing = active.filter((a) => a.key !== 'status').length
  if (shown > 0) {
    if (family && active.length === 1) {
      if (family.value === 'none') return `${count(shown)} ${shown === 1 ? 'has' : 'have'} no recognised first note`
      return `${count(shown)} ${shown === 1 ? 'starts' : 'start'} ${family.starts}`
    }
    if (narrowing > 0) return `${count(shown)} ${shown === 1 ? 'matches' : 'match'}`
    return f.status === 'archived' ? `${count(shown)} archived` : count(shown)
  }

  // The process is printed exactly as saved: its filter is case-sensitive, so a re-cased name would name another one.
  const { process } = f
  const described = process && `${process.toLowerCase() === 'honey' ? `${process}-process` : process} coffee`
  const starts = family && family.value !== 'none' ? family.starts : null
  if (narrowing === 0) return f.status === 'archived' ? 'No archived coffees' : 'No coffees yet'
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

/**
 * What to write under coffees that share a name: the roaster, and the catalogue number where the
 * roaster is the same too. A name that is the coffee's own needs neither.
 */
export function tellApart(list: Coffee[]): Map<number, string[]> {
  const nameOf = (c: Coffee) => c.name.trim().toLowerCase()
  const byName = new Map<string, Coffee[]>()
  for (const coffee of list) byName.set(nameOf(coffee), [...(byName.get(nameOf(coffee)) ?? []), coffee])
  return new Map(list.flatMap((c) => {
    const twins = byName.get(nameOf(c))!
    if (twins.length < 2) return []
    const words = [c.roaster?.name ?? 'Roaster not recorded']
    if (twins.some((t) => t !== c && t.roaster?.name === c.roaster?.name)) words.push(catalogueNumber(c.id))
    return [[c.id, words] as const]
  }))
}
