import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { coffees, roasters } from '../../api/endpoints'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { CoffeeCard } from '../library/CoffeeCard'
import '../library/library.css'
import '../roasters/roasters.css'

export function SearchPage() {
  const [params] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const coffeeHits = useQuery({ queryKey: ['coffees', { search: q }], queryFn: () => coffees.list({ q, status: 'all', limit: 24 }), enabled: q.length > 0 })
  const roasterHits = useQuery({ queryKey: ['roasters', { search: q }], queryFn: () => roasters.list({ q, status: 'all', limit: 20 }), enabled: q.length > 0 })

  if (!q) {
    return (
      <>
        <PageHeader eyebrow="Search" title="Search the archive" />
        <EmptyState title="Type in the search box">Search matches coffee names, roasters, origins, producers, processes, varieties and roaster tasting notes.</EmptyState>
      </>
    )
  }
  const loading = coffeeHits.isPending || roasterHits.isPending
  const none = coffeeHits.data?.total === 0 && roasterHits.data?.total === 0
  return (
    <>
      <PageHeader eyebrow="Search" title={`“${q}”`}>
        {coffeeHits.data && roasterHits.data && (
          <span className="num">{coffeeHits.data.total} coffees · {roasterHits.data.total} roasters, archived included</span>
        )}
      </PageHeader>
      {loading ? (
        <LoadingRows rows={4} label="Searching" />
      ) : coffeeHits.isError || roasterHits.isError ? (
        <ErrorState error={coffeeHits.error ?? roasterHits.error} onRetry={() => { void coffeeHits.refetch(); void roasterHits.refetch() }} />
      ) : none ? (
        <EmptyState title="Nothing matches" action={<Link className="link" to="/library/new">Register a new coffee</Link>}>
          Every word must match something. Try fewer or different words.
        </EmptyState>
      ) : (
        <div className="stack">
          {roasterHits.data && roasterHits.data.items.length > 0 && (
            <section aria-labelledby="sr-r">
              <div className="section-title"><h2 id="sr-r">Roasters</h2></div>
              <ul className="roaster-list">
                {roasterHits.data.items.map((r) => (
                  <li key={r.id}>
                    <Link to={`/roasters/${r.id}`} className="link-plain roaster-list__name">{r.name}</Link>
                    <span className="muted">{[r.city, r.country].filter(Boolean).join(', ') || '—'}</span>
                    <span className="muted">{r.is_archived ? 'Archived' : ''}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {coffeeHits.data && coffeeHits.data.items.length > 0 && (
            <section aria-labelledby="sr-c">
              <div className="section-title">
                <h2 id="sr-c">Coffees</h2>
                {coffeeHits.data.total > coffeeHits.data.items.length && (
                  <Link className="link" to={`/library?q=${encodeURIComponent(q)}&status=all`}>All {coffeeHits.data.total} in the library</Link>
                )}
              </div>
              <ul className="catalogue">{coffeeHits.data.items.map((c) => <li key={c.id}><CoffeeCard coffee={c} /></li>)}</ul>
            </section>
          )}
        </div>
      )}
    </>
  )
}
