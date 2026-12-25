import { useQueries, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { cupping, tastings, type CuppingStatus, type CuppingSummary, type JournalEntry, type Tasting } from '../../api/sensory'
import { cupName, journalCup, lettered, plainSampleName, rowLabel, safeSampleLabel, sampleCode, sampleCup, type CupData, type Lettered } from './cups'

/**
 * A draft can turn blind in another tab or device, so these records are read again when a page shows
 * them and while it stays open. With the request itself this stays inside the 15 s freshness window.
 */
export const REREAD = { staleTime: 0, refetchInterval: 10_000, refetchIntervalInBackground: true, refetchOnWindowFocus: 'always' } as const

/** A re-read that has not answered by now leaves the last answer in doubt. */
const FRESH_MS = 14_000

/** The time as of the last answer to run out of date: renders again as each one does. */
function useClock(readAt: number[]): number {
  const [now, setNow] = useState(() => Date.now())
  const next = Math.min(...readAt.filter((t) => t > 0 && t + FRESH_MS > now).map((t) => t + FRESH_MS))
  useEffect(() => {
    if (!Number.isFinite(next)) return
    const timer = setTimeout(() => setNow(Date.now()), Math.max(0, next - Date.now()))
    return () => clearTimeout(timer)
  }, [next, now])
  return now
}

/**
 * True once the page has read the record itself and nothing has since put it in doubt.
 * A cached answer, however recent, is not proof that a sample may still be named.
 */
export function confirmed(
  q: { isFetchedAfterMount: boolean; fetchStatus: string; isError: boolean },
  state?: { isInvalidated: boolean },
): boolean {
  return q.isFetchedAfterMount && q.fetchStatus !== 'paused' && !q.isError && !state?.isInvalidated
}

/** For a polled query: confirmed, and read recently enough. The re-read itself is not doubt, or names would blink. */
export function useConfirmed(q: Parameters<typeof confirmed>[0] & { dataUpdatedAt: number }, key: QueryKey): boolean {
  const now = useClock([q.dataUpdatedAt])
  return confirmed(q, useQueryClient().getQueryState(key)) && now - q.dataUpdatedAt < FRESH_MS
}

export interface Looked { record: Lettered; trusted: boolean; failed: boolean; atVisit: boolean }

/**
 * The full records behind cups: they carry the stages a journal row lacks. `rows` with no note of
 * their own are looked up (a cupping sample with its session), plus every sample of `sessionIds`,
 * and the sessions of rows whose label cannot be printed, for the letter that stands in for it.
 */
export function useEntryRecords(rows: JournalEntry[], sessionIds: number[] = []) {
  const qc = useQueryClient()
  const bare = rows.filter((e) => e.source === 'tasting' && e.observed_notes.length === 0)
  const unprintable = rows.filter((e) => e.origin === 'cupping' && !safeSampleLabel(rowLabel(e)))
  const sessions = [...new Set([...sessionIds, ...[...bare, ...unprintable].flatMap((e) => (e.origin === 'cupping' && e.cupping ? [e.cupping.id] : []))])]
  const singles = bare.filter((e) => e.origin !== 'cupping').map((e) => e.id)
  const tables = useQueries({ queries: sessions.map((id) => ({ queryKey: ['cupping', id], queryFn: () => cupping.get(id), ...REREAD })) })
  // Read when the page opens, not polled: a tasting on its own cannot turn blind.
  const alone = useQueries({ queries: singles.map((id) => ({ queryKey: ['tasting', id], queryFn: () => tastings.get(id), staleTime: 0 })) })

  const now = useClock(tables.map((r) => r.dataUpdatedAt))
  const current = tables.map((r, i) => confirmed(r, qc.getQueryState(['cupping', sessions[i]])) && now - r.dataUpdatedAt < FRESH_MS)
  // While a record is read again, "untasted" or "no notes" may already be untrue: that is shown as loading.
  const settled = (record: Tasting, fetching: boolean) => !fetching || sampleCup(record).notes.length > 0

  const byId = new Map<number, Looked>()
  const fromSessions: Looked[] = []
  tables.forEach((r, i) => {
    for (const record of lettered(r.data?.samples ?? [])) {
      const hit = { record, trusted: current[i] && settled(record, r.isFetching), failed: r.isError, atVisit: !!r.data!.visit }
      byId.set(record.id, hit)
      if (sessionIds.includes(sessions[i])) fromSessions.push(hit)
    }
  })
  alone.forEach((r, i) => {
    if (!r.data) return
    const trusted = confirmed(r, qc.getQueryState(['tasting', singles[i]])) && settled(r.data, r.isFetching)
    byId.set(r.data.id, { record: r.data, trusted, failed: r.isError, atVisit: !!r.data.visit })
  })

  const all = [...tables, ...alone]
  const pending = all.some((r) => r.isPending)

  /** A journal row's cup. Without its record yet, it is never drawn as untasted or noteless. */
  function cupOf(e: JournalEntry): CupData {
    const found = e.source === 'tasting' ? byId.get(e.id) : undefined
    const wanted = bare.includes(e) && (e.origin !== 'cupping' || !!e.cupping)
    const cup = bare.includes(e) && found ? journalCup(e, found) : wanted ? { ...journalCup(e), lookup: pending ? 'loading' as const : 'failed' as const } : journalCup(e)
    const letter = found && !safeSampleLabel(rowLabel(e)) ? sampleCode(found.record) : null
    if (!letter) return cup
    return e.identity_hidden || found!.record.identity_hidden
      ? { ...cup, name: cupName({ ...e, identity_hidden: true }, letter), plainName: null }
      : { ...cup, plainName: plainSampleName(letter) }
  }

  return {
    cupOf,
    fromSessions,
    pending: tables.some((r) => r.isPending),
    failed: all.find((r) => r.isError),
    /** Some session here has not been read by this page, so its samples show their letters only. */
    rereading: !current.every(Boolean),
  }
}

const PAGE = 100

/** The newest page of sessions in this state that holds one with samples, or the last page. */
export async function latestSessionPage(status: CuppingStatus) {
  for (let offset = 0; ; offset += PAGE) {
    const page = await cupping.list({ status, limit: PAGE, offset })
    if (page.items.some((s) => s.sample_count > 0) || page.items.length === 0 || offset + PAGE >= page.total) return page
  }
}

/** The newest sessions held at a visit, reading on through older pages until there are enough cups. */
export async function visitSessions(cups: number): Promise<CuppingSummary[]> {
  const found: CuppingSummary[] = []
  let count = 0
  for (let offset = 0; ; offset += PAGE) {
    const page = await cupping.list({ limit: PAGE, offset })
    for (const s of page.items) {
      if (count < cups && s.visit && s.sample_count > 0) {
        found.push(s)
        count += s.sample_count
      }
    }
    if (count >= cups || page.items.length === 0 || offset + PAGE >= page.total) return found
  }
}
