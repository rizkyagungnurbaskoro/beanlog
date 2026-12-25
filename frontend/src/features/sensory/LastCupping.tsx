// What happened at the cupping table: the last finished session side by side,
// and the one still on the table.
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { cupping, type Cupping, type CuppingStatus, type ProfileKey } from '../../api/sensory'
import { ButtonLink } from '../../components/Button'
import { LoadingRows, StaleNotice } from '../../components/States'
import { formatDate, formatGrams } from '../../lib/format'
import { CupCircle } from './Cup'
import { latestSessionPage, REREAD, useConfirmed } from './cupSessions'
import { cuppingHeadline, cupScoreText, lettered, recordCup, sampleCup, shownLabel, wasTasted, whileRereading } from './cups'
import { DIMENSION_LABELS } from './sensoryFormat'

const COMPARED: ProfileKey[] = ['sweetness', 'acidity', 'aftertaste', 'balance']

/** The newest session in this state that has samples. */
function useLatestSession(status: CuppingStatus) {
  const list = useQuery({ queryKey: ['cuppings', 'latest', status], queryFn: () => latestSessionPage(status), ...REREAD })
  const id = list.data?.items.find((s) => s.sample_count > 0)?.id
  const session = useQuery({ queryKey: ['cupping', id], queryFn: () => cupping.get(id!), enabled: id !== undefined, ...REREAD })
  const failed = list.isError ? list : session.isError ? session : null
  const trusted = useConfirmed(session, ['cupping', id])
  // The list may be behind: a session it still calls a draft can have been completed since. A cached
  // draft says nothing until this page has read it; a completed one cannot go back.
  const invalidated = useQueryClient().getQueryState(['cupping', id])?.isInvalidated
  const checking = status === 'draft' && id !== undefined && !failed && (!session.isFetchedAfterMount || !!invalidated)
  const data = id === undefined || checking || session.data?.status !== status ? undefined : session.data
  return { data, checking, failed, rereading: !trusted, fetching: session.isFetching }
}

export function FinishedCupping() {
  const { data, failed } = useLatestSession('completed')
  if (failed) return <StaleNotice title="Could not load your last cupping" error={failed.error} onRetry={() => void failed.refetch()} />
  return data ? <CuppingResult c={data} /> : null
}

export function UnfinishedCupping() {
  const { data, checking, failed, rereading, fetching } = useLatestSession('draft')
  if (failed) return <StaleNotice title="Could not load the unfinished cupping" error={failed.error} onRetry={() => void failed.refetch()} />
  if (checking) return <LoadingRows rows={1} label="Loading the unfinished cupping" />
  return data ? <CuppingOnTable c={data} rereading={rereading} fetching={fetching} /> : null
}

export function CuppingResult({ c }: { c: Cupping }) {
  const samples = lettered(c.samples)
  const rows = COMPARED.filter((d) => c.samples.some((t) => t[d] !== null))
  const prep = [
    c.dose_mg !== null && c.water_mg !== null && `${formatGrams(c.dose_mg)} to ${formatGrams(c.water_mg)}`,
    c.water_temp_c !== null && `at ${c.water_temp_c} °C`,
  ].filter(Boolean).join(' ')
  return (
    <section className="taste-result" aria-labelledby="result-h">
      <h2 id="result-h">{cuppingHeadline(c.title, c.samples)}</h2>
      <p className="muted">
        {c.purpose && `${c.purpose} `}
        {prep && `${prep}, `}{formatDate(new Date(c.held_at).toLocaleDateString('en-CA', { timeZone: 'Asia/Jakarta' }))}.
      </p>
      <div className="taste-result__scroll" role="region" aria-label={`${c.title}, side by side`} tabIndex={0}>
        <table className="taste-table">
          <thead>
            <tr>
              <th scope="col">Sample</th>
              {samples.map((t) => {
                const cup = sampleCup(t)
                return (
                  <th key={t.id} scope="col">
                    <Link className="cup-link" to={cup.href}>
                      <CupCircle cup={cup} />
                      <span className="cup-link__name">{cup.name}</span>
                      <span className="visually-hidden">{cup.tasted ? cupScoreText(cup) : 'Not tasted yet'}. </span>
                      <span className="cup-link__notes">{cup.tasted ? cup.notes[0] ?? 'No notes' : 'Not tasted yet'}</span>
                    </Link>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d}>
                <th scope="row">{DIMENSION_LABELS[d]}</th>
                {c.samples.map((t) => (
                  <td key={t.id}>
                    {t[d] === null ? <span className="muted">Not assessed</span> : (
                      <>
                        {t[d]} of 5
                        <span className={`taste-meter${d === 'sweetness' ? ' taste-meter--lead' : ''}`} aria-hidden="true">
                          <span style={{ width: `${(t[d] / 5) * 100}%` }} />
                        </span>
                      </>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {c.conclusion && <p>You concluded: {c.conclusion}</p>}
      <Link className="taste-link" to={`/journal/cupping/${c.id}`}>Open {c.title}</Link>
    </section>
  )
}

export function CuppingOnTable({ c, rereading = false, fetching = false }: { c: Cupping; rereading?: boolean; fetching?: boolean }) {
  const samples = lettered(c.samples)
  const next = samples.find((t) => !wasTasted(t))
  // A cached "not tasted" may be out of date: no count or prompt rests on it until the session is read.
  const unsure = rereading || (fetching && !!next)
  const label = next && shownLabel(next)
  const tasted = c.samples.filter(wasTasted).length
  return (
    <section className="taste-unfinished" aria-labelledby="unfinished-h">
      <h2 id="unfinished-h">Unfinished: {c.title}</h2>
      <p className="muted">
        {c.purpose && `${c.purpose} `}
        {!unsure && `${tasted} of ${c.samples.length} ${c.samples.length === 1 ? 'cup' : 'cups'} tasted.`}
        {c.identity_hidden && ' Names stay hidden until you reveal them.'}
      </p>
      <ul className="taste-unfinished__cups">
        {samples.map((t) => {
          const cup = whileRereading(recordCup(t, !rereading && (!fetching || sampleCup(t).notes.length > 0)), rereading)
          return (
            <li key={t.id}>
              <Link className="taste-unfinished__cup" to={cup.href}>
                <CupCircle cup={cup} />
                <span className="visually-hidden">{cup.name}. {cup.tasted ? cupScoreText(cup) : cup.lookup ? 'Checking' : 'Not tasted yet'}. </span>
                <span className="cup-link__notes">{cup.lookup ? 'Loading' : cup.tasted ? cup.notes[0] ?? 'No notes' : 'Not tasted'}</span>
              </Link>
            </li>
          )
        })}
      </ul>
      <div className="taste-actions">
        <ButtonLink variant="primary" to={next && !unsure ? `/journal/tastings/${next.id}/edit` : `/journal/cupping/${c.id}`}>
          {unsure ? 'Open the session' : next ? (label ? `Taste sample ${label}` : 'Taste the next sample') : 'Finish the session'}
        </ButtonLink>
        {c.identity_hidden && <Link className="taste-link" to={`/journal/cupping/${c.id}`}>Reveal names</Link>}
      </div>
    </section>
  )
}
