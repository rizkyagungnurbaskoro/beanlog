import { INTENSITIES, type Context, type IntensityKey, type JournalContext, type JournalEntry, type Origin, type ProfileKey, type VisitKind } from '../../api/sensory'
import type { QueryClient } from '@tanstack/react-query'
import { formatDate } from '../../lib/format'

export const CONTEXT_LABELS: Record<JournalContext, string> = {
  brew: 'Brewing Lab', home: 'Home', cafe: 'Café', roastery: 'Roastery', cupping: 'Cupping', event: 'Event', other: 'Other',
}

export const ORIGIN_LABELS: Record<Origin, string> = { brew: 'Brew review', tasting: 'Tasting', cupping: 'Cupping sample', visit: 'Visit tasting', history: 'Brew history' }

export const VISIT_KIND_LABELS: Record<VisitKind, string> = {
  roastery: 'Roastery', cafe: 'Café', festival: 'Festival', cupping_event: 'Cupping event', other: 'Other',
}

export const DIMENSION_LABELS: Record<ProfileKey, string> = {
  aroma: 'Aroma', sweetness: 'Sweetness', acidity: 'Acidity', body: 'Body', clarity: 'Clarity',
  bitterness: 'Bitterness', astringency: 'Astringency', aftertaste: 'Aftertaste', balance: 'Balance',
}

export const INTENSITY_WORDS = ['not perceived', 'faint', 'light', 'moderate', 'strong', 'very strong']

export const BALANCE_WORDS = ['', 'disjointed', 'uneven', 'fair', 'harmonious', 'seamless']

export const STAGE_SUGGESTIONS = ['hot', 'warm', 'cool']

export const SCALE_NOTE =
  'Intensity is how much of something you noticed (0 = not perceived, 5 = very intense) — more is not better. ' +
  'Balance is your own judgement of how well it fits together. Enjoyment is how much you liked it. ' +
  'Leave anything you did not assess empty: empty means unknown, not zero.'

/** "Unidentified coffee" is honest: the record exists, the coffee is unknown. */
export function entryName(e: Pick<JournalEntry, 'coffee' | 'coffee_label' | 'identity_hidden'>): string {
  if (e.identity_hidden) return 'Hidden sample'
  return e.coffee?.name ?? e.coffee_label ?? 'Unidentified coffee'
}

export function entryHref(e: Pick<JournalEntry, 'source' | 'id'> & { detail?: string | null }): string {
  if (e.source === 'brew') return `/lab/brews/${e.id}`
  // Phase 7C: brews recorded outside the ledger live with their provenance in the Brewing Lab.
  if (e.source === 'observation') return e.detail?.includes('Brew Bench') ? '/lab/imported' : '/lab/mobile'
  return `/journal/tastings/${e.id}`
}

export function whenText(iso: string, timeKnown: boolean): string {
  if (!timeKnown) return formatDate(iso)
  return new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function hasProfile(v: Partial<Record<ProfileKey, number | null>>): boolean {
  return [...INTENSITIES, 'balance' as const].some((d) => v[d] !== null && v[d] !== undefined)
}

export function normalizeNote(raw: string): string {
  return raw.replace(/\s+/g, ' ').trim()
}

export function contextOptions(includeCupping = false): Context[] {
  return (['home', 'cafe', 'roastery', 'event', 'other', ...(includeCupping ? ['cupping'] : [])] as Context[])
}

export type Assessment = Record<IntensityKey | 'balance' | 'enjoyment', number | null>

export function invalidateSensory(qc: QueryClient) {
  for (const key of ['journal', 'journal-summary', 'tasting', 'cupping', 'cuppings', 'visit', 'visits', 'coffee-sensory', 'descriptors', 'compare', 'intel']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
}
