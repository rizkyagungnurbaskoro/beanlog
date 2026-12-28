import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Suspense, lazy, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { bags, coffees } from '../../api/endpoints'
import type { Bag, Coffee } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { FreshnessMark, LifecycleMark, PackagingText, Remaining, StockMeter } from '../../components/Inventory'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { altitude, formatDate, formatDateTime, formatGrams, formatMoney } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'
import { CoffeeBrewingSection } from '../brewing/CoffeeBrewing'
import { RegisterBagDialog } from '../inventory/BagDialogs'
import { PhotoManager } from '../photos/PhotoManager'
import { flavourFamily } from '../shelf/flavourFamily'
import { PORTRAIT_HEIGHT, portraitWidth } from '../shelf/bagHeight'
import { useBagPicture, useShelfPhoto } from '../photos/useBagPicture'
import { useFavoriteToggle } from './coffeeHelpers'
import './library.css'
import './coffee-page.css'
import { comparedQuery } from './brewComparison'
import { BrewComparison } from './ComparedBrews'
import { CoffeeBagPanel } from './CoffeeBagPanel'
import { CoffeeHero, CoffeeLabel } from './CoffeeHero'
import { lab } from '../../api/brewing'
import { CoffeeIntelCard } from '../intelligence/Contextual'
import { TasteDnaExplainer } from '../assistant/TasteDnaExplainer'

// The Sensory Journal code loads with the first coffee page that shows it.
const CoffeeSensorySection = lazy(() => import('../sensory/CoffeeSensory').then((m) => ({ default: m.CoffeeSensorySection })))

function Item({ label, children }: { label: string; children: ReactNode }) {
  const empty = children === null || children === undefined || children === ''
  return (
    <div>
      <dt className="label">{label}</dt>
      <dd className={empty ? 'unknown' : undefined}>{empty ? 'Not recorded' : children}</dd>
    </div>
  )
}

const REPURCHASE = { yes: 'Yes', maybe: 'Maybe', no: 'No' } as const

function WishlistDialog({ coffee, open, onClose }: { coffee: Coffee; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [note, setNote] = useState(coffee.wishlist_note ?? '')
  const save = useMutation({
    mutationFn: () => coffees.update(coffee.id, { is_wishlisted: true, wishlist_note: note.trim() || null }),
    onSuccess: () => {
      invalidateCatalog(qc)
      notify(coffee.is_wishlisted ? 'Wishlist note saved' : 'Added to your wishlist')
      onClose()
    },
  })
  return (
    <Dialog open={open} title={coffee.is_wishlisted ? 'Wishlist note' : 'Add to wishlist'} onClose={onClose} busy={save.isPending}>
      <form onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="stack" style={{ gap: 16 }}>
        <Field label="Note" hint="Why you want it, where to find it, a price you saw…">
          <textarea className="textarea" rows={3} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {save.isError && <p className="form-banner">{errorMessage(save.error)}</p>}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={save.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" pending={save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  )
}

function BagItem({ bag }: { bag: Bag }) {
  return (
    <li className="bag-item">
      <div className="bag-item__main">
        <Link to={`/bags/${bag.id}`} className="link-plain bag-item__title">
          Bag #{bag.id}, roasted {formatDate(bag.roast_date)}
        </Link>
        <div className="bag-item__sub">
          {bag.status === 'active' ? <FreshnessMark freshness={bag.freshness} roastDate={bag.roast_date} /> : <LifecycleMark bag={bag} />}
          <PackagingText bag={bag} />
          {bag.price && <span className="muted num">{formatMoney(bag.price, bag.currency)}</span>}
        </div>
      </div>
      <div className="bag-item__stock">
        <Remaining bag={bag} />
        <StockMeter bag={bag} />
      </div>
      <ButtonLink to={`/bags/${bag.id}`} size="sm">Open ledger</ButtonLink>
    </li>
  )
}

function Inventory({ coffee, allBags }: { coffee: Coffee; allBags: Bag[] }) {
  const [registering, setRegistering] = useState(false)
  const [showClosed, setShowClosed] = useState(false)
  const active = allBags.filter((b) => b.status === 'active')
  const closed = allBags.filter((b) => b.status !== 'active')
  return (
    <section className="record-block" aria-labelledby="inv-h">
      <div className="record-block__head">
        <h2 id="inv-h">Bags</h2>
        {!coffee.is_archived && <Button size="sm" variant="primary" onClick={() => setRegistering(true)}>Register a bag</Button>}
      </div>
      {coffee.is_archived && <p className="muted">Archived coffees cannot receive new bags. Restore it to register one.</p>}
      {allBags.length === 0 ? (
        <p className="muted">No bags yet. Register one when you buy this coffee to track what is left and how long it has rested.</p>
      ) : (
        <>
          <p className="num">
            <strong>{formatGrams(coffee.remaining_weight_mg)}</strong> <span className="muted">on hand in {active.length} active {active.length === 1 ? 'bag' : 'bags'}</span>
          </p>
          {active.length > 0 && <ul className="bag-list">{active.map((b) => <BagItem key={b.id} bag={b} />)}</ul>}
          {closed.length > 0 && (
            <div>
              <Button size="sm" variant="quiet" aria-expanded={showClosed} onClick={() => setShowClosed((s) => !s)}>
                {showClosed ? 'Hide' : 'Show'} {closed.length} finished or cancelled {closed.length === 1 ? 'bag' : 'bags'}
              </Button>
              {showClosed && <ul className="bag-list">{closed.map((b) => <BagItem key={b.id} bag={b} />)}</ul>}
            </div>
          )}
        </>
      )}
      <RegisterBagDialog coffee={coffee} open={registering} onClose={() => setRegistering(false)} />
    </section>
  )
}

function Danger({ coffee, bagCount }: { coffee: Coffee; bagCount: number }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const archive = useMutation({
    mutationFn: () => (coffee.is_archived ? coffees.restore(coffee.id) : coffees.archive(coffee.id)),
    onSuccess: () => {
      invalidateCatalog(qc)
      notify(coffee.is_archived ? 'Coffee restored to the library' : 'Coffee archived. It stays in history and can be restored.')
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => coffees.remove(coffee.id),
    onSuccess: () => {
      invalidateCatalog(qc)
      notify('Coffee deleted')
      navigate('/library')
    },
  })
  return (
    <section className="record-block" aria-labelledby="manage-h">
      <div className="record-block__head"><h2 id="manage-h">Manage</h2></div>
      <div className="filters__toggles">
        <Button pending={archive.isPending} onClick={() => archive.mutate()}>
          {coffee.is_archived ? 'Restore to library' : 'Archive coffee'}
        </Button>
        {bagCount === 0 ? (
          <Button variant="danger" onClick={() => { remove.reset(); setConfirmDelete(true) }}>Delete coffee</Button>
        ) : (
          <span className="muted" style={{ fontSize: 'var(--text-sm)' }}>Coffees with registered bags are kept as history: archive instead of deleting.</span>
        )}
      </div>
      <Dialog
        open={confirmDelete}
        title={`Delete ${coffee.name}?`}
        description="The coffee, its tasting notes and its photos are removed permanently."
        onClose={() => setConfirmDelete(false)}
        busy={remove.isPending}
      >
        {remove.isError && (
          <p className="form-banner">
            {remove.error instanceof ApiError && remove.error.code === 'coffee_has_bags' ? 'This coffee has bags, so it can only be archived.' : remove.error instanceof ApiError && remove.error.code === 'coffee_has_brewing_records' ? 'This coffee has recipes or experiments, so it can only be archived.' : errorMessage(remove.error)}
          </p>
        )}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={() => setConfirmDelete(false)} disabled={remove.isPending}>Keep it</Button>
          <Button variant="danger-solid" pending={remove.isPending} onClick={() => remove.mutate()}>Delete permanently</Button>
        </div>
      </Dialog>
    </section>
  )
}

export function CoffeeDetailPage() {
  const id = Number(useParams().coffeeId)
  const qc = useQueryClient()
  const { notify } = useToast()
  const valid = Number.isInteger(id) && id > 0
  const coffee = useQuery({ queryKey: ['coffee', id], queryFn: () => coffees.get(id), enabled: valid })
  const bagList = useQuery({ queryKey: ['bags', { coffee: id }], queryFn: () => bags.list({ coffee_id: id, status: 'all', limit: 200 }), enabled: valid })
  // Shared with the brewing section below, so both "Brew" actions start from the same recipe.
  const brewing = useQuery({ queryKey: ['coffee-brewing', id], queryFn: () => lab.coffee(id), enabled: valid })
  const compared = useQuery({ ...comparedQuery(id), enabled: valid })
  const shelfPhoto = useShelfPhoto(coffee.data?.primary_photo_id)
  // The header keeps the bag after the last one is finished, at the size of the newest.
  const known = bagList.data?.items ?? []
  const sized = known.find((b) => b.status === 'active' && b.remaining_weight_mg > 0) ?? known[0]
  const portrait = portraitWidth(sized?.purchased_weight_mg)
  const picture = useBagPicture(shelfPhoto, portrait, PORTRAIT_HEIGHT)
  const [wishOpen, setWishOpen] = useState(false)
  const unwish = useMutation({
    mutationFn: () => coffees.update(id, { is_wishlisted: false }),
    onSuccess: () => {
      invalidateCatalog(qc)
      notify('Removed from your wishlist')
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const favorite = useFavoriteToggle()

  if (!valid) return <EmptyState title="This coffee does not exist" />
  if (coffee.isPending) return <LoadingRows rows={6} label="Loading coffee" />
  if (coffee.isError) return <ErrorState error={coffee.error} onRetry={() => void coffee.refetch()} />
  const c = coffee.data
  const favored = favorite.isPending ? !c.is_favorite : c.is_favorite
  const allBags = bagList.data?.items ?? []
  // The bag in use: the one last brewed from if it still has coffee, else the first that does.
  const stocked = allBags.filter((b) => b.status === 'active' && b.remaining_weight_mg > 0)
  const bag = stocked.find((b) => b.id === compared.data?.items[0]?.bag.id) ?? stocked[0]
  const preferred = brewing.data?.preferred
  const brewHref = !c.is_archived && c.remaining_weight_mg > 0
    ? `/lab/brew?coffee=${c.id}${bag ? `&bag=${bag.id}` : ''}${preferred ? `&version=${preferred.version.id}` : ''}`
    : null

  return (
    <div className="coffee-page">
      <div className="coffee-page__header">
        <div className="coffee-page__actions" role="group" aria-label="Coffee actions">
          {c.is_wishlisted ? (
            <Button size="sm" variant="quiet" pending={unwish.isPending} onClick={() => unwish.mutate()}>Remove from wishlist</Button>
          ) : (
            <Button size="sm" variant="quiet" onClick={() => setWishOpen(true)}>Add to wishlist</Button>
          )}
          <ButtonLink size="sm" variant="quiet" to={`/coffees/${c.id}/edit`}>Edit</ButtonLink>
          <Button
            size="sm"
            variant="quiet"
            pending={favorite.isPending}
            aria-pressed={favored}
            aria-label={favored ? `Remove ${c.name} from favorites` : `Mark ${c.name} as favorite`}
            onClick={() => favorite.mutate(c)}
          >
            {favored ? 'Favorited' : 'Favorite'}
          </Button>
        </div>
      </div>
      <CoffeeHero
        coffee={c}
        bag={bag}
        portrait={picture && { picture, width: portrait }}
      />

      <section className="record-block coffee-page__photos" aria-labelledby="photos-h">
        <div className="record-block__head"><h2 id="photos-h">Photos</h2><span className="muted num">{c.photo_count} of 10</span></div>
        <PhotoManager key={c.id} coffeeId={c.id} coffeeName={c.name} family={flavourFamily([...c.tasting_notes].sort((a, b) => a.position - b.position)[0]?.note)} bags={allBags.filter((b) => b.status !== 'cancelled')} />
      </section>

      <div className="coffee-body">
        <div className="compare-slot">
          <BrewComparison coffeeId={c.id} brewHref={brewHref} />
        </div>
        {bag && (
          <aside className="bag-slot">
            <CoffeeBagPanel coffee={c} bag={bag} others={stocked.length - 1} />
          </aside>
        )}

        <div className="record-main">
          {/* The label gives its place in the header to the photo, not its facts. */}
          {picture && <CoffeeLabel coffee={c} bag={bag} />}
          <CoffeeIntelCard coffeeId={c.id} />
          <TasteDnaExplainer key={c.id} coffeeId={c.id} />
          {c.is_wishlisted && (
            <div className="form-banner form-banner--info">
              <strong>On your wishlist</strong> since {formatDateTime(c.wishlisted_at)}.
              {c.wishlist_note && <p className="serif">{c.wishlist_note}</p>}
              <button type="button" className="btn btn--quiet btn--sm" onClick={() => setWishOpen(true)}>Edit note</button>
            </div>
          )}

          <section className="record-block" aria-labelledby="prov-h">
            <div className="record-block__head"><h2 id="prov-h">Provenance</h2></div>
            <dl className="record">
              <Item label="Country">{c.country}</Item>
              <Item label="Region">{c.region}</Item>
              <Item label="Farm / station">{c.farm}</Item>
              <Item label="Producer">{c.producer}</Item>
              <Item label="Cooperative">{c.cooperative}</Item>
              <Item label="Lot">{c.lot}</Item>
              <Item label="Variety">{c.variety}</Item>
              <Item label="Process">{[c.process, c.process_detail].filter(Boolean).join(', ')}</Item>
              <Item label="Altitude">{altitude(c.altitude_min_m, c.altitude_max_m)}</Item>
              <Item label="Harvest">{[c.harvest_year, c.harvest_note].filter(Boolean).join(', ')}</Item>
              {c.is_blend && <Item label="Blend">{c.blend_description ?? 'Blend (components not recorded)'}</Item>}
            </dl>
          </section>

          {c.roaster_description && (
            <section className="record-block" aria-labelledby="roaster-h">
              <div className="record-block__head"><h2 id="roaster-h">From the roaster</h2></div>
              <blockquote className="prose">{c.roaster_description}</blockquote>
            </section>
          )}

          <section className="record-block" aria-labelledby="yours-h">
            <div className="record-block__head"><h2 id="yours-h">Your notes</h2></div>
            <dl className="quick-facts">
              <div><dt>On hand</dt><dd className="num">{c.active_bag_count ? formatGrams(c.remaining_weight_mg) : 'None'}</dd></div>
              <div><dt>Enjoyment</dt><dd className="num">{c.enjoyment_rating ? `${c.enjoyment_rating} of 10` : 'Not rated'}</dd></div>
              <div><dt>Buy again</dt><dd>{c.repurchase ? REPURCHASE[c.repurchase] : 'Not decided'}</dd></div>
              <div><dt>Rest preference</dt><dd className="num">{c.default_rest_days === null ? 'Not set' : `${c.default_rest_days} days`}</dd></div>
            </dl>
            {c.personal_notes ? <p className="prose">{c.personal_notes}</p> : <p className="muted">Nothing written yet. <Link className="link" to={`/coffees/${c.id}/edit`}>Add your notes</Link></p>}
          </section>

          {bagList.isError ? <ErrorState error={bagList.error} onRetry={() => void bagList.refetch()} title="Could not load bags" /> : <Inventory coffee={c} allBags={allBags} />}

          <CoffeeBrewingSection coffee={c} />
          <Suspense fallback={<LoadingRows rows={2} label="Loading tastings" />}>
            <CoffeeSensorySection coffee={c} />
          </Suspense>

          {bagList.isSuccess && <Danger coffee={c} bagCount={bagList.data.total} />}
        </div>
      </div>
      <WishlistDialog key={String(wishOpen)} coffee={c} open={wishOpen} onClose={() => setWishOpen(false)} />
    </div>
  )
}
