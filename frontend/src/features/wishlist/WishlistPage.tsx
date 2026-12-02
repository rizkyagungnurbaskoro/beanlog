import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { coffees, type CoffeeQuery } from '../../api/endpoints'
import type { Coffee } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { CoffeeArtwork } from '../../components/CoffeeArtwork'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDateTime, origin } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'
import { RegisterBagDialog } from '../inventory/BagDialogs'
import { stockLine } from '../library/coffeeHelpers'
import './wishlist.css'
import { WishlistStrip } from '../intelligence/Contextual'

const PAGE = 20

export function WishlistPage() {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const stock = params.get('stock')
  const query: CoffeeQuery = {
    wishlisted: true,
    q: params.get('q') ?? undefined,
    in_stock: stock === 'in' ? true : stock === 'out' ? false : undefined,
    status: 'all',
    sort: '-updated_at',
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['coffees', query], queryFn: () => coffees.list(query), placeholderData: keepPreviousData })
  const [q, setQ] = useState(params.get('q') ?? '')
  const [buying, setBuying] = useState<Coffee | null>(null)

  const remove = useMutation({
    mutationFn: (c: Coffee) => coffees.update(c.id, { is_wishlisted: false }),
    onSuccess: (_r, c) => {
      invalidateCatalog(qc)
      notify(`${c.name} removed from your wishlist`)
    },
    onError: (e) => notify(errorMessage(e), 'error'),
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

  return (
    <>
      <PageHeader eyebrow="Wishlist" title="Coffees to look for">
        Coffees you want to buy or buy again. Registering a purchase never removes one from here unless you choose to.
      </PageHeader>
      <WishlistStrip />
      <section className="filters">
        <form className="filters__row" role="search" onSubmit={(e: FormEvent) => { e.preventDefault(); update({ q: q.trim() || null }) }}>
          <div className="field filters__search">
            <label className="field__label" htmlFor="w-q">Search the wishlist</label>
            <input id="w-q" className="input" type="search" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => update({ q: q.trim() || null })} />
          </div>
        </form>
        <div className="segmented" role="group" aria-label="Stock">
          {[{ v: null, l: 'All' }, { v: 'out', l: 'Not on hand' }, { v: 'in', l: 'Already on hand' }].map((o) => (
            <button key={o.l} type="button" aria-pressed={stock === o.v} onClick={() => update({ stock: o.v })}>{o.l}</button>
          ))}
        </div>
      </section>

      {list.isPending ? (
        <LoadingRows rows={3} label="Loading wishlist" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        params.has('q') || stock ? (
          <EmptyState title="Nothing on the wishlist matches" />
        ) : (
          <EmptyState title="Your wishlist is empty" action={<Link to="/library" className="link">Browse the library</Link>}>
            Add coffees from their page with “Add to wishlist”, or tick “On my wishlist” when registering one you have not bought yet.
          </EmptyState>
        )
      ) : (
        <>
          <ul className="wish-list">
            {list.data.items.map((c) => (
              <li key={c.id} className="wish">
                <Link to={`/coffees/${c.id}`} className="wish__art" tabIndex={-1} aria-hidden="true">
                  <CoffeeArtwork coffee={c} square compact scale={12} />
                </Link>
                <div className="wish__body">
                  <p className="entry__roaster">{c.roaster?.name ?? 'Roaster not recorded'}</p>
                  <Link to={`/coffees/${c.id}`} className="link-plain wish__name">{c.name}</Link>
                  <p className="muted wish__meta">{[origin(c), c.process].filter(Boolean).join(' · ') || 'Origin not recorded'} · {stockLine(c)}</p>
                  {c.wishlist_note ? <p className="serif wish__note">{c.wishlist_note}</p> : <p className="muted wish__meta">No note</p>}
                  <p className="muted wish__meta num">Added {formatDateTime(c.wishlisted_at)}</p>
                </div>
                <div className="wish__actions">
                  {!c.is_archived && <Button size="sm" variant="primary" onClick={() => setBuying(c)}>Register purchase</Button>}
                  <Button size="sm" pending={remove.isPending && remove.variables?.id === c.id} onClick={() => remove.mutate(c)}>Remove</Button>
                  <ButtonLink size="sm" variant="quiet" to={`/coffees/${c.id}`}>Details</ButtonLink>
                </div>
              </li>
            ))}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </>
      )}
      {buying && <RegisterBagDialog coffee={buying} open onClose={() => setBuying(null)} />}
    </>
  )
}
