import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { journal } from '../../api/sensory'
import type { Coffee } from '../../api/types'
import { ButtonLink } from '../../components/Button'
import { ErrorState, LoadingRows } from '../../components/States'
import { formatDate } from '../../lib/format'
import { EntryRow } from './parts'

/** The Sensory Journal as seen from one coffee. Brew reviews stay in the Brewing section
 *  (only counted here); the catalogue rating is the coffee's own and is never changed. */
export function CoffeeSensorySection({ coffee }: { coffee: Coffee }) {
  const data = useQuery({ queryKey: ['coffee-sensory', coffee.id], queryFn: () => journal.coffee(coffee.id) })
  return (
    <section className="record-block" aria-labelledby="sensory-h">
      <div className="record-block__head">
        <h2 id="sensory-h">Tastings</h2>
        <span className="coffee-brew__actions">
          <ButtonLink size="sm" variant="primary" to={`/journal/new?coffee=${coffee.id}`}>Add a tasting</ButtonLink>
          <ButtonLink size="sm" to={`/journal/compare?coffee=${coffee.id}`}>Compare</ButtonLink>
        </span>
      </div>
      {data.isPending ? <LoadingRows rows={2} label="Loading tastings" /> : data.isError ? (
        <ErrorState error={data.error} onRetry={() => void data.refetch()} title="Could not load tastings" />
      ) : (
        <>
          {data.data.entries.length === 0 && data.data.brew_review_count === 0 ? (
            <p className="muted">No tastings yet. Add one from a café, a roastery or a cupping — or review a brew in the Brewing Lab.</p>
          ) : (
            <>
              {data.data.observed_notes.length > 0 && (
                <div style={{ marginBottom: 12 }}>
                  <p className="muted" style={{ fontSize: 'var(--text-sm)', marginBottom: 6 }}>What you noticed, across all records (number of entries):</p>
                  <ul className="sx-notes" aria-label="Your observed notes">
                    {data.data.observed_notes.map((n) => <li key={n.label} className="sx-note">{n.label} <span className="muted num">{n.count}</span></li>)}
                  </ul>
                </div>
              )}
              {data.data.enjoyment_history.length > 1 && (
                <p className="muted" style={{ fontSize: 'var(--text-sm)', marginBottom: 12 }}>
                  Enjoyment over time: {data.data.enjoyment_history.map((h) => `${h.enjoyment} (${formatDate(h.tasted_at, { year: false })})`).join(' → ')}
                </p>
              )}
              {data.data.entries.length > 0 && <ul className="sx-entries">{data.data.entries.map((e) => <EntryRow key={`${e.source}-${e.id}`} e={e} />)}</ul>}
              <p className="muted" style={{ fontSize: 'var(--text-sm)', marginTop: 8 }}>
                {data.data.brew_review_count > 0 && <>{data.data.brew_review_count} brew {data.data.brew_review_count === 1 ? 'review is' : 'reviews are'} under Brewing. </>}
                <Link className="link" to={`/journal?coffee=${coffee.id}`}>All journal entries for this coffee</Link>
              </p>
              {(data.data.visits.length > 0 || data.data.cupping.length > 0) && (
                <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
                  {data.data.visits.length > 0 && <>Tasted at {data.data.visits.map((v, i) => <span key={v.id}>{i > 0 && ', '}<Link className="link" to={`/explore/${v.id}`}>{v.name}</Link></span>)}. </>}
                  {data.data.cupping.length > 0 && <>Cupped in {data.data.cupping.map((c, i) => <span key={c.id}>{i > 0 && ', '}<Link className="link" to={`/journal/cupping/${c.id}`}>{c.name}</Link></span>)}.</>}
                </p>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}
