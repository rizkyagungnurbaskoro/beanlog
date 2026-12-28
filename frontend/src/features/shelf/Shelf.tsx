import { useQuery } from '@tanstack/react-query'
import type { ComponentProps, CSSProperties, ReactNode } from 'react'
import { Link } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { HeaderLinks } from '../../app/HeaderLinks'
import { SHELF_PAGES } from '../../app/sections'
import { Button, ButtonLink } from '../../components/Button'
import { CoffeeBag } from '../../components/CoffeeBag'
import { StaleNotice } from '../../components/States'
import { useShelfPhoto } from '../photos/useBagPicture'
import { bagHeight, bagSize } from './bagHeight'
import { bagLabel, shelfHeadline, stockLine, type ShelfItem } from './shelfItems'
import { historyQuery, useShelf } from './useShelf'
import './shelf.css'

/** Scrolls the shelf, not the page, so the chosen bag is in view. */
function reveal(link: HTMLAnchorElement | null) {
  const scroller = link?.closest('.shelf__scroll')
  if (!link || !scroller) return
  const bag = link.getBoundingClientRect()
  const view = scroller.getBoundingClientRect()
  if (bag.left < view.left || bag.right > view.right) {
    scroller.scrollLeft += bag.left - view.left - (view.width - bag.width) / 2
  }
}

function ShelfBag({ photoId, ...bag }: Omit<ComponentProps<typeof CoffeeBag>, 'photo'> & { photoId: number | null }) {
  return <CoffeeBag {...bag} photo={useShelfPhoto(photoId)} />
}

function Bags({ items, currentId }: { items: ShelfItem[]; currentId?: number }) {
  const sized = items.map((item) => ({ item, size: bagSize(item.bag.purchased_weight_mg) }))
  const tallest = Math.max(...sized.map(({ size }) => size.height))
  return (
    <div className="shelf" style={{ '--shelf-height': `${tallest}px` } as CSSProperties}>
      <div className="shelf__board" aria-hidden="true" />
      <div className="shelf__scroll">
        <ul className="shelf__list" aria-label="Bags in stock">
          {sized.map(({ item, size }) => {
            const { bag } = item
            const days = bag.freshness.days_since_roast
            const current = bag.id === currentId
            return (
              <li key={bag.id} className="shelf__item" style={{ '--shelf-bag-width': `${size.width}px` } as CSSProperties}>
                <Link
                  to={`/bags/${bag.id}`}
                  className="shelf__link"
                  aria-label={bagLabel(item)}
                  aria-current={current ? 'page' : undefined}
                  ref={current ? reveal : undefined}
                >
                  <span className="shelf__stand">
                    <ShelfBag
                      photoId={bag.coffee.primary_photo_id}
                      width={size.width}
                      fullHeight={size.height}
                      height={bagHeight(size.height, bag.remaining_weight_mg, bag.purchased_weight_mg)}
                      family={item.family}
                      opened={item.opened}
                      number={days === null ? '?' : String(days)}
                    />
                  </span>
                  <span className="shelf__caption">
                    <span className="shelf__name">{bag.coffee.name}</span>
                    <span>{item.note ?? 'no notes yet'}</span>
                    <span className={item.low ? 'shelf__stock shelf__stock--low' : 'shelf__stock'}>{stockLine(item)}</span>
                  </span>
                </Link>
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}

function ShelfHeader({ title, lede, sectionLinks }: { title: string; lede: ReactNode; sectionLinks: boolean }) {
  return (
    <header className="shelf-band__head">
      <h1 className="shelf-band__title">{title}</h1>
      <div className="shelf-band__aside">
        {sectionLinks && <HeaderLinks {...SHELF_PAGES} />}
        <p className="shelf-band__lede">{lede}</p>
      </div>
    </header>
  )
}

export function ShelfLoading({ heading, sectionLinks = false }: { heading: boolean; sectionLinks?: boolean }) {
  return (
    <section className="shelf-band" aria-busy="true" aria-label={heading ? undefined : 'Your shelf'}>
      <div role="status">
        {heading
          ? <ShelfHeader title="Getting your shelf" lede="Bags appear here in a moment." sectionLinks={sectionLinks} />
          : <span className="visually-hidden">Getting your shelf…</span>}
      </div>
      <div className="shelf-blank" aria-hidden="true">
        {[180, 132, 228, 282, 204].map((height) => (
          <span key={height} className="shelf-blank__bag" style={{ height }} />
        ))}
      </div>
    </section>
  )
}

function Empty({ heading, notice }: { heading: boolean; notice: ReactNode }) {
  // Only the sentence under the headline depends on history; the action never waits for it.
  const total = useQuery(historyQuery).data?.total
  const used = total === undefined ? undefined : total > 0
  const lede = used === undefined
    ? 'Only the name is required.'
    : used
      ? 'No bag has coffee left in it.'
      : 'Start with a bag you have open. Only the name is required.'
  return (
    <section className="shelf-band">
      {heading ? <ShelfHeader title="Your shelf is empty" lede={lede} sectionLinks /> : (
        <>
          <h2 className="shelf-band__title">Your shelf is empty</h2>
          <p className="shelf-band__lede">{lede}</p>
        </>
      )}
      {notice}
      <div className="shelf-band__actions">
        <ButtonLink to="/library/new" variant="primary">Add your first coffee</ButtonLink>
        {used && <Link to="/library" className="shelf-band__link">Choose a coffee you have had</Link>}
      </div>
      <div className="shelf-blank shelf-blank--empty" aria-hidden="true">
        {[180, 216, 156].map((height) => (
          <span key={height} className="shelf-blank__bag" style={{ height }} />
        ))}
      </div>
    </section>
  )
}

export function ShelfFailed({ error, retry, heading, sectionLinks = false }: {
  error: unknown
  retry: () => void
  heading: boolean
  sectionLinks?: boolean
}) {
  const offline = error instanceof ApiError && error.kind === 'network'
  const lede = offline
    ? 'BeanLog can’t reach the server. Check the connection, then try again.'
    : `${errorMessage(error)} Wait a moment, then try again.`
  return (
    <section className="shelf-failed" role="alert">
      {heading ? (
        <header className="shelf-failed__head">
          <h1>Your coffees didn’t load</h1>
          <p>{lede}</p>
          {sectionLinks && <HeaderLinks {...SHELF_PAGES} />}
        </header>
      ) : (
        <>
          <h2>Your coffees didn’t load</h2>
          <p>{lede}</p>
        </>
      )}
      <Button variant="primary" onClick={retry}>Try again</Button>
      {heading && <span className="shelf-failed__bag" aria-hidden="true" />}
    </section>
  )
}

/**
 * Coffee in stock on a shelf. With a `currentId` (a bag's own page) it is only
 * the row of bags: the page keeps its own headline.
 */
export function Shelf({ currentId }: { currentId?: number }) {
  const heading = currentId === undefined
  const { items, stale, error, retry } = useShelf()

  if (!items) {
    return error
      ? <ShelfFailed error={error} retry={retry} heading={heading} sectionLinks={heading} />
      : <ShelfLoading heading={heading} sectionLinks={heading} />
  }
  const notice = stale && <StaleNotice title="Your shelf didn’t refresh, so it may be out of date" error={stale} onRetry={retry} />
  if (items.length === 0) return <Empty heading={heading} notice={notice} />
  return (
    <section className="shelf-band" aria-label={heading ? undefined : 'Your shelf'}>
      {heading && (
        <ShelfHeader
          title={shelfHeadline(items)}
          lede="A bag shrinks as you brew it. The number is days since roast, and the colour is its first tasting note."
          sectionLinks
        />
      )}
      {notice}
      <Bags items={items} currentId={currentId} />
    </section>
  )
}
