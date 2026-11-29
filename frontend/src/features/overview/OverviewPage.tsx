import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { bags, coffees } from '../../api/endpoints'
import type { Bag } from '../../api/types'
import { ButtonLink } from '../../components/Button'
import { CoffeeArtwork } from '../../components/CoffeeArtwork'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, Skeleton } from '../../components/States'
import { formatDate, formatGrams, plural, todayISO } from '../../lib/format'
import { BagRow } from '../inventory/BagRow'
import './overview.css'

function Figure({ value, label, to }: { value: string; label: string; to?: string }) {
  const inner = (
    <>
      <span className="figure__value num">{value}</span>
      <span className="figure__label">{label}</span>
    </>
  )
  return <div className="figure">{to ? <Link to={to} className="link-plain figure__link">{inner}</Link> : inner}</div>
}

function BagSection({ title, bags: list, empty, more }: { title: string; bags: Bag[]; empty: string; more?: { to: string; label: string } }) {
  return (
    <section aria-labelledby={`ov-${title}`}>
      <div className="section-title">
        <h2 id={`ov-${title}`}>{title}</h2>
        {more && <Link to={more.to} className="link">{more.label}</Link>}
      </div>
      {list.length === 0 ? <p className="muted overview__empty">{empty}</p> : <ul className="bag-rows">{list.map((b) => <BagRow key={b.id} bag={b} />)}</ul>}
    </section>
  )
}

export function OverviewPage() {
  const summary = useQuery({ queryKey: ['summary'], queryFn: bags.summary })
  const collection = useQuery({ queryKey: ['coffees', { overview: 'recent' }], queryFn: () => coffees.list({ sort: '-created_at', limit: 6 }) })
  const recentBags = useQuery({ queryKey: ['bags', { overview: 'recent' }], queryFn: () => bags.list({ status: 'all', sort: '-created_at', limit: 5 }) })

  const s = summary.data
  const total = collection.data?.total
  const loading = summary.isPending || collection.isPending
  const failed = summary.error ?? collection.error

  return (
    <>
      <PageHeader eyebrow={formatDate(todayISO())} title="Overview" actions={<ButtonLink to="/library/new" variant="primary">Add coffee</ButtonLink>}>
        What is on the shelf, what is still resting, and what is running low.
      </PageHeader>

      {failed ? (
        <ErrorState error={failed} onRetry={() => { void summary.refetch(); void collection.refetch() }} />
      ) : loading ? (
        <div className="figures" aria-busy="true">{Array.from({ length: 4 }, (_, i) => <Skeleton key={i} height={74} />)}</div>
      ) : total === 0 ? (
        <EmptyState
          title="Your coffee archive starts here"
          action={<ButtonLink to="/library/new" variant="primary">Register your first coffee</ButtonLink>}
        >
          Register a coffee with just its name and roaster. Add the bag you bought to start tracking what is left and how long it has rested.
        </EmptyState>
      ) : s ? (
        <div className="stack overview">
          <div className="figures">
            <Figure value={String(total ?? 0)} label={total === 1 ? 'coffee in the library' : 'coffees in the library'} to="/library" />
            <Figure value={String(s.active_bag_count)} label={s.active_bag_count === 1 ? 'active bag' : 'active bags'} to="/inventory" />
            <Figure value={formatGrams(s.remaining_weight_mg)} label="on hand" to="/inventory" />
            <Figure value={String(s.resting_bag_count)} label={s.resting_bag_count === 1 ? 'bag still resting' : 'bags still resting'} />
          </div>
          {(s.unknown_freshness_count > 0 || s.ready_bag_count > 0) && (
            <p className="muted overview__note">
              {s.ready_bag_count > 0 && <>{plural(s.ready_bag_count, 'bag')} past your resting preference. </>}
              {s.unknown_freshness_count > 0 && <>{plural(s.unknown_freshness_count, 'bag')} without a roast date or rest preference, so readiness is unknown.</>}
            </p>
          )}

          <div className="overview__cols">
            <BagSection
              title="Running low"
              bags={s.low_stock}
              empty={`No active bag is below ${Math.round(s.low_stock_fraction * 100)}% of its weight.`}
              more={s.low_stock_bag_count > s.low_stock.length ? { to: '/inventory?sort=remaining_weight_mg', label: `All ${s.low_stock_bag_count}` } : undefined}
            />
            <BagSection
              title="Still resting"
              bags={s.resting}
              empty="Nothing is resting: every bag with a roast date and preference has reached it."
              more={s.resting_bag_count > s.resting.length ? { to: '/inventory', label: `All ${s.resting_bag_count}` } : undefined}
            />
          </div>

          <section aria-labelledby="ov-recent">
            <div className="section-title">
              <h2 id="ov-recent">Recently added coffees</h2>
              <Link to="/library?sort=-created_at" className="link">Library</Link>
            </div>
            <ul className="recent-strip">
              {collection.data?.items.map((c) => (
                <li key={c.id}>
                  <Link to={`/coffees/${c.id}`} className="link-plain recent-strip__item">
                    <CoffeeArtwork coffee={c} scale={11} />
                    <span className="recent-strip__roaster">{c.roaster?.name ?? 'Roaster not recorded'}</span>
                    <span className="recent-strip__name">{c.name}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>

          {recentBags.data && (
            <BagSection title="Recently purchased" bags={recentBags.data.items} empty="No bags registered yet." more={{ to: '/inventory', label: 'Inventory' }} />
          )}
        </div>
      ) : null}
    </>
  )
}
