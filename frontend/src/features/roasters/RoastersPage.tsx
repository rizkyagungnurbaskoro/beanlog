import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { roasters, type RoasterQuery } from '../../api/endpoints'
import { ButtonLink } from '../../components/Button'
import { Icon, PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import './roasters.css'

const PAGE = 40

export function RoastersPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const query: RoasterQuery = {
    q: params.get('q') ?? undefined,
    is_favorite: params.get('fav') === '1' ? true : undefined,
    status: params.get('archived') === '1' ? 'all' : 'active',
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['roasters', query], queryFn: () => roasters.list(query), placeholderData: keepPreviousData })
  const [q, setQ] = useState(params.get('q') ?? '')

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in changes)) next.delete('offset')
    setParams(next, { replace: true })
  }
  const filtered = params.has('q') || params.has('fav') || params.has('archived')

  return (
    <>
      <PageHeader
        eyebrow="Roasters"
        title="Who roasted it"
        actions={<ButtonLink to="/roasters/new" variant="primary"><Icon name="plus" size={16} /> Add roaster</ButtonLink>}
      >
        Roasters you have bought from or want to try.
      </PageHeader>
      <section className="filters">
        <form className="filters__row" role="search" onSubmit={(e: FormEvent) => { e.preventDefault(); update({ q: q.trim() || null }) }}>
          <div className="field filters__search">
            <label className="field__label" htmlFor="r-q">Search roasters</label>
            <input id="r-q" className="input" type="search" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => update({ q: q.trim() || null })} placeholder="Name, city, country, notes" />
          </div>
        </form>
        <div className="filters__toggles">
          <label className="check"><input type="checkbox" checked={params.get('fav') === '1'} onChange={(e) => update({ fav: e.target.checked ? '1' : null })} /> Favorites only</label>
          <label className="check"><input type="checkbox" checked={params.get('archived') === '1'} onChange={(e) => update({ archived: e.target.checked ? '1' : null })} /> Include archived</label>
        </div>
      </section>
      {list.isPending ? (
        <LoadingRows rows={5} label="Loading roasters" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        filtered ? (
          <EmptyState title="No roasters match">Try a different search or clear the filters.</EmptyState>
        ) : (
          <EmptyState title="No roasters yet" action={<ButtonLink to="/roasters/new" variant="primary">Add a roaster</ButtonLink>}>
            Add the roasters behind your coffees. You can also create one while registering a coffee.
          </EmptyState>
        )
      ) : (
        <>
          <ul className="roaster-list">
            {list.data.items.map((r) => (
              <li key={r.id} className={r.is_archived ? 'is-archived' : undefined}>
                <Link to={`/roasters/${r.id}`} className="link-plain roaster-list__name">{r.name}</Link>
                <span className="muted">{[r.city, r.country].filter(Boolean).join(', ') || 'Location not recorded'}</span>
                <span className="roaster-list__flags">
                  {r.is_favorite && <span className="roaster-fav"><Icon name="heart" filled size={14} /> Favorite</span>}
                  {r.is_archived && <span className="muted">Archived</span>}
                </span>
              </li>
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </>
      )}
    </>
  )
}
