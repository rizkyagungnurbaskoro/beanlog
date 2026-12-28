import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent, type MouseEvent, type FocusEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { coffees, roasters } from '../../api/endpoints'
import type { Coffee } from '../../api/types'
import { HeaderLinks } from '../../app/HeaderLinks'
import { COFFEE_PAGES } from '../../app/sections'
import { Button, ButtonLink } from '../../components/Button'
import { ErrorState, LoadingRows, StaleNotice } from '../../components/States'
import {
  activeFilters, applyFilters, byRegion, familyOf, FAMILIES, foldAscii, headline, libraryQuery, NO_PROCESS, processCounts, processKey,
  readFilters, serverQuery, SORTS, tellApart, withChanges, without, type Filters,
} from './coffeeFilters'
import { CoffeeLine, ProcessMark } from './CoffeeLine'
import './coffees.css'

export function LibraryPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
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

  // Filtering changes the address, not the page: the view and the focused control stay where they are.
  const stay = { preventScrollReset: true }
  /**
   * Every chosen filter and search is a history entry of its own, so Back undoes them in turn: a search
   * still unapplied goes in first.
   */
  async function update(changes: Record<string, string | null>, typed = draft.trim()) {
    let from = params
    if (typed !== filters.q && !('q' in changes)) {
      from = withChanges(params, { q: typed })
      await navigate({ search: from.toString() }, stay)
    }
    if (Object.keys(changes).length > 0) await navigate({ search: withChanges(from, changes).toString() }, stay)
  }
  // A button that goes away with its own click hands focus to the headline, which says what is shown now.
  const heading = useRef<HTMLHeadingElement>(null)
  const [removals, setRemovals] = useState(0)
  // That focus blurs a search box still showing the draft of an earlier render. The button's own change
  // is already on its way, so this blur must not apply a search on top of it.
  const movingFocus = useRef(false)
  useEffect(() => {
    if (removals === 0) return
    movingFocus.current = true
    heading.current?.focus()
    movingFocus.current = false
  }, [removals])
  /** A button acts on the filters it names, so an unapplied search edit is dropped, not applied. */
  function remove(changes: Record<string, string | null>) {
    setDraft('q' in changes ? '' : filters.q)
    void update(changes, filters.q)
    setRemovals((n) => n + 1)
  }
  /** Turning the last filter off an empty collection swaps the chips for the first-coffee action. */
  function choose(changes: Record<string, string | null>) {
    const next = readFilters(withChanges(params, { q: draft.trim(), ...changes }))
    // So does turning off a process chip that only the address put there.
    const { process } = filters
    const linkedOnly = process !== null && next.process === null
      && !base?.some((c) => processKey(c.process) === processKey(process))
    if (linkedOnly || (base?.length === 0 && activeFilters(next).length === 0)) setRemovals((n) => n + 1)
    void update(changes)
  }
  /**
   * With an unapplied search typed, a press must not leave the box first: leaving commits the search, and
   * the list or buttons that change with it would take the press's target away before the click.
   */
  function keepFocus(event: MouseEvent) {
    if (draft.trim() !== filters.q) event.preventDefault()
  }
  /**
   * Opening a coffee with an unapplied search typed: the search becomes a history entry first, so Back
   * returns to it. A click meant for a new tab or window is left to the browser.
   */
  async function openCoffee(event: MouseEvent, to: string) {
    if (draft.trim() === filters.q || event.button !== 0
      || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    await navigate({ search: withChanges(params, { q: draft.trim() }).toString() }, stay)
    await navigate(to)
  }
  function commitSearch() {
    if (draft.trim() !== filters.q) void update({})
  }
  function submitSearch(event: FormEvent) {
    event.preventDefault()
    commitSearch()
  }

  const base = list.data
  const shown = base && applyFilters(base, filters)
  const apart = tellApart(base ?? [])
  // A shared link can name a roaster beyond the first 200, or one the list could not load.
  const listedRoaster = roasterList.data?.items.find((r) => r.id === filters.roaster)
  const linkedRoaster = useQuery({
    queryKey: ['roaster', filters.roaster],
    queryFn: () => roasters.get(filters.roaster!),
    enabled: filters.roaster !== null && !listedRoaster && !roasterList.isPending,
  })
  const linkedName = linkedRoaster.data?.name ?? `Roaster ${filters.roaster}`
  const active = activeFilters(filters, listedRoaster?.name ?? linkedName)
  const country = filters.country && (
    facets.data?.countries.find((c) => foldAscii(c) === foldAscii(filters.country!)) ?? filters.country
  )
  // While the next search loads, the previous result says nothing about it.
  const settled = shown && !list.isPlaceholderData
  const noMatch = settled && shown.length === 0 && active.length > 0

  /**
   * Leaving the box applies the search. Not when tabbing on to a control while a button names the applied
   * search (two or more filters, nothing matching): applying would rename it before a keyboard got there.
   * A click on the page itself focuses `main`, which is not a control.
   */
  function leaveSearch(event: FocusEvent) {
    if (movingFocus.current) return
    const toControl = (event.relatedTarget as HTMLElement | null)?.tabIndex
    const named = noMatch && filters.q && active.length > 1
    if (!(named && toControl !== undefined && toControl >= 0)) commitSearch()
  }

  // "Keep Archived only" would not say which filter goes, so the archive one is removed by name.
  const keepEither = active.length === 2 && !active.some((a) => a.key === 'status')

  // An empty default list is not an empty collection when everything is archived.
  const bare = Boolean(settled) && shown!.length === 0 && active.length === 0 && filters.status !== 'archived'
  // Only the default list leaves archived coffees out.
  const mayBeArchived = bare && filters.status === 'active'
  const archive = useQuery({
    queryKey: ['coffees', { archivedCount: true }],
    queryFn: () => coffees.list({ status: 'archived', limit: 1 }),
    enabled: mayBeArchived,
    networkMode: 'always',
  })
  const allArchived = mayBeArchived && (archive.data?.total ?? 0) > 0

  // Opens by itself for a filter or sort inside it, and then stays as the user leaves it.
  const moreUsed = filters.roaster !== null || filters.country !== null || filters.favorite
    || filters.status !== 'active' || filters.sort !== 'name'
  const [moreOpen, setMoreOpen] = useState(moreUsed)
  const [seenMoreUsed, setSeenMoreUsed] = useState(moreUsed)
  if (seenMoreUsed !== moreUsed) {
    setSeenMoreUsed(moreUsed)
    if (moreUsed) setMoreOpen(true)
  }

  const title = !settled || (mayBeArchived && !archive.data)
    ? 'Coffees'
    : allArchived ? 'Every coffee is archived' : headline(shown.length, filters)

  return (
    <div className="coffees">
      <header className="coffees__head">
        <h1 ref={heading} tabIndex={-1} aria-live="polite">{title}</h1>
        <HeaderLinks {...COFFEE_PAGES} />
        <form className="field coffees__search" onSubmit={submitSearch} role="search">
          <label className="field__label" htmlFor="lib-q">Find by name, roaster, origin or note</label>
          <input
            id="lib-q"
            className="input"
            type="search"
            value={draft}
            maxLength={100}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={leaveSearch}
          />
        </form>
      </header>

      {noMatch && (
        <section key="nothing" className="coffees__nothing">
          {active.length > 1 && (
            <p>
              {active.length === 2 ? 'Two' : active.length} filters are on: {listed(active.map((a) => a.label))}. Take one off to see more.
            </p>
          )}
          <div className="coffees__actions" onMouseDown={keepFocus}>
            <Button variant="primary" onClick={() => remove(without(active))}>
              {active.length === 1 ? 'Clear the filter' : active.length === 2 ? 'Clear both filters' : 'Clear all filters'}
            </Button>
            {keepEither && [active[1], active[0]].map((a) => (
              <Button key={a.key} variant="quiet" onClick={() => remove(without(active, a.key))}>Keep {a.label} only</Button>
            ))}
            {active.length > 1 && !keepEither && active.map((a) => (
              <Button key={a.key} variant="quiet" onClick={() => remove({ [a.key]: null })}>
                {a.key === 'status' ? 'Remove the archive filter' : `Remove ${a.label}`}
              </Button>
            ))}
          </div>
          <div className="coffees__ghosts" aria-hidden="true"><span /><span /></div>
        </section>
      )}

      {/* Recovery reads before the full strip; the key keeps a pressed chip mounted when it leaves no matches. */}
      {base && !bare && <Chips key="filters" base={base} filters={filters} counted={!list.isPlaceholderData} choose={choose} keepFocus={keepFocus} />}

      <details className="coffees__more" open={moreOpen} onToggle={(e) => setMoreOpen(e.currentTarget.open)}>
        <summary onMouseDown={keepFocus}>Sort and more filters</summary>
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
              {filters.roaster !== null && !listedRoaster && <option value={filters.roaster}>{linkedName}</option>}
              {roasterList.data?.items.map((r) => (
                <option key={r.id} value={r.id}>{r.name}{r.is_archived ? ' (archived)' : ''}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="lib-country">Origin</label>
            <select id="lib-country" className="select" value={country ?? ''} onChange={(e) => update({ country: e.target.value })}>
              <option value="">All origins</option>
              {country && !facets.data?.countries.includes(country) && <option>{country}</option>}
              {facets.data?.countries.map((c) => <option key={c}>{c}</option>)}
            </select>
          </div>
          <label className="check" onMouseDown={keepFocus}>
            <input type="checkbox" checked={filters.favorite} onChange={(e) => update({ fav: e.target.checked ? '1' : null })} />
            Favorites only
          </label>
          <label className="check" onMouseDown={keepFocus}>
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
            <div className="coffees__actions" onMouseDown={keepFocus}>
              <Button variant="primary" onClick={() => remove({ status: 'all' })}>
                Show archived coffees
              </Button>
              <ButtonLink to="/library/new">Add a coffee</ButtonLink>
            </div>
          </section>
        ) : mayBeArchived && archive.isError && !archive.data ? (
          <ErrorState error={archive.error} onRetry={() => void archive.refetch()} />
        ) : mayBeArchived && !archive.data ? (
          <LoadingRows rows={2} label="Loading coffees" />
        ) : bare && (
          <section className="coffees__nothing">
            <p>Start with the bag in front of you. Its name is enough, the rest can come later.</p>
            <div className="coffees__actions" onMouseDown={keepFocus}>
              <ButtonLink to="/library/new" variant="primary">Add your first coffee</ButtonLink>
            </div>
          </section>
        )
      ) : (
        <div aria-busy={list.isFetching || undefined} onMouseDown={keepFocus}>
          {/* Regions only for the default order: any other sort runs through the whole list. */}
          {filters.sort === 'name' ? (
            byRegion(shown).map((group) => (
              <section key={group.region} className="coffees__group">
                <h2>{group.region}</h2>
                <Lines list={group.coffees} apart={apart} open={openCoffee} />
              </section>
            ))
          ) : (
            <section className="coffees__group">
              <h2 className="visually-hidden">Sorted coffees</h2>
              <Lines list={shown} apart={apart} open={openCoffee} />
            </section>
          )}
        </div>
      )}
    </div>
  )
}

const listed = (labels: string[]) => `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`

function Lines({ list, apart, open }: {
  list: Coffee[]
  apart: Map<number, string[]>
  open: (event: MouseEvent, to: string) => void
}) {
  return <ul className="coffees__lines">{list.map((c) => <CoffeeLine key={c.id} coffee={c} apart={apart.get(c.id)} open={open} />)}</ul>
}

/** The flavour strip, then process and stock. Each is a toggle; counts are of the searched list. */
function Chips({ base, filters, counted, choose, keepFocus }: {
  base: Coffee[]
  filters: Filters
  /** Off while the next search loads: nothing drawn from the previous one's results may show. */
  counted: boolean
  choose: (changes: Record<string, string | null>) => void
  keepFocus: (event: MouseEvent) => void
}) {
  const processes = counted ? processCounts(base) : []
  const chosen = filters.process === null ? null : processKey(filters.process)
  // A filter from a link stays visible, so it can be taken off.
  if (filters.process !== null && !processes.some((p) => p.key === chosen)) {
    processes.push({ key: chosen!, value: filters.process, label: filters.process || 'Not recorded', count: 0 })
  }
  const inStock = base.filter((c) => c.remaining_weight_mg > 0).length
  return (
    <div onMouseDown={keepFocus}>
      <p className="coffees__hint" id="flavour-hint">Filter by the first note you taste</p>
      <div className="flavour-strip" role="group" aria-labelledby="flavour-hint">
        {FAMILIES.map((family) => {
          const count = base.filter((c) => familyOf(c) === family.value).length
          const share = counted ? Math.max(1, count) : 1
          const pressed = filters.flavour === family.value
          return (
            <button
              key={family.value}
              type="button"
              aria-pressed={pressed}
              style={{ flexGrow: share, flexBasis: `${share * 88}px`, background: `var(--flavour-${family.value})`, color: `var(--flavour-${family.value}-ink)` }}
              onClick={() => choose({ flavour: pressed ? null : family.value })}
            >
              <span>{family.label}</span>{' '}
              {counted && <strong className="figure-type">{count}</strong>}
            </button>
          )
        })}
      </div>
      <div className="coffees__chips">
        <div role="group" aria-label="Process">
          {processes.map((p) => (
            <button key={p.key} type="button" aria-pressed={chosen === p.key} onClick={() => choose(chosen === p.key ? { process: null } : p.key === NO_PROCESS ? { noprocess: '1' } : { process: p.value })}>
              <ProcessMark process={p.key} />
              {p.label} {counted && <span className="num">{p.count}</span>}
            </button>
          ))}
        </div>
        <div role="group" aria-label="Stock">
          {([['in', 'On the shelf', inStock], ['out', 'None left', base.length - inStock]] as const).map(([value, label, count]) => (
            <button key={value} type="button" aria-pressed={filters.stock === value} onClick={() => choose({ stock: filters.stock === value ? null : value })}>
              {label} {counted && <span className="num">{count}</span>}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
