import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { brews, recipes, type Comparison, type SessionQuery } from '../../api/brewing'
import { ButtonLink } from '../../components/Button'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { formatGrams } from '../../lib/format'
import { METHOD_LABELS, OBJECTIVE_LABELS, RESULT_LABELS, formatDuration } from './brewFormat'
import { LabNav } from './LabPage'
import { SessionRow } from './parts'
import { useCoffeeOptions } from './params'
import './brewing.css'

const PAGE = 25

export function HistoryPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const num = (k: string) => (params.get(k) ? Number(params.get(k)) : undefined)
  const query: SessionQuery = {
    q: params.get('q') ?? undefined,
    coffee_id: num('coffee'),
    recipe_id: num('recipe'),
    experiment_id: num('experiment'),
    status: (params.get('status') as SessionQuery['status']) ?? 'completed',
    reviewed: params.get('reviewed') === '1' ? true : params.get('reviewed') === '0' ? false : undefined,
    sort: (params.get('sort') as SessionQuery['sort']) ?? '-brewed_at',
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['brews', query], queryFn: () => brews.list(query), placeholderData: keepPreviousData })
  const options = useCoffeeOptions()
  const [q, setQ] = useState(params.get('q') ?? '')
  const [selected, setSelected] = useState<number[]>(() => (params.get('select') ? [Number(params.get('select'))] : []))

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in changes)) next.delete('offset')
    setParams(next, { replace: true })
  }
  const toggle = (id: number, on: boolean) => setSelected((s) => (on ? [...s, id] : s.filter((x) => x !== id)))

  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Brew history" actions={<ButtonLink to="/lab/brew" variant="primary">Start a brew</ButtonLink>}>
        Every brew keeps the values it was made with. Select two to six completed brews to compare them.
      </PageHeader>
      <LabNav />
      <section className="filters">
        <form className="toolbar" role="search" onSubmit={(e) => { e.preventDefault(); update({ q: q.trim() || null }) }}>
          <div className="field toolbar__grow">
            <label className="field__label" htmlFor="hq">Search brews</label>
            <input id="hq" className="input" type="search" maxLength={100} placeholder="Coffee, recipe, observations, tasted notes" value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => update({ q: q.trim() || null })} />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="hcoffee">Coffee</label>
            <select id="hcoffee" className="select" value={query.coffee_id ?? ''} onChange={(e) => update({ coffee: e.target.value || null })}>
              <option value="">Any</option>
              {options.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="hstatus">Status</label>
            <select id="hstatus" className="select" value={query.status} onChange={(e) => update({ status: e.target.value === 'completed' ? null : e.target.value })}>
              <option value="completed">Completed</option><option value="draft">Drafts</option><option value="voided">Voided</option><option value="all">All</option>
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="hrev">Review</label>
            <select id="hrev" className="select" value={params.get('reviewed') ?? ''} onChange={(e) => update({ reviewed: e.target.value || null })}>
              <option value="">Any</option><option value="1">Reviewed</option><option value="0">Not reviewed</option>
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="hsort">Sort</label>
            <select id="hsort" className="select" value={query.sort} onChange={(e) => update({ sort: e.target.value === '-brewed_at' ? null : e.target.value })}>
              <option value="-brewed_at">Newest</option><option value="brewed_at">Oldest</option><option value="-enjoyment">Most enjoyed</option>
            </select>
          </div>
        </form>
        {(query.recipe_id || query.experiment_id) && (
          <p className="muted">Filtered to one {query.recipe_id ? 'recipe' : 'experiment'}. <button type="button" className="link" onClick={() => update({ recipe: null, experiment: null })}>Clear</button></p>
        )}
      </section>
      <div className="compare-bar" aria-live="polite">
        <span className="num">{selected.length} selected</span>
        {selected.length >= 2 ? (
          <ButtonLink to={`/lab/compare?brews=${selected.join(',')}`} variant="primary" size="sm">Compare</ButtonLink>
        ) : (
          <span className="muted">Select at least two completed brews.</span>
        )}
        {selected.length > 0 && <button type="button" className="link" onClick={() => setSelected([])}>Clear selection</button>}
      </div>
      {list.isPending ? (
        <LoadingRows rows={6} label="Loading brews" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState title={params.toString() ? 'No brews match' : 'No brews yet'} action={<ButtonLink to="/lab/brew" variant="primary">Start a brew</ButtonLink>}>
          {params.toString() ? 'Try clearing a filter.' : 'Completed brews appear here with their parameters, bag and review.'}
        </EmptyState>
      ) : (
        <>
          <ul className="brew-list">
            {list.data.items.map((s) => (
              <SessionRow key={s.id} s={s} select={s.status === 'completed' ? {
                checked: selected.includes(s.id), disabled: !selected.includes(s.id) && selected.length >= 6, onChange: (on) => toggle(s.id, on),
              } : undefined} />
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </>
      )}
    </>
  )
}

function cell(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (key === 'method' && typeof value === 'string') return METHOD_LABELS[value as keyof typeof METHOD_LABELS] ?? value
  if (key === 'objective' && typeof value === 'string') return OBJECTIVE_LABELS[value as keyof typeof OBJECTIVE_LABELS] ?? value
  if (key === 'objective_met' && typeof value === 'string') return RESULT_LABELS[value as keyof typeof RESULT_LABELS] ?? value
  if (typeof value === 'number') {
    if (key.endsWith('_mg')) return formatGrams(value)
    if (key.endsWith('_s')) return formatDuration(value)
    if (key === 'water_temp_c') return `${value} °C`
    if (key === 'roast_age_days') return `${value} d`
  }
  return String(value)
}

export function ComparisonTable({ data }: { data: Comparison }) {
  return (
    <>
      <p className="form-banner form-banner--info">{data.caution}</p>
      <div className="table-scroll">
        <table className="table lab-table compare-table">
          <caption className="visually-hidden">Side-by-side comparison; rows that differ are marked.</caption>
          <thead>
            <tr><th scope="col">Parameter</th>{data.columns.map((c, i) => <th key={i} scope="col">{data.kind === 'sessions' ? <Link to={`/lab/brews/${data.ids[i]}`} className="link">{c}</Link> : c}</th>)}</tr>
          </thead>
          <tbody>
            {data.rows.map((row) => (
              <tr key={row.key} className={row.differs ? 'is-different' : undefined}>
                <th scope="row">
                  {row.label}{row.unit && !['mg', 's', '°C', 'days'].includes(row.unit) ? <span className="muted"> ({row.unit})</span> : null}
                  {row.differs && <span className="diff-mark"> differs</span>}
                </th>
                {row.values.map((v, i) => <td key={i} className="num">{cell(row.key, v)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

export function ComparePage() {
  const [params] = useSearchParams()
  const parse = (k: string) => (params.get(k) ?? '').split(',').map(Number).filter((n) => Number.isInteger(n) && n > 0)
  const brewIds = parse('brews')
  const versionIds = parse('versions')
  const kind = brewIds.length ? 'sessions' : 'versions'
  const ids = kind === 'sessions' ? brewIds : versionIds
  const data = useQuery({
    queryKey: ['compare', kind, ids],
    queryFn: () => (kind === 'sessions' ? brews.compare(ids) : recipes.compare(ids)),
    enabled: ids.length >= 2,
  })
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title={kind === 'sessions' ? 'Compare brews' : 'Compare recipe versions'}>
        Values as recorded. A marked row only means the values differ; it says nothing about which caused a difference in the cup.
      </PageHeader>
      <LabNav />
      {ids.length < 2 ? (
        <EmptyState title="Nothing to compare" action={<ButtonLink to="/lab/brews">Choose brews</ButtonLink>}>Select at least two brews in the history, or two versions on a recipe page.</EmptyState>
      ) : data.isPending ? (
        <LoadingRows rows={8} label="Comparing" />
      ) : data.isError ? (
        <ErrorState error={data.error} onRetry={() => void data.refetch()} />
      ) : (
        <ComparisonTable data={data.data} />
      )}
    </>
  )
}
