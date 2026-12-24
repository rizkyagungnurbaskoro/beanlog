import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { coffees, roasters } from '../../api/endpoints'
import type { Coffee, CoffeeSort } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { ErrorState, LoadingRows, StaleNotice } from '../../components/States'
import {
  activeFilters, applyFilters, byRegion, familyOf, FAMILIES, headline, libraryQuery, processCounts,
  readFilters, serverQuery, withChanges, without, type Filters,
} from './coffeeFilters'
import { CoffeeLine, ProcessMark } from './CoffeeLine'
import './coffees.css'

const SORTS: { value: CoffeeSort; label: string }[] = [
  { value: 'name', label: 'Name A–Z' },
  { value: '-created_at', label: 'Recently added' },
  { value: '-updated_at', label: 'Recently edited' },
  { value: '-enjoyment_rating', label: 'Your enjoyment' },
  { value: '-harvest_year', label: 'Newest harvest' },
]

export function LibraryPage() {
  const [params, setParams] = useSearchParams()
  const filters = readFilters(params)

  const list = useQuery({ ...libraryQuery(serverQuery(filters)), placeholderData: keepPreviousData })
  const facets = useQuery({ queryKey: ['coffees', 'facets'], queryFn: coffees.facets, staleTime: 60_000 })
  const roasterList = useQuery({
    queryKey: ['roasters', 'all-names'],
    queryFn: () => roasters.list({ status: 'all', limit: 200 }),
    staleTime: 60_000,
  })

  // The search box follows the address, so Back and a shared link fill it too.
  const [draft, setDraft] = useState(filters.q)
  const [seenQ, setSeenQ] = useState(filters.q)
  if (seenQ !== filters.q) {
    setSeenQ(filters.q)
    setDraft(filters.q)
  }

  /** Every chosen filter or search is a history entry, so Back undoes it. */
  function update(changes: Record<string, string | null>) {
    setParams(withChanges(params, { q: draft.trim(), ...changes }))
  }
  // The button used goes away with its filter; the headline says what is shown now.
  const heading = useRef<HTMLHeadingElement>(null)
  const [removals, setRemovals] = useState(0)
  useEffect(() => {
    if (removals > 0) heading.current?.focus()
  }, [removals])
  function remove(changes: Record<string, string | null>) {
    if ('q' in changes) setDraft('')
    update(changes)
    setRemovals((n) => n + 1)
  }
  function commitSearch() {
    if (draft.trim() !== filters.q) update({})
  }
  function submitSearch(event: FormEvent) {
    event.preventDefault()
    commitSearch()
  }

  const base = list.data
  const shown = base && applyFilters(base, filters)
  const roasterName = roasterList.data?.items.find((r) => r.id === filters.roaster)?.name
  const active = activeFilters(filters, roasterName)
  // While the next search loads, the previous result says nothing about it.
  const settled = shown && !(list.isPlaceholderData && shown.length === 0)
  const noMatch = settled && shown.length === 0 && active.length > 0

  // An empty default list is not an empty collection when everything is archived.
  const bare = Boolean(settled) && shown!.length === 0 && active.length === 0 && filters.status === 'active'
  const archive = useQuery({
    queryKey: ['coffees', { archivedCount: true }],
    queryFn: () => coffees.list({ status: 'archived', limit: 1 }),
    enabled: bare,
    networkMode: 'always',
  })
  const allArchived = bare && (archive.data?.total ?? 0) > 0

  // Opens by itself for a filter or sort inside it, and then stays as the user leaves it.
  const moreUsed = filters.roaster !== null || filters.country !== null || filters.favorite
    || filters.status !== 'active' || filters.sort !== 'name'
  const [moreOpen, setMoreOpen] = useState(moreUsed)
  const [seenMoreUsed, setSeenMoreUsed] = useState(moreUsed)
  if (seenMoreUsed !== moreUsed) {
    setSeenMoreUsed(moreUsed)
    if (moreUsed) setMoreOpen(true)
  }

  const title = !settled || list.isPlaceholderData || (bare && !archive.data)
    ? 'Coffees'
    : allArchived ? 'Every coffee is archived' : headline(shown.length, filters)

  return (
    <div className="coffees">
      <header className="coffees__head">
        <h1 ref={heading} tabIndex={-1} aria-live="polite">{title}</h1>
        <form className="field coffees__search" onSubmit={submitSearch} role="search">
          <label className="field__label" htmlFor="lib-q">Find by name, roaster, origin or note</label>
          <input
            id="lib-q"
            className="input"
            type="search"
            value={draft}
            maxLength={100}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitSearch}
          />
        </form>
      </header>

      {noMatch ? (
        <section className="coffees__nothing">
          {active.length > 1 && (
            <p>
              {active.length === 2 ? 'Two' : active.length} filters are on: {listed(active.map((a) => a.label))}. Take one off to see more.
            </p>
          )}
          <div className="coffees__actions">
            <Button variant="primary" onClick={() => remove(without())}>
              {active.length === 1 ? 'Clear the filter' : active.length === 2 ? 'Clear both filters' : 'Clear all filters'}
            </Button>
            {active.length === 2 && [active[1], active[0]].map((a) => (
              <Button key={a.key} variant="quiet" onClick={() => remove(without(a.key))}>Keep {a.label} only</Button>
            ))}
            {active.length > 2 && active.map((a) => (
              <Button key={a.key} variant="quiet" onClick={() => remove({ [a.key]: null })}>Remove {a.label}</Button>
            ))}
          </div>
          <div className="coffees__ghosts" aria-hidden="true"><span /><span /></div>
        </section>
      ) : (
        base && base.length > 0 && <Chips base={base} filters={filters} update={update} />
      )}

      <details className="coffees__more" open={moreOpen} onToggle={(e) => setMoreOpen(e.currentTarget.open)}>
        <summary>Sort and more filters</summary>
        <div className="coffees__fields">
          <div className="field">
            <label className="field__label" htmlFor="lib-sort">Sort</label>
            <select id="lib-sort" className="select" value={filters.sort} onChange={(e) => update({ sort: e.target.value === 'name' ? null : e.target.value })}>
              {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-roaster">Roaster</label>
            <select id="lib-roaster" className="select" value={filters.roaster ?? ''} onChange={(e) => update({ roaster: e.target.value })}>
              <option value="">All roasters</option>
              {roasterList.data?.items.map((r) => (
                <option key={r.id} value={r.id}>{r.name}{r.is_archived ? ' (archived)' : ''}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-country">Origin</label>
            <select id="lib-country" className="select" value={filters.country ?? ''} onChange={(e) => update({ country: e.target.value })}>
              <option value="">All origins</option>
              {facets.data?.countries.map((c) => <option key={c}>{c}</option>)}
            </select>
          </div>
          <label className="check">
            <input type="checkbox" checked={filters.favorite} onChange={(e) => update({ fav: e.target.checked ? '1' : null })} />
            Favorites only
          </label>
          <label className="check">
            <input type="checkbox" checked={filters.status !== 'active'} onChange={(e) => update({ status: e.target.checked ? 'all' : null })} />
            Include archived
          </label>
        </div>
      </details>

      {list.isError && base && (
        <StaleNotice title="The list may be out of date" error={list.error} onRetry={() => void list.refetch()} />
      )}

      {list.isError && !base ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !settled ? (
        <LoadingRows rows={6} label="Loading coffees" />
      ) : shown.length === 0 ? (
        allArchived ? (
          <section className="coffees__nothing">
            <div className="coffees__actions">
              <Button variant="primary" onClick={() => remove({ status: 'all' })}>
                Show archived coffees
              </Button>
              <ButtonLink to="/library/new">Add a coffee</ButtonLink>
            </div>
          </section>
        ) : bare && archive.isError ? (
          <ErrorState error={archive.error} onRetry={() => void archive.refetch()} />
        ) : bare && !archive.data ? (
          <LoadingRows rows={2} label="Loading coffees" />
        ) : bare && (
          <section className="coffees__nothing">
            <p>Start with the bag in front of you. Its name is enough, the rest can come later.</p>
            <div className="coffees__actions">
              <ButtonLink to="/library/new" variant="primary">Add your first coffee</ButtonLink>
            </div>
          </section>
        )
      ) : (
        <div aria-busy={list.isFetching || undefined}>
          {/* Regions only for the default order: any other sort runs through the whole list. */}
          {filters.sort === 'name' ? (
            byRegion(shown).map((group) => (
              <section key={group.region} className="coffees__group">
                <h2>{group.region}</h2>
                <Lines list={group.coffees} />
              </section>
            ))
          ) : (
            <section className="coffees__group">
              <h2 className="visually-hidden">Sorted coffees</h2>
              <Lines list={shown} />
            </section>
          )}
        </div>
      )}
    </div>
  )
}

const listed = (labels: string[]) => `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`

function Lines({ list }: { list: Coffee[] }) {
  return <ul className="coffees__lines">{list.map((c) => <CoffeeLine key={c.id} coffee={c} />)}</ul>
}

/** The flavour strip, then process and stock. Each is a toggle; counts are of the searched list. */
function Chips({ base, filters, update }: {
  base: Coffee[]
  filters: Filters
  update: (changes: Record<string, string | null>) => void
}) {
  const processes = processCounts(base)
  const chosen = filters.process?.toLowerCase()
  // A filter from a link stays visible, so it can be taken off.
  if (filters.process && !processes.some((p) => p.key === chosen)) {
    processes.push({ key: chosen!, label: filters.process, count: 0 })
  }
  const inStock = base.filter((c) => c.remaining_weight_mg > 0).length
  return (
    <>
      <p className="coffees__hint" id="flavour-hint">Filter by the first note you taste</p>
      <div className="flavour-strip" role="group" aria-labelledby="flavour-hint">
        {FAMILIES.map((family) => {
          const count = base.filter((c) => familyOf(c) === family.value).length
          const pressed = filters.flavour === family.value
          if (count === 0 && !pressed) return null
          return (
            <button
              key={family.value}
              type="button"
              aria-pressed={pressed}
              style={{ flexGrow: Math.max(1, count), background: `var(--flavour-${family.value})`, color: `var(--flavour-${family.value}-ink)` }}
              onClick={() => update({ flavour: pressed ? null : family.value })}
            >
              <span>{family.label}</span>{' '}
              <strong className="figure-type">{count}</strong>
            </button>
          )
        })}
      </div>
      <div className="coffees__chips">
        <div role="group" aria-label="Process">
          {processes.map((p) => (
            <button key={p.key} type="button" aria-pressed={chosen === p.key} onClick={() => update({ process: chosen === p.key ? null : p.label === 'Not recorded' ? p.key : p.label })}>
              <ProcessMark process={p.key} />
              {p.label} <span className="num">{p.count}</span>
            </button>
          ))}
        </div>
        <div role="group" aria-label="Stock">
          {([['in', 'On the shelf', inStock], ['out', 'None left', base.length - inStock]] as const).map(([value, label, count]) => (
            <button key={value} type="button" aria-pressed={filters.stock === value} onClick={() => update({ stock: filters.stock === value ? null : value })}>
              {label} <span className="num">{count}</span>
            </button>
          ))}
        </div>
      </div>
    </>
  )
}
