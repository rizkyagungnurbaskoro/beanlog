import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { coffees, roasters, type CoffeeQuery } from '../../api/endpoints'
import type { ArchiveStatus, CoffeeSort } from '../../api/types'
import { ButtonLink } from '../../components/Button'
import { Icon, PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { CoffeeCard, CoffeeRow } from './CoffeeCard'

const PAGE = 24

const SORTS: { value: CoffeeSort; label: string }[] = [
  { value: 'name', label: 'Name A–Z' },
  { value: '-created_at', label: 'Recently added' },
  { value: '-updated_at', label: 'Recently edited' },
  { value: '-enjoyment_rating', label: 'Your enjoyment' },
  { value: '-harvest_year', label: 'Newest harvest' },
]

export function LibraryPage() {
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'list' ? 'list' : 'grid'
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const status = (params.get('status') as ArchiveStatus | null) ?? 'active'
  const stock = params.get('stock')
  const query: CoffeeQuery = {
    q: params.get('q') ?? undefined,
    roaster_id: params.get('roaster') ? Number(params.get('roaster')) : undefined,
    country: params.get('country') ?? undefined,
    process: params.get('process') ?? undefined,
    is_favorite: params.get('fav') === '1' ? true : undefined,
    in_stock: stock === 'in' ? true : stock === 'out' ? false : undefined,
    status,
    sort: (params.get('sort') as CoffeeSort | null) ?? 'name',
    limit: PAGE,
    offset,
  }

  const list = useQuery({ queryKey: ['coffees', query], queryFn: () => coffees.list(query), placeholderData: keepPreviousData })
  const facets = useQuery({ queryKey: ['coffees', 'facets'], queryFn: coffees.facets, staleTime: 60_000 })
  const roasterList = useQuery({
    queryKey: ['roasters', 'all-names'],
    queryFn: () => roasters.list({ status: 'all', limit: 200 }),
    staleTime: 60_000,
  })

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in changes)) next.delete('offset')
    setParams(next, { replace: true })
  }

  const [search, setSearch] = useState(params.get('q') ?? '')
  function submitSearch(event: FormEvent) {
    event.preventDefault()
    update({ q: search.trim() || null })
  }

  const filtered = ['q', 'roaster', 'country', 'process', 'fav', 'stock'].some((k) => params.has(k)) || status !== 'active'
  const data = list.data

  return (
    <>
      <PageHeader
        eyebrow="Coffee library"
        title="The archive"
        actions={
          <ButtonLink to="/library/new" variant="primary">
            <Icon name="plus" size={16} /> Add coffee
          </ButtonLink>
        }
      >
        Every coffee you have bought, tried or want to try. Bags and stock are tracked per coffee.
      </PageHeader>

      <section className="filters" aria-label="Search and filters">
        <form className="filters__row" onSubmit={submitSearch} role="search">
          <div className="field filters__search">
            <label className="field__label" htmlFor="lib-q">
              Search the library
            </label>
            <input
              id="lib-q"
              className="input"
              type="search"
              value={search}
              maxLength={100}
              placeholder="Name, roaster, origin, producer, tasting note…"
              onChange={(e) => setSearch(e.target.value)}
              onBlur={() => {
                if ((params.get('q') ?? '') !== search.trim()) update({ q: search.trim() || null })
              }}
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-roaster">Roaster</label>
            <select id="lib-roaster" className="select" value={params.get('roaster') ?? ''} onChange={(e) => update({ roaster: e.target.value })}>
              <option value="">All roasters</option>
              {roasterList.data?.items.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                  {r.is_archived ? ' (archived)' : ''}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-country">Origin</label>
            <select id="lib-country" className="select" value={params.get('country') ?? ''} onChange={(e) => update({ country: e.target.value })}>
              <option value="">All origins</option>
              {facets.data?.countries.map((c) => <option key={c}>{c}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-process">Process</label>
            <select id="lib-process" className="select" value={params.get('process') ?? ''} onChange={(e) => update({ process: e.target.value })}>
              <option value="">All processes</option>
              {facets.data?.processes.map((p) => <option key={p}>{p}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-sort">Sort</label>
            <select id="lib-sort" className="select" value={query.sort} onChange={(e) => update({ sort: e.target.value === 'name' ? null : e.target.value })}>
              {SORTS.map((s) => (
                <option key={s.value} value={s.value}>{s.label}</option>
              ))}
            </select>
          </div>
        </form>
        <div className="filters__meta">
          <div className="filters__toggles">
            <div className="segmented" role="group" aria-label="Stock">
              {[
                { v: null, label: 'All' },
                { v: 'in', label: 'In stock' },
                { v: 'out', label: 'Not in stock' },
              ].map((o) => (
                <button key={o.label} type="button" aria-pressed={stock === o.v} onClick={() => update({ stock: o.v })}>
                  {o.label}
                </button>
              ))}
            </div>
            <label className="check">
              <input type="checkbox" checked={params.get('fav') === '1'} onChange={(e) => update({ fav: e.target.checked ? '1' : null })} />
              Favorites only
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={status !== 'active'}
                onChange={(e) => update({ status: e.target.checked ? 'all' : null })}
              />
              Include archived
            </label>
          </div>
          <div className="filters__toggles">
            {data && (
              <span className="num" aria-live="polite">
                {data.total} {data.total === 1 ? 'coffee' : 'coffees'}
              </span>
            )}
            {filtered && (
              <button type="button" className="btn btn--quiet btn--sm" onClick={() => { setSearch(''); setParams(view === 'list' ? { view: 'list' } : {}, { replace: true }) }}>
                Clear filters
              </button>
            )}
            <div className="segmented" role="group" aria-label="Layout">
              <button type="button" aria-pressed={view === 'grid'} onClick={() => update({ view: null, offset: String(offset) })}>
                <Icon name="grid" size={15} />
                <span className="visually-hidden">Catalogue grid</span>
              </button>
              <button type="button" aria-pressed={view === 'list'} onClick={() => update({ view: 'list', offset: String(offset) })}>
                <Icon name="list" size={15} />
                <span className="visually-hidden">Compact list</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      {list.isPending ? (
        <LoadingRows rows={6} label="Loading coffees" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : data && data.items.length === 0 ? (
        filtered ? (
          <EmptyState title="No coffees match these filters">Try a broader search, or clear the filters.</EmptyState>
        ) : (
          <EmptyState
            title="The archive is empty"
            action={<ButtonLink to="/library/new" variant="primary">Register your first coffee</ButtonLink>}
          >
            Start with the bag in front of you: its name and roaster are enough. Origin, process and tasting notes can come later.
          </EmptyState>
        )
      ) : data ? (
        <div aria-busy={list.isFetching || undefined}>
          {view === 'grid' ? (
            <ul className="catalogue">
              {data.items.map((c) => (
                <li key={c.id}>
                  <CoffeeCard coffee={c} />
                </li>
              ))}
            </ul>
          ) : (
            <div className="table-scroll panel">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">No.</th>
                    <th scope="col">Coffee</th>
                    <th scope="col">Origin</th>
                    <th scope="col">Process</th>
                    <th scope="col" className="hide-sm">Variety</th>
                    <th scope="col" className="r">On hand</th>
                    <th scope="col" className="r"><span className="visually-hidden">Favorite</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((c) => (
                    <CoffeeRow key={c.id} coffee={c} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pagination total={data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </div>
      ) : null}
    </>
  )
}
