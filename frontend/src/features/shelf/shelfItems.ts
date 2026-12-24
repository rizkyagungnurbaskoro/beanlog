import type { Bag, Coffee, Page } from '../../api/types'
import { formatGrams } from '../../lib/format'
import { flavourFamily, type FlavourFamily } from './flavourFamily'

/** The same threshold as the inventory overview (backend LOW_STOCK_FRACTION). */
const LOW_FRACTION = 0.25

export interface ShelfItem {
  bag: Bag
  note: string | null
  family: FlavourFamily
  rating: number | null
  opened: boolean
  low: boolean
}

/** Bags in stock, longest since roast first; bags without a roast date last. */
export function shelfItems(bags: Bag[], coffees: Coffee[]): ShelfItem[] {
  const byId = new Map(coffees.map((c) => [c.id, c]))
  const age = (bag: Bag) => bag.freshness.days_since_roast ?? -Infinity
  return bags
    .filter((bag) => bag.status === 'active' && bag.remaining_weight_mg > 0)
    .sort((a, b) => (age(a) === age(b) ? a.id - b.id : age(b) - age(a)))
    .map((bag) => {
      const coffee = byId.get(bag.coffee.id)
      const first = [...(coffee?.tasting_notes ?? [])].sort((a, b) => a.position - b.position)[0]
      const note = first?.note.trim() || null
      return {
        bag,
        note,
        family: flavourFamily(note),
        rating: coffee?.enjoyment_rating ?? null,
        opened: bag.opening_state !== 'unopened',
        low: bag.remaining_weight_mg <= bag.purchased_weight_mg * LOW_FRACTION,
      }
    })
}

const NUMBERS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve']
const word = (n: number) => NUMBERS[n] ?? String(n)

export function shelfHeadline(items: ShelfItem[]): string {
  const total = items.length
  const low = items.filter((item) => item.low).length
  const bags = `${word(total)} ${total === 1 ? 'bag' : 'bags'} on the shelf`
  if (low === 0) return bags
  if (total === 1) return `${bags}, nearly gone`
  return `${bags}, ${word(low).toLowerCase()} nearly gone`
}

/** The words under a bag. */
export function stockLine({ bag, opened }: ShelfItem): string {
  const left = formatGrams(bag.remaining_weight_mg)
  const stock = opened || bag.remaining_weight_mg !== bag.purchased_weight_mg
    ? `${left} of ${formatGrams(bag.purchased_weight_mg, { unit: false })}`
    : left
  if (bag.freshness.days_since_roast === null) return `${stock}, no roast date`
  return opened ? stock : `${stock}, sealed`
}

/** What a screen reader says for one bag. */
export function bagLabel({ bag, note }: ShelfItem): string {
  const days = bag.freshness.days_since_roast
  return [
    bag.coffee.name,
    `${formatGrams(bag.remaining_weight_mg)} left`,
    days === null ? 'no roast date' : `${days} ${days === 1 ? 'day' : 'days'} since roast`,
    note ?? 'no tasting notes yet',
  ].join(', ')
}

const READS = 4

/**
 * Every item of a paginated list, 200 (the API maximum) at a time, each id once. Offsets shift
 * when the list changes between requests, repeating or missing items without the total saying
 * so. So a list that needed several pages is read again until two readings in a row hold the
 * same ids. One that never settles is shown merged, as of the last reading.
 */
export async function allPages<T extends { id: number }>(fetchPage: (offset: number) => Promise<Page<T>>): Promise<T[]> {
  let previous: string | null = null
  let merged: T[] = []
  for (let read = 0; read < READS; read++) {
    const first = await fetchPage(0)
    const items = [...first.items]
    let total = first.total
    while (items.length < total) {
      const page = await fetchPage(items.length)
      if (page.items.length === 0) break
      items.push(...page.items)
      total = page.total
    }
    // One request is one moment of the list: nothing to check.
    if (first.items.length >= first.total) return items
    merged = [...new Map(items.map((item) => [item.id, item])).values()]
    const reading = merged.length === items.length && items.length === total ? merged.map((item) => item.id).join() : null
    if (reading !== null && reading === previous) return merged
    previous = reading
  }
  return merged
}
