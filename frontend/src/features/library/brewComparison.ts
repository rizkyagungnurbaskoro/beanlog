// What may be said about the brews shown side by side. A pattern is claimed only from
// three or more brews of one method, with the value recorded in every one of them and
// moving in one direction. Anything less gets a plain description.
import { brews, type Session } from '../../api/brewing'
import { formatGrams } from '../../lib/format'
import { METHOD_LABELS } from '../brewing/brewFormat'

/** How many of the latest brews the coffee page compares. */
export const COMPARED = 4
const MIN_FOR_PATTERN = 3

/** The latest completed brews of a coffee. The key starts with `brews`, so brewing changes refresh it. */
export const comparedQuery = (coffeeId: number) => ({
  queryKey: ['brews', { coffee: coffeeId, compared: true }],
  queryFn: () => brews.list({ coffee_id: coffeeId, status: 'completed', sort: '-brewed_at', limit: COMPARED }),
})

const WORDS = ['no', 'one', 'two', 'three', 'four']
const count = (n: number) => WORDS[n] ?? String(n)
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const list = (items: string[]) =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`
const distinct = <T,>(values: (T | null | undefined)[]) =>
  [...new Set(values.filter((v): v is T => v !== null && v !== undefined && v !== ''))]

type Direction = 'up' | 'down'

/** The one direction a series moved in; null with a gap, a reversal or no change. */
function direction(values: (number | null | undefined)[]): Direction | null {
  if (values.some((v) => v === null || v === undefined)) return null
  const v = values as number[]
  const steps = v.slice(1).map((value, i) => value - v[i])
  if (v[v.length - 1] > v[0] && steps.every((s) => s >= 0)) return 'up'
  if (v[v.length - 1] < v[0] && steps.every((s) => s <= 0)) return 'down'
  return null
}

/** Which steps from one brew to the next changed the value. */
const changedSteps = (values: unknown[]) => values.slice(1).map((value, i) => value !== values[i]).join()

const GRIND = /^\s*(\d+(?:\.\d+)?)\s*([a-z]*)\s*$/i

/**
 * How the grind moved. "Finer" and "coarser" are said only for clicks, which count up
 * from closed burrs; other scales differ between grinders, so only the number is described.
 */
function grindMove(brews: Session[]): { phrase: string; steps: string } | null {
  if (distinct(brews.map((s) => s.grinder_id ?? 'none')).length > 1) return null
  const parsed = brews.map((s) => GRIND.exec(s.grind_setting ?? ''))
  const units = new Set(parsed.map((m) => m?.[2].toLowerCase().replace(/s$/, '')))
  if (units.size !== 1) return null
  const values = parsed.map((m) => (m ? Number(m[1]) : null))
  const moved = direction(values)
  if (!moved) return null
  const phrase = units.has('click') ? `the grind got ${moved === 'down' ? 'finer' : 'coarser'}` : `the grind setting went ${moved}`
  return { phrase, steps: changedSteps(values) }
}

const RATED = [
  ['Sweetness', (s: Session) => s.review?.sweetness],
  ['Acidity', (s: Session) => s.review?.acidity],
  ['Enjoyment', (s: Session) => s.review?.enjoyment],
] as const

/** "Four V60 brews, 15 g to 250 g." */
function description(brews: Session[]): string {
  const brewers = distinct(brews.map((s) => s.brewer_name))
  const methods = distinct(brews.map((s) => s.method))
  const sameBrewer = brewers.length === 1 && brews.every((s) => s.brewer_name)
  const kind = sameBrewer ? brewers[0] : methods.length === 1 && methods[0] !== 'other' ? METHOD_LABELS[methods[0]].toLowerCase() : null
  const same = (values: (number | null)[]) => (values.every((v) => v) && new Set(values).size === 1 ? values[0] : null)
  const dose = same(brews.map((s) => s.dose_mg))
  const water = same(brews.map((s) => s.water_mg))
  const recipe = dose && water ? `, ${formatGrams(dose)} to ${formatGrams(water)}` : ''
  return `${capital(count(brews.length))}${kind ? ` ${kind}` : ''} brews${recipe}.`
}

/** Settings outside the headline that also changed and could explain it. */
function otherChanges(brews: Session[]): string[] {
  const changed: [string, unknown[]][] = [
    ['dose', brews.map((s) => s.dose_mg)],
    ['water', brews.map((s) => s.water_mg)],
    ['temperature', brews.map((s) => s.water_temp_c)],
    ['grinder', brews.map((s) => s.grinder_id)],
  ]
  return changed.filter(([, values]) => distinct(values).length > 1).map(([name]) => name)
}

/** `brews` are completed brews, oldest first. */
export function compareBrews(brews: Session[]): { headline: string; note: string | null } {
  const n = brews.length
  if (n === 0) return { headline: 'No brews yet', note: null }
  if (n === 1) return { headline: 'One brew so far', note: 'Brew it again to compare the two.' }

  const plain = `${capital(count(n))} brews side by side`
  if (n < MIN_FOR_PATTERN) return { headline: plain, note: `${description(brews)} Too few to show a pattern.` }
  if (distinct(brews.map((s) => s.method)).length > 1) {
    return { headline: plain, note: 'They used different methods, so no pattern is claimed.' }
  }

  const over = `over ${count(n)} brews`
  const rated = RATED.flatMap(([name, read]) => {
    const moved = direction(brews.map(read))
    return moved ? [{ name, verb: moved === 'up' ? 'rose' : 'fell', steps: changedSteps(brews.map(read)) }] : []
  })[0]
  const grind = grindMove(brews)

  if (rated || grind) {
    // "As" says the two changed together, so they must have changed between the same brews.
    const headline = rated
      ? `${rated.name} ${rated.verb} ${grind?.steps === rated.steps ? `as ${grind.phrase}` : over}`
      : `${capital(grind!.phrase)} ${over}`
    const changes = otherChanges(brews)
    const caution = changes.length
      ? `The ${list(changes)} also changed, so read this as a pattern, not proof.`
      : 'Read this as a pattern, not proof.'
    return { headline, note: `${description(brews)} ${caution}` }
  }

  const differing: [string, unknown[]][] = [
    ...RATED.map(([name, read]): [string, unknown[]] => [name.toLowerCase(), brews.map(read)]),
    ['grind', brews.map((s) => s.grind_setting)],
    ['time', brews.map((s) => s.brew_time_s)],
  ]
  const varied = differing.filter(([, values]) => distinct(values).length > 1).map(([name]) => name).slice(0, 2)
  return {
    headline: varied.length ? `${capital(list(varied))} varied ${over}` : plain,
    note: `${description(brews)} No steady pattern in what was recorded.`,
  }
}
