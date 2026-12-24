import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { bags, coffees } from '../../api/endpoints'
import type { Bag } from '../../api/types'
import { ButtonLink } from '../../components/Button'
import { CoffeeArtwork } from '../../components/CoffeeArtwork'
import { EmptyState, ErrorState } from '../../components/States'
import { formatDate, formatGrams, plural, todayISO } from '../../lib/format'
import { BagRow } from '../inventory/BagRow'
import './overview.css'

function Figure({ value, label, to }: { value: string; label: string; to: string }) {
  return (
    <div className="figure">
      <Link to={to} className="link-plain figure__link">
        <span className="figure__value num">{value}</span>
        <span className="figure__label">{label}</span>
      </Link>
    </div>
  )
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
      <header className="overview-hero">
        <div className="overview-hero__intro">
          <p className="overview-hero__eyebrow">{formatDate(todayISO())}</p>
          <h1>On the shelf</h1>
          <p className="overview-hero__lede">What is on the shelf, what is still resting, and what is running low.</p>
        </div>
        {!failed && (loading || (total !== 0 && s)) ? (
          <div className="overview-hero__data">
            {loading ? (
              <div className="figures" aria-busy="true">
                {Array.from({ length: 3 }, (_, i) => <span key={i} className="overview-hero__loading-block" aria-hidden="true" />)}
              </div>
            ) : s ? (
              <>
                <div className="figures">
                  {typeof total === 'number' && Number.isFinite(total) && <Figure value={String(total)} label={total === 1 ? 'coffee in the library' : 'coffees in the library'} to="/library" />}
                  {Number.isFinite(s.active_bag_count) && <Figure value={String(s.active_bag_count)} label={s.active_bag_count === 1 ? 'active bag' : 'active bags'} to="/inventory" />}
                  {Number.isFinite(s.remaining_weight_mg) && <Figure value={formatGrams(s.remaining_weight_mg)} label="on hand" to="/inventory" />}
                </div>
                {Number.isFinite(s.resting_bag_count) && (
                  <p className="overview-hero__resting">
                    <span className="overview-hero__resting-line" aria-hidden="true" />
                    {plural(s.resting_bag_count, 'bag')} still resting
                  </p>
                )}
              </>
            ) : null}
          </div>
        ) : null}
      </header>

      {failed ? (
        <ErrorState error={failed} onRetry={() => { void summary.refetch(); void collection.refetch() }} />
      ) : loading ? null : total === 0 ? (
        <EmptyState
          title="Your coffee archive starts here"
          action={<ButtonLink to="/library/new" variant="primary">Register your first coffee</ButtonLink>}
        >
          Register a coffee with just its name and roaster. Add the bag you bought to start tracking what is left and how long it has rested.
        </EmptyState>
      ) : s ? (
        <div className="stack overview">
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
