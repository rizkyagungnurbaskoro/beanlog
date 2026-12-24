// What happened at the cupping table: the last finished session side by side,
// and the one still on the table.
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { cupping, type Cupping, type CuppingStatus, type ProfileKey } from '../../api/sensory'
import { ButtonLink } from '../../components/Button'
import { ErrorState } from '../../components/States'
import { formatDate, formatGrams } from '../../lib/format'
import { CupCircle } from './Cup'
import { cuppingHeadline, cupScoreText, sampleCup, wasTasted } from './cups'
import { DIMENSION_LABELS } from './sensoryFormat'

const COMPARED: ProfileKey[] = ['sweetness', 'acidity', 'aftertaste', 'balance']

/** The newest session in this state that has samples. */
function useLatestSession(status: CuppingStatus) {
  const list = useQuery({ queryKey: ['cuppings', { status, limit: 10 }], queryFn: () => cupping.list({ status, limit: 10 }) })
  const id = list.data?.items.find((s) => s.sample_count > 0)?.id
  const session = useQuery({ queryKey: ['cupping', id], queryFn: () => cupping.get(id!), enabled: id !== undefined })
  const failed = list.isError ? list : session.isError ? session : null
  return { data: id === undefined ? undefined : session.data, failed }
}

export function FinishedCupping() {
  const { data, failed } = useLatestSession('completed')
  if (failed) return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} title="Could not load your last cupping" />
  return data ? <CuppingResult c={data} /> : null
}

export function UnfinishedCupping() {
  const { data, failed } = useLatestSession('draft')
  if (failed) return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} title="Could not load the unfinished cupping" />
  return data ? <CuppingOnTable c={data} /> : null
}

export function CuppingResult({ c }: { c: Cupping }) {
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
        {prep && `${prep}, `}{formatDate(c.held_at)}.
      </p>
      <div className="taste-result__scroll" role="region" aria-label={`${c.title}, side by side`} tabIndex={0}>
        <table className="taste-table">
          <thead>
            <tr>
              <th scope="col">Sample</th>
              {c.samples.map((t) => {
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

export function CuppingOnTable({ c }: { c: Cupping }) {
  const next = c.samples.find((t) => !wasTasted(t))
  const tasted = c.samples.filter(wasTasted).length
  return (
    <section className="taste-unfinished" aria-labelledby="unfinished-h">
      <h2 id="unfinished-h">Unfinished: {c.title}</h2>
      <p className="muted">
        {c.purpose && `${c.purpose} `}
        {tasted} of {c.samples.length} {c.samples.length === 1 ? 'cup' : 'cups'} tasted.
        {c.identity_hidden && ' Names stay hidden until you reveal them.'}
      </p>
      <ul className="taste-unfinished__cups">
        {c.samples.map((t) => {
          const cup = sampleCup(t)
          return (
            <li key={t.id}>
              <Link className="taste-unfinished__cup" to={cup.href}>
                <CupCircle cup={cup} />
                <span className="visually-hidden">{cup.name}. {cup.tasted ? cupScoreText(cup) : 'Not tasted yet'}. </span>
                <span className="cup-link__notes">{cup.tasted ? cup.notes[0] ?? 'No notes' : 'Not tasted'}</span>
              </Link>
            </li>
          )
        })}
      </ul>
      <div className="taste-actions">
        {next
          ? <ButtonLink variant="primary" to={`/journal/tastings/${next.id}/edit`}>Taste sample {next.sample_label}</ButtonLink>
          : <ButtonLink variant="primary" to={`/journal/cupping/${c.id}`}>Finish the session</ButtonLink>}
        {c.identity_hidden && <Link className="taste-link" to={`/journal/cupping/${c.id}`}>Reveal names</Link>}
      </div>
    </section>
  )
}
