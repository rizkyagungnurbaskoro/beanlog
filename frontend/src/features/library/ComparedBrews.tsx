import { useQuery } from '@tanstack/react-query'
import type { CSSProperties, ReactNode } from 'react'
import { Link } from 'react-router'
import type { Session } from '../../api/brewing'
import { ButtonLink } from '../../components/Button'
import { ErrorState, LoadingRows } from '../../components/States'
import { formatDate, todayISO } from '../../lib/format'
import { formatDuration } from '../brewing/brewFormat'
import { compareBrews, comparedQuery } from './brewComparison'

const missing = <span className="muted">Not recorded</span>

function Intensity({ value, tone }: { value: number | null | undefined; tone: 'sweetness' | 'acidity' }) {
  if (value === null || value === undefined) return missing
  return (
    <>
      <span className="compare__score">{value} of 5</span>
      <span className="compare__track" aria-hidden="true">
        <span className={`compare__fill compare__fill--${tone}`} style={{ width: `${value * 20}%` }} />
      </span>
    </>
  )
}

const ROWS: [string, (s: Session) => ReactNode][] = [
  ['Grind', (s) => (s.grind_setting ? <strong>{s.grind_setting}</strong> : missing)],
  ['Sweetness', (s) => <Intensity value={s.review?.sweetness} tone="sweetness" />],
  ['Acidity', (s) => <Intensity value={s.review?.acidity} tone="acidity" />],
  ['Time', (s) => (s.brew_time_s ? formatDuration(s.brew_time_s) : missing)],
  ['You tasted', (s) => (s.review?.observed_notes.length ? s.review.observed_notes.join(', ') : missing)],
  [
    'Enjoyment',
    (s) =>
      s.review?.enjoyment ? (
        <span className="compare__enjoyment figure-type">
          {s.review.enjoyment}
          <span className="visually-hidden"> of 10</span>
        </span>
      ) : missing,
  ],
]

/** Column heads in local dates; the time is added where two brews share a day. */
function brewDates(sessions: Session[]): string[] {
  const days = sessions.map((s) => todayISO(new Date(s.brewed_at)))
  const years = new Set(days.map((d) => d.slice(0, 4))).size > 1
  return sessions.map((s, i) => {
    const date = formatDate(days[i], { year: years })
    if (days.indexOf(days[i]) === days.lastIndexOf(days[i])) return date
    const time = new Date(s.brewed_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
    return `${date}, ${time}`
  })
}

/** What changed between brews: the finding, then the brews side by side, oldest first. */
export function BrewComparison({ coffeeId, brewHref }: { coffeeId: number; brewHref: string | null }) {
  const data = useQuery(comparedQuery(coffeeId))
  if (data.isPending) return <LoadingRows rows={5} label="Loading brews" />
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} title="Could not load your brews" />
  }
  const sessions = [...data.data.items].reverse()
  const { total } = data.data
  const { headline, note } = compareBrews(sessions)
  const dates = brewDates(sessions)
  const lastGrind = sessions.at(-1)?.grind_setting

  return (
    <section className="compare" aria-labelledby="compare-h">
      <h2 id="compare-h" className="compare__headline">{headline}</h2>
      {note && <p className="compare__note">{note}</p>}
      {total > sessions.length && (
        <p className="compare__note">
          The latest {sessions.length} of {total} brews.{' '}
          <Link className="link compare__all" to={`/lab/brews?coffee=${coffeeId}`}>See all {total}</Link>
        </p>
      )}

      {sessions.length > 0 && (
        // Roles are spelled out because the phone layout changes the table's display.
        <table role="table" className="compare__table" style={{ '--brews': sessions.length } as CSSProperties}>
          <caption className="visually-hidden">Your brews of this coffee, oldest first</caption>
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader" scope="col" className="compare__label">Brewed</th>
              {sessions.map((s, i) => (
                <th role="columnheader" scope="col" key={s.id}>
                  <Link to={`/lab/brews/${s.id}`} className="link-plain compare__date">{dates[i]}</Link>
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {ROWS.map(([label, cell]) => (
              <tr role="row" key={label}>
                <th role="rowheader" scope="row" className="compare__label">{label}</th>
                {sessions.map((s) => <td role="cell" key={s.id}>{cell(s)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {brewHref && (
        <div className="compare__actions">
          <ButtonLink to={brewHref} variant="primary">Brew this</ButtonLink>
          {lastGrind && <span className="muted">Your last grind setting was {lastGrind}</span>}
        </div>
      )}
    </section>
  )
}
