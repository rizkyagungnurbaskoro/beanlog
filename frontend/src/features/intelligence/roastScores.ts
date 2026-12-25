// Scores by roast, from the one score saved on each coffee. Only real differences get a
// headline: roasts with too few coffees are drawn but never compared.
import { coffees as coffeeApi } from '../../api/endpoints'
import type { Coffee } from '../../api/types'
import { roastTone, type RoastToken } from '../../components/roastTone'
import { FAMILIES, firstNote } from '../library/coffeeFilters'
import { flavourFamily, type FlavourFamily } from '../shelf/flavourFamily'
import { allPages } from '../shelf/shelfItems'

/** Coffees a roast needs before it is compared with another. */
export const MIN_PER_ROAST = 3
/** Below this many coffees on a compared roast, the page calls the sample small. */
const SMALL_SAMPLE = 10
/** Points out of 10 between the lightest and darkest compared roast before a lean is stated. */
const MIN_GAP = 1
export const HIGH_SCORE = 8

const ROASTS: { tone: RoastToken; label: string }[] = [
  { tone: '--roast-light', label: 'Light' },
  { tone: '--roast-medium-light', label: 'Medium-light' },
  { tone: '--roast-medium', label: 'Medium' },
  { tone: '--roast-medium-dark', label: 'Medium-dark' },
  { tone: '--roast-dark', label: 'Dark' },
]

export const scoredCoffeesQuery = {
  queryKey: ['coffees', { roastScores: true }],
  queryFn: () => allPages((offset) => coffeeApi.list({ status: 'all', limit: 200, offset })),
  staleTime: 0,
  networkMode: 'always' as const,
}

export interface Scored { id: number; name: string; score: number; note: string | null; family: FlavourFamily }
export interface RoastGroup { tone: RoastToken; label: string; average: number; coffees: Scored[] }
export interface NoteChip { key: string; note: string; family: FlavourFamily }

const NUMBERS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve']
const word = (n: number) => NUMBERS[n] ?? String(n)
const some = (n: number, one: string, many: string) => `${word(n)} ${n === 1 ? one : many}`
const lower = (label: string) => label.toLowerCase()
/** An average in tenths, rounded exactly as it is printed, so words and columns agree. */
const printed = (average: number) => Math.round(Number(average.toFixed(1)) * 10)

function headline(groups: RoastGroup[], unplaced: number): string | null {
  // A scored coffee on no roast here ("Light roast") could reverse any lean, so none is stated.
  if (unplaced) return null
  const compared = groups.filter((g) => g.coffees.length >= MIN_PER_ROAST)
  if (compared.length < 2) return null
  // Compared as printed, to one decimal, so two equal-looking averages never make a lean.
  const tenths = compared.map((g) => printed(g.average))
  const first = compared[0]
  const last = compared[compared.length - 1]
  const gap = tenths[0] - tenths[tenths.length - 1]
  if (Math.abs(gap) < MIN_GAP * 10) return null
  const lighter = gap > 0
  if (!tenths.every((t, i) => i === 0 || (lighter ? t < tenths[i - 1] : t > tenths[i - 1]))) return null
  // "Lighter" across only two roasts is relative, so two are always named.
  if (compared.length === groups.length && compared.length > 2) return `You score ${lighter ? 'lighter' : 'darker'} roasts higher`
  const [high, low] = lighter ? [first, last] : [last, first]
  return `You score ${lower(high.label)} roasts higher than ${lower(low.label)} roasts`
}

/** `lean` is false when no finding is on screen for the words to refer to. */
function sampleNote(groups: RoastGroup[], unplaced: number, claimed: boolean, lean = claimed): string {
  const counts = groups.map((g) => g.coffees.length)
  const compared = counts.filter((n) => n >= MIN_PER_ROAST)
  if (counts.reduce((a, b) => a + b, 0) === 1) return 'One coffee is too few to show a pattern.'
  if (compared.length < 2) return 'Too few to compare roasts: that needs three scored coffees on each of two roasts.'
  const notes: string[] = []
  const smallest = Math.min(...compared)
  if (smallest < SMALL_SAMPLE) {
    const even = counts.every((n) => n === smallest)
    notes.push(`${even ? `${word(smallest)} per roast` : `As few as ${lower(word(smallest))} on a compared roast`} is a small sample, so ${lean ? 'read it as a lean' : 'the averages may still move'}.`)
  }
  if (compared.length < counts.length) notes.push('A roast with fewer than three coffees is drawn but not compared.')
  if (!claimed && unplaced) {
    notes.push('No lean is stated while a scored coffee has no recognised roast level.')
  } else if (!claimed) {
    // As printed, like the headline: a small gap and a zigzag are different findings.
    const tenths = groups.filter((g) => g.coffees.length >= MIN_PER_ROAST).map((g) => printed(g.average))
    notes.push(Math.max(...tenths) - Math.min(...tenths) < MIN_GAP * 10
      ? 'The compared roasts average less than one point apart.'
      : 'The averages do not show a steady difference from light to dark.')
  }
  return notes.join(' ')
}

export function roastScores(list: Coffee[]) {
  const scored = list
    .filter((c) => c.enjoyment_rating !== null)
    .map((c) => {
      const note = firstNote(c)
      // "Light-medium" is recorded too, and is the same level as medium-light.
      const roast = c.roast_level?.replace(/^\s*light[\s-]+medium\s*$/i, 'medium-light')
      return { coffee: c, tone: roastTone(roast), item: { id: c.id, name: c.name, score: c.enjoyment_rating!, note, family: flavourFamily(note) } }
    })
    .sort((a, b) => b.item.score - a.item.score || a.item.name.localeCompare(b.item.name))

  const all: RoastGroup[] = ROASTS.map(({ tone, label }) => {
    const items = scored.filter((s) => s.tone === tone).map((s) => s.item)
    return { tone, label, coffees: items, average: items.reduce((sum, c) => sum + c.score, 0) / (items.length || 1) }
  })
  const groups = all.filter((g) => g.coffees.length > 0)
  const placed = groups.reduce((n, g) => n + g.coffees.length, 0)
  const unplaced = scored.length - placed
  const claim = headline(groups, unplaced)

  const scores = groups.flatMap((g) => g.coffees.map((c) => c.score))
  const top = Math.max(...scores)
  const rows = scores.length ? Array.from({ length: top - Math.min(...scores) + 1 }, (_, i) => top - i) : []

  const gaps: string[] = []
  const emptyRoasts = all.filter((g) => g.coffees.length === 0).map((g) => lower(g.label))
  // Roast level is free text: an unrecognised one ("Dark roast") may be any of the empty roasts.
  if (groups.length && emptyRoasts.length && !unplaced) {
    gaps.push(`No scored coffee is ${new Intl.ListFormat('en', { type: 'disjunction' }).format(emptyRoasts)} roast, so nothing is said about ${emptyRoasts.length === 1 ? 'it' : 'them'}.`)
  }
  if (unplaced) gaps.push(`${some(unplaced, 'scored coffee has', 'scored coffees have')} no recognised roast level and ${unplaced === 1 ? 'is' : 'are'} left off the chart.`)
  const unscored = list.length - scored.length
  if (unscored && scored.length) gaps.push(`${some(unscored, 'coffee has', 'coffees have')} no score yet.`)

  const lede = (lean: boolean) => placed
    ? `${some(placed, 'scored coffee', 'scored coffees')}, ${placed === 1 ? 'standing on the score you gave it' : 'each standing on the score you gave it'}. ${sampleNote(groups, unplaced, claim !== null, lean)}`
    : 'Your coffees by roast level, each on the score you gave it.'

  return {
    scored: scored.length,
    groups,
    rows,
    gaps,
    title: claim ?? 'Scores by roast',
    lede: lede(claim !== null),
    /** For when the headline is withdrawn because the scores could not be refreshed. */
    staleLede: lede(false),
    notes: roasterNotes(scored.map((s) => s.coffee)),
  }
}

export type RoastScoresModel = ReturnType<typeof roastScores>

/** Words that only describe a flavour. Anything else unknown could belong to any family. */
const MODIFIERS = new Set(
  'a the of hint hints note notes dark brown red green black white yellow golden milk cane ripe fresh juicy raw baked roasted stewed candied bright soft nib nibs zest peel juice jam'.split(' '),
)

/** The words of a note, in any script, with two-word fruits joined as flavourFamily joins them. */
const wordsOf = (note: string) =>
  note.toLowerCase().replace(/\b(passion|stone)[\s-]+fruit/g, '$1fruit').split(/[^\p{L}\p{M}]+/u).filter(Boolean)

/** A word and what its "-y" form may come from: lemony, rosy, plummy, caramelly, chocolatey. */
function forms(word: string): string[] {
  if (!word.endsWith('y')) return [word]
  const stem = word.slice(0, -1)
  return [word, stem, `${stem}e`, stem.replace(/(.)\1$/, '$1')]
}

/** Every family a note could mean: "jasmine and lemon" is floral and citrus, not only its last word. */
function matchedFamilies(note: string): Set<FlavourFamily> {
  return new Set([note, ...wordsOf(note).flatMap(forms)].map(flavourFamily))
}

/** True when no flavour word knows this. Non-English letters are never guessed at. */
const unknown = (text: string) => /\P{ASCII}/u.test(text) || [...matchedFamilies(text)].every((f) => f === 'none')

/**
 * True when any part of a note ("cocoa and jam" has two) names no known family, or holds a
 * word that is neither a flavour nor a mere modifier. A modifier alone is not a flavour.
 */
function partlyUnknown(note: string): boolean {
  const parts = note.split(/\band\b|\bwith\b|\bor\b|[&/,;+]/i).filter((part) => part.trim())
  return parts.length === 0 || parts.some((part) => {
    // A part with no letters, such as an emoji, has no words and so counts as unknown.
    const words = wordsOf(part)
    return /\P{ASCII}/u.test(part) || words.every(unknown) || words.some((w) => !MODIFIERS.has(w) && unknown(w))
  })
}

/** Every roaster note on the scored coffees, split at HIGH_SCORE and grouped by family. */
function roasterNotes(scored: Coffee[]) {
  const order = (f: FlavourFamily) => FAMILIES.findIndex((x) => x.value === f)
  const split = (high: boolean) => {
    const coffees = scored.filter((c) => (c.enjoyment_rating! >= HIGH_SCORE) === high && c.tasting_notes.length > 0)
    const chips: NoteChip[] = coffees
      .flatMap((c) => c.tasting_notes.map((n) => ({ key: `${c.id}-${n.position}`, note: n.note, family: flavourFamily(n.note) })))
      .sort((a, b) => order(a.family) - order(b.family))
    const holders = (family: FlavourFamily) => coffees.filter((c) => c.tasting_notes.some((n) => flavourFamily(n.note) === family)).length
    const mentions = (family: FlavourFamily) => chips.some((c) => matchedFamilies(c.note).has(family))
    return { coffees: coffees.length, chips, holders, mentions }
  }
  const high = split(true)
  const low = split(false)
  // A family is singled out only when several liked coffees have it and there is something to compare.
  // A note the flavour words don't know could belong to any family, so nothing is ruled out.
  const only = low.coffees >= MIN_PER_ROAST && !low.chips.some((c) => partlyUnknown(c.note))
    ? FAMILIES.filter((f) => f.value !== 'none' && high.holders(f.value) >= MIN_PER_ROAST && !low.mentions(f.value))
        .sort((a, b) => high.holders(b.value) - high.holders(a.value))[0]
    : undefined
  return {
    title: only
      // Scoped to scored coffees: an unscored one may carry the same family.
      ? `Among coffees you scored, ${lower(only.value === 'spice' ? 'Spice and wood' : only.label)} notes only appear at ${HIGH_SCORE} or higher`
      : 'Roaster notes by score',
    high: high.chips,
    low: low.chips,
    coffees: high.coffees + low.coffees,
  }
}
