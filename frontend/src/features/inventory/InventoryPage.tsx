import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { bags, type BagQuery } from '../../api/endpoints'
import type { Bag, BagSort, BagStatusFilter } from '../../api/types'
import { Button } from '../../components/Button'
import { Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { formatGrams } from '../../lib/format'
import { LedgerDialog } from './BagDialogs'
import { BagRow } from './BagRow'
import { StockStrip } from '../intelligence/Contextual'
import './inventory.css'

const PAGE = 30
const TABS: { value: BagStatusFilter; label: string }[] = [
  { value: 'active', label: 'Active' },
  { value: 'finished', label: 'Finished' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'all', label: 'All' },
]
const SORTS: { value: BagSort; label: string }[] = [
  { value: '-created_at', label: 'Recently registered' },
  { value: '-roast_date', label: 'Most recent roast' },
  { value: 'roast_date', label: 'Oldest roast first' },
  { value: 'remaining_weight_mg', label: 'Least remaining' },
  { value: '-remaining_weight_mg', label: 'Most remaining' },
  { value: '-purchased_on', label: 'Purchase date' },
]

export function InventoryPage() {
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') as BagStatusFilter | null) ?? 'active'
  const opened = params.get('opened')
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const query: BagQuery = {
    status,
    sort: (params.get('sort') as BagSort | null) ?? '-created_at',
    opened: opened === 'yes' ? true : opened === 'no' ? false : undefined,
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['bags', query], queryFn: () => bags.list(query), placeholderData: keepPreviousData, networkMode: 'always' })
  const summary = useQuery({ queryKey: ['summary'], queryFn: bags.summary, networkMode: 'always' })
  const [using, setUsing] = useState<Bag | null>(null)

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in changes)) next.delete('offset')
    setParams(next, { replace: true })
  }

  const s = summary.data
  return (
    <section className="bag-records" aria-labelledby="bag-records-h">
      <header className="bag-records__head">
        <h2 id="bag-records-h">All bags</h2>
        {s && (
          <p className="muted num">
            {formatGrams(s.remaining_weight_mg)} across {s.active_bag_count} active {s.active_bag_count === 1 ? 'bag' : 'bags'}.
          </p>
        )}
      </header>
      <StockStrip />

      <div className="filters__meta" style={{ marginBottom: 20 }}>
        <div className="segmented" role="group" aria-label="Bag status">
          {TABS.map((t) => (
            <button key={t.value} type="button" aria-pressed={status === t.value} onClick={() => update({ status: t.value === 'active' ? null : t.value })}>
              {t.label}
            </button>
          ))}
        </div>
        <div className="filters__toggles">
          <label className="field" style={{ gridAutoFlow: 'column', alignItems: 'center' }}>
            <span className="field__label">Packaging</span>
            <select className="select" value={opened ?? ''} onChange={(e) => update({ opened: e.target.value || null })}>
              <option value="">Opened or sealed</option>
              <option value="yes">Opened</option>
              <option value="no">Still sealed</option>
            </select>
          </label>
          <label className="field" style={{ gridAutoFlow: 'column', alignItems: 'center' }}>
            <span className="field__label">Sort</span>
            <select className="select" value={query.sort} onChange={(e) => update({ sort: e.target.value === '-created_at' ? null : e.target.value })}>
              {SORTS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
        </div>
      </div>

      {list.isPending ? (
        <LoadingRows rows={5} label="Loading bags" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState
          title={status === 'active' ? 'No active bags' : `No ${status === 'all' ? '' : status} bags`}
          action={status === 'active' ? <Link className="link bag-records__register" to="/library">Register a bag from a coffee in the library</Link> : undefined}
        >
          {status === 'active'
            ? 'Bags are registered from a coffee’s page, so each purchase stays linked to what it is.'
            : status === 'cancelled'
              ? 'Cancelled purchases appear here as read-only history.'
              : 'Finished bags stay here as history; nothing is deleted.'}
        </EmptyState>
      ) : (
        <div aria-busy={list.isFetching || undefined}>
          <ul className="bag-rows">
            {list.data.items.map((bag) => (
              <BagRow
                key={bag.id}
                bag={bag}
                action={
                  bag.status === 'active' && bag.remaining_weight_mg > 0 ? (
                    <Button size="sm" onClick={() => setUsing(bag)}>
                      Record use
                    </Button>
                  ) : undefined
                }
              />
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </div>
      )}
      {using && <LedgerDialog op="consume" bag={using} onClose={() => setUsing(null)} />}
    </section>
  )
}
