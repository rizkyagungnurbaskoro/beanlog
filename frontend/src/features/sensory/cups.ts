// A tasting seen from above: colour is the first note noticed, the number is
// enjoyment out of 10, and a dashed ring is a sample nobody has tasted yet.
import { INTENSITIES, type JournalContext, type JournalEntry, type Stage, type Summary, type Tasting } from '../../api/sensory'
import { flavourFamily, type FlavourFamily } from '../shelf/flavourFamily'
import { entryHref, entryName } from './sensoryFormat'

export interface CupData {
  key: string
  href: string
  name: string
  notes: string[]
  family: FlavourFamily
  score: number | null
  tasted: boolean
  archived: boolean
  /** A named cupping sample's name without the coffee: see `whileRereading`. */
  plainName: string | null
  /** Set while the sample that says what was recorded is still wanted: never drawn as untasted. */
  lookup?: 'loading' | 'failed'
}

/**
 * A cached cupping record may predate a switch to blind made in another tab or
 * device, so while it is being read again only the sample's letter is shown.
 */
export function whileRereading(cup: CupData, rereading: boolean): CupData {
  return rereading && cup.plainName ? { ...cup, name: cup.plainName } : cup
}

/**
 * A sample label is free text and may be the coffee's name, so beside a hidden
 * name only a short table code (A, 12, B2) is printed.
 */
export const safeSampleLabel = (label: string | null | undefined) => (label && /^([a-z]{1,2}|[a-z]?\d{1,3})$/i.test(label) ? label : null)

/** `letter` stands in for a label that may not be printed beside a hidden name. */
export type Lettered = Tasting & { letter?: string }

const letterAt = (i: number): string => (i < 26 ? '' : letterAt(Math.floor(i / 26) - 1)) + String.fromCharCode(65 + (i % 26))

/** Gives each sample of a table with such a label the next letter no other label uses. */
export function lettered(samples: Tasting[]): Lettered[] {
  const used = new Set(samples.map((t) => safeSampleLabel(t.sample_label)?.toUpperCase()))
  let i = 0
  return samples.map((t) => {
    if (safeSampleLabel(t.sample_label)) return t
    while (used.has(letterAt(i))) i++
    return { ...t, letter: letterAt(i++) }
  })
}

/** The code that may name a sample whose coffee is hidden. */
export const sampleCode = (t: Lettered) => safeSampleLabel(t.sample_label) ?? t.letter ?? null

/** A sample's label as a page may print it. */
export const shownLabel = (t: Lettered) => (t.identity_hidden ? sampleCode(t) : t.sample_label)

/** A journal row carries its sample's label only inside "Sample A · session title". */
export const rowLabel = (e: JournalEntry) => (e.origin === 'cupping' ? e.detail?.match(/^Sample (.*?) · /)?.[1] ?? null : null)

export function plainSampleName(label: string | null | undefined): string {
  const safe = safeSampleLabel(label)
  return safe ? `Sample ${safe}` : 'Cupping sample'
}

/** A written stage note can be long; the cup keeps its start. */
const WRITTEN = 60

export type CupTable = 'home' | 'cupping' | 'out'

export const CUP_TABLES: [CupTable, string][] = [['home', 'At home'], ['cupping', 'At the cupping table'], ['out', 'Out']]

export function tableOf(context: JournalContext): CupTable {
  if (context === 'home' || context === 'brew') return 'home'
  return context === 'cupping' ? 'cupping' : 'out'
}

type Identity = Pick<JournalEntry, 'coffee' | 'coffee_label' | 'identity_hidden'>

/** A hidden sample is named by its letter only, whatever else the record carries. */
export function cupName(e: Identity, sampleLabel: string | null | undefined): string {
  if (!e.identity_hidden) return entryName(e)
  const label = safeSampleLabel(sampleLabel)
  return label ? `Blind sample ${label}` : 'Blind sample'
}

type Assessed = Pick<JournalEntry, (typeof INTENSITIES)[number] | 'balance' | 'enjoyment' | 'observed_notes' | 'notes'> & { stages?: Stage[] }

/** A stage counts once something is noted or written in it; its label is only a default. Journal rows carry no stages. */
export function wasTasted(e: Assessed): boolean {
  return [...INTENSITIES, 'balance' as const, 'enjoyment' as const].some((k) => e[k] !== null) || e.observed_notes.length > 0 || !!e.notes || !!e.stages?.some((s) => s.observed_notes.length > 0 || !!s.notes)
}

function cup(e: Identity & Assessed, rest: Pick<CupData, 'key' | 'href' | 'name' | 'tasted' | 'archived' | 'plainName'>): CupData {
  const notes = e.observed_notes.length > 0 ? e.observed_notes : [...new Set(e.stages?.flatMap((s) => s.observed_notes))]
  // With no descriptor, what was written stands in for the note; it gives no colour.
  const written = e.notes || e.stages?.find((s) => s.notes)?.notes
  const shown = notes.length > 0 || !written ? notes : [written.length > WRITTEN ? `${written.slice(0, WRITTEN).trimEnd()}…` : written]
  return { ...rest, notes: shown, family: flavourFamily(notes[0]), score: e.enjoyment }
}

export function cupScoreText(cup: CupData): string {
  return cup.score === null ? 'Enjoyment not rated' : `Enjoyment ${cup.score} of 10`
}

/**
 * The cup of a looked-up record. One this page has not read itself may predate what was
 * recorded since, so it shows nothing as final: no note, score or dashed ring.
 */
export function recordCup(t: Lettered, trusted: boolean, failed = false): CupData {
  const cup = sampleCup(t)
  if (trusted) return cup
  return { ...cup, notes: [], family: 'none', score: null, tasted: false, lookup: failed ? 'failed' : 'loading' }
}

/** `found` is the full record behind a row that has no note of its own. */
export function journalCup(e: JournalEntry, found?: { record: Tasting; trusted: boolean; failed: boolean }): CupData {
  if (found?.trusted) {
    // Either record saying hidden is enough.
    const record = { ...found.record, identity_hidden: found.record.identity_hidden || e.identity_hidden }
    return { ...sampleCup(record), archived: e.is_archived }
  }
  // What the row itself says is current; only the note is still wanted.
  if (found) return { ...journalCup(e), lookup: found.failed ? 'failed' : 'loading' }
  const label = rowLabel(e)
  return cup(e, {
    key: `${e.source}-${e.id}`,
    href: entryHref(e),
    name: cupName(e, label),
    // Only a cupping sample can be on the table and not yet tasted.
    tasted: e.origin !== 'cupping' || wasTasted(e),
    archived: e.is_archived,
    plainName: e.origin === 'cupping' && !e.identity_hidden ? plainSampleName(label) : null,
  })
}

export function sampleCup(t: Lettered): CupData {
  return cup(t, {
    key: `tasting-${t.id}`,
    href: `/journal/tastings/${t.id}`,
    name: cupName(t, sampleCode(t)),
    tasted: !t.cupping || wasTasted(t),
    archived: t.is_archived,
    plainName: t.cupping && !t.identity_hidden ? plainSampleName(sampleCode(t)) : null,
  })
}

/** A finding only when one note clearly leads; otherwise the page's plain name. */
export function tasteHeadline(s: Summary | undefined): { title: string; basis: string | null } {
  const [top, second] = s?.top_descriptors ?? []
  if (!s || !top || s.descriptors_basis < 3 || top.count < 2 || top.count === second?.count) return { title: 'Taste', basis: null }
  return {
    title: `You find ${top.label.toLowerCase()} more than any other note`,
    basis: `In ${top.count} of the ${s.descriptors_basis} tastings where you wrote notes.`,
  }
}

/** The finding of a finished cupping: your pick, else a clear top score, else its title. */
export function cuppingHeadline(title: string, table: Tasting[]): string {
  const samples = lettered(table)
  const preferred = samples.find((t) => t.is_preferred)
  if (preferred) return `You preferred ${cupName(preferred, sampleCode(preferred))}`
  const rated = samples.filter((t) => t.enjoyment !== null).sort((a, b) => b.enjoyment! - a.enjoyment!)
  if (rated.length > 1 && rated[0].enjoyment! > rated[1].enjoyment!) return `${cupName(rated[0], sampleCode(rated[0]))} scored highest`
  return title
}
