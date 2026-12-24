import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../../api/client'
import { bags, coffees } from '../../api/endpoints'
import type { Bag, EventType, InventoryEvent } from '../../api/types'
import { Button } from '../../components/Button'
import { DialogNotice } from '../../components/dialog-notice'
import { LifecycleMark, PackagingText, RestLine, StockMeter } from '../../components/Inventory'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows, StaleNotice } from '../../components/States'
import { formatDate, formatDateTime, formatDelta, formatGrams, formatMoney, formatShortDateTime } from '../../lib/format'
import { bagQuery } from './bagQueries'
import { CorrectionDialog, EditBagDialog, LedgerDialog, type LedgerOp } from './BagDialogs'
import { Shelf, ShelfFailed, ShelfLoading } from '../shelf/Shelf'
import './inventory.css'

const EVENT_LABEL: Record<EventType, string> = {
  purchase: 'Purchase',
  consumption: 'Used',
  discard: 'Discarded',
  adjustment: 'Adjustment',
  correction: 'Correction',
  cancellation: 'Cancellation',
}
const CORRECTABLE: EventType[] = ['consumption', 'discard', 'adjustment']
const PAGE = 20

function Facts({ bag }: { bag: Bag }) {
  const rest = bag.rest_days ?? null
  return (
    <dl className="record">
      <div><dt className="label">Bag weight</dt><dd className="num">{formatGrams(bag.purchased_weight_mg)}</dd></div>
      <div><dt className="label">Roasted</dt><dd className="num">{formatDate(bag.roast_date)}</dd></div>
      <div><dt className="label">Purchased</dt><dd className="num">{formatDate(bag.purchased_on)}</dd></div>
      <div><dt className="label">Packaging</dt><dd><PackagingText bag={bag} /></dd></div>
      <div>
        <dt className="label">Rest preference</dt>
        <dd className="num">
          {bag.freshness.effective_rest_days === null
            ? <span className="unknown">Not set</span>
            : `${bag.freshness.effective_rest_days} days${rest === null ? ' (coffee default)' : ''}`}
        </dd>
      </div>
      <div><dt className="label">Price</dt><dd className="num">{formatMoney(bag.price, bag.currency) ?? <span className="unknown">Not recorded</span>}</dd></div>
      {bag.notes && <div className="span-all"><dt className="label">Notes</dt><dd>{bag.notes}</dd></div>}
    </dl>
  )
}

function Ledger({ bag, onCorrect }: { bag: Bag; onCorrect: (e: InventoryEvent) => void }) {
  const [offset, setOffset] = useState(0)
  const [type, setType] = useState<EventType | ''>('')
  const events = useQuery({
    queryKey: ['events', bag.id, { offset, type }],
    queryFn: () => bags.events(bag.id, { limit: PAGE, offset, event_type: type || undefined }),
    placeholderData: keepPreviousData,
    networkMode: 'always',
  })
  return (
    <section className="record-block" aria-labelledby="ledger-h">
      <div className="record-block__head">
        <h2 id="ledger-h">Ledger</h2>
        <label className="field" style={{ gridAutoFlow: 'column', alignItems: 'center' }}>
          <span className="field__label">Show</span>
          <select className="select" value={type} onChange={(e) => { setOffset(0); setType(e.target.value as EventType | '') }}>
            <option value="">All entries</option>
            {Object.entries(EVENT_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      </div>
      <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
        Entries are permanent. Mistakes are fixed with a linked correction, never by deleting.
      </p>
      {events.isPending ? (
        <LoadingRows rows={3} label="Loading ledger" />
      ) : events.isError ? (
        <ErrorState error={events.error} onRetry={() => void events.refetch()} />
      ) : events.data.items.length === 0 ? (
        <EmptyState title="No entries of this type" />
      ) : (
        <>
          <div className="table-scroll">
            <table className="table ledger">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Entry</th>
                  <th scope="col" className="r">Change</th>
                  <th scope="col" className="hide-sm">Note</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {events.data.items.map((e) => {
                  const corrected = e.effective_delta_mg !== null && e.effective_delta_mg !== e.delta_mg
                  return (
                    <tr key={e.id}>
                      <td className="num" style={{ whiteSpace: 'nowrap' }}>{formatShortDateTime(e.occurred_at)}</td>
                      <td>
                        {EVENT_LABEL[e.event_type]} <span className="muted num">#{e.id}</span>
                        {e.corrects_event_id && <div className="muted">corrects #{e.corrects_event_id}</div>}
                      </td>
                      <td className="r">
                        <span className={corrected ? 'superseded' : e.delta_mg > 0 ? 'delta-pos' : 'delta-neg'}>{formatDelta(e.delta_mg)}</span>
                        {corrected && <div>now {formatDelta(e.effective_delta_mg ?? 0)}</div>}
                      </td>
                      <td className="reason hide-sm">{e.reason ?? <span className="muted">—</span>}</td>
                      <td className="r">
                        {bag.status === 'active' && CORRECTABLE.includes(e.event_type) && (
                          <Button size="sm" variant="quiet" onClick={() => onCorrect(e)}>
                            Correct
                          </Button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Pagination total={events.data.total} limit={PAGE} offset={offset} onChange={setOffset} />
        </>
      )}
    </section>
  )
}

/**
 * One bag's record and everything done to it. Keyed by bag id, so a dialog's draft and the
 * ledger's page and filter never carry over to the next bag.
 */
function BagRecord({ bag: b, stale }: { bag: Bag; stale: ReactNode }) {
  const coffee = useQuery({
    queryKey: ['coffee', b.coffee.id],
    queryFn: () => coffees.get(b.coffee.id),
    networkMode: 'always',
  })
  const [op, setOp] = useState<LedgerOp | null>(null)
  const [editing, setEditing] = useState(false)
  const [correcting, setCorrecting] = useState<InventoryEvent | null>(null)
  const active = b.status === 'active'
  const sealed = b.opening_state === 'unopened'
  const onlyPurchase = active && sealed && b.remaining_weight_mg === b.purchased_weight_mg

  return (
    <div className="stack bag-page" style={{ gap: 28 }}>
      {stale}
      <PageHeader title={`${b.coffee.name}, bag #${b.id}`}>
        <span className="bag-row__meta" style={{ display: 'flex' }}>
          <Link to={`/coffees/${b.coffee.id}`} className="link bag-page__coffee">
            {b.coffee.roaster_name ? `Coffee from ${b.coffee.roaster_name}` : 'About this coffee'}
          </Link>
          <LifecycleMark bag={b} />
          <PackagingText bag={b} />
        </span>
      </PageHeader>

      <div className="bag-hero">
        <div>{active ? <RestLine freshness={b.freshness} roastDate={b.roast_date} /> : (
          <p className="muted">
            {b.status === 'finished' ? `Finished ${formatDateTime(b.finished_at)}.` : `Purchase cancelled ${formatDateTime(b.cancelled_at)}. This bag is read-only history.`}
          </p>
        )}</div>
        <div className="bag-hero__stock">
          <span className="label">On hand</span>
          <span className="bag-hero__grams num">{formatGrams(b.remaining_weight_mg)}</span>
          <span className="muted num">of {formatGrams(b.purchased_weight_mg)} purchased</span>
          <StockMeter bag={b} />
        </div>
      </div>

      <div className="action-bar" role="toolbar" aria-label="Bag actions">
        {active && (
          <>
            <Button variant="primary" onClick={() => setOp('consume')} disabled={b.remaining_weight_mg === 0}>Record use</Button>
            {b.opened_on === null && <Button onClick={() => setOp('open')}>{sealed ? 'Mark opened' : 'Record opening date'}</Button>}
            <Button onClick={() => setOp('discard')} disabled={b.remaining_weight_mg === 0}>Discard</Button>
            <Button onClick={() => setOp('adjust')}>Adjust</Button>
            <Button onClick={() => setEditing(true)}>Edit details</Button>
            <span className="action-bar__sep" />
            <Button onClick={() => setOp('finish')}>Finish bag</Button>
            {onlyPurchase && <Button variant="danger" onClick={() => setOp('cancel')}>Cancel purchase</Button>}
          </>
        )}
        {b.status === 'finished' && (
          <>
            <Button variant="primary" onClick={() => setOp('reopen')}>Reopen bag</Button>
            <Button onClick={() => setEditing(true)}>Edit details</Button>
          </>
        )}
        {b.status === 'cancelled' && <span className="muted">Cancelled purchases cannot be changed.</span>}
      </div>

      <section className="record-block" aria-labelledby="facts-h">
        <div className="record-block__head"><h2 id="facts-h">Purchase record</h2></div>
        <Facts bag={b} />
      </section>

      <Ledger bag={b} onCorrect={setCorrecting} />

      <DialogNotice.Provider value={stale}>
        <LedgerDialog op={op} bag={b} onClose={() => setOp(null)} />
        {editing && <EditBagDialog bag={b} coffeeRestDays={coffee.data?.default_rest_days ?? null} open onClose={() => setEditing(false)} />}
        {correcting && <CorrectionDialog bag={b} event={correcting} onClose={() => setCorrecting(null)} />}
      </DialogNotice.Provider>
    </div>
  )
}

export function BagDetailPage() {
  const id = Number(useParams().bagId)
  const bag = useQuery({ ...bagQuery(id), enabled: Number.isInteger(id) && id > 0 })

  if (!Number.isInteger(id) || id <= 0) return <EmptyState title="This bag does not exist" />
  if (bag.isPending) return <ShelfLoading heading />
  // Only with nothing to show: a failed refresh must not close a dialog someone is typing in.
  if (!bag.data) {
    return bag.error instanceof ApiError && bag.error.kind === 'not_found'
      ? <ErrorState error={bag.error} />
      : <ShelfFailed error={bag.error} retry={() => void bag.refetch()} heading />
  }

  const b = bag.data
  const stale = bag.isError && (
    <StaleNotice error={bag.error} onRetry={() => void bag.refetch()} title="This bag didn’t refresh, so it may be out of date" />
  )

  return (
    <div>
      <Shelf currentId={b.id} />
      <BagRecord key={b.id} bag={b} stale={stale} />
    </div>
  )
}
