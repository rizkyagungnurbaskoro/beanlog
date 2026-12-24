// A tasting seen from above: colour is the first note noticed, the number is
// enjoyment out of 10, and a dashed ring is a sample nobody has tasted yet.
import { INTENSITIES, type JournalContext, type JournalEntry, type Summary, type Tasting } from '../../api/sensory'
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
}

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
  return sampleLabel ? `Blind sample ${sampleLabel}` : 'Blind sample'
}

type Assessed = Pick<JournalEntry, (typeof INTENSITIES)[number] | 'balance' | 'enjoyment' | 'observed_notes' | 'notes'>

/** Mirrors the server's count of assessed samples. */
export function wasTasted(e: Assessed): boolean {
  return [...INTENSITIES, 'balance' as const, 'enjoyment' as const].some((k) => e[k] !== null) || e.observed_notes.length > 0 || !!e.notes
}

function cup(e: Identity & Assessed, rest: Pick<CupData, 'key' | 'href' | 'name' | 'tasted' | 'archived'>): CupData {
  return { ...rest, notes: e.observed_notes, family: flavourFamily(e.observed_notes[0]), score: e.enjoyment }
}

export function cupScoreText(cup: CupData): string {
  return cup.score === null ? 'Enjoyment not rated' : `Enjoyment ${cup.score} of 10`
}

export function journalCup(e: JournalEntry): CupData {
  // The journal carries a sample's letter only inside "Sample A · session title".
  const label = e.origin === 'cupping' ? e.detail?.match(/^Sample (.*?) · /)?.[1] : null
  return cup(e, {
    key: `${e.source}-${e.id}`,
    href: entryHref(e),
    name: cupName(e, label),
    // Only a cupping sample can be on the table and not yet tasted.
    tasted: e.origin !== 'cupping' || wasTasted(e),
    archived: e.is_archived,
  })
}

export function sampleCup(t: Tasting): CupData {
  return cup(t, {
    key: `tasting-${t.id}`,
    href: `/journal/tastings/${t.id}`,
    name: cupName(t, t.sample_label),
    tasted: !t.cupping || wasTasted(t),
    archived: t.is_archived,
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
export function cuppingHeadline(title: string, samples: Tasting[]): string {
  const preferred = samples.find((t) => t.is_preferred)
  if (preferred) return `You preferred ${cupName(preferred, preferred.sample_label)}`
  const rated = samples.filter((t) => t.enjoyment !== null).sort((a, b) => b.enjoyment! - a.enjoyment!)
  if (rated.length > 1 && rated[0].enjoyment! > rated[1].enjoyment!) return `${cupName(rated[0], rated[0].sample_label)} scored highest`
  return title
}
