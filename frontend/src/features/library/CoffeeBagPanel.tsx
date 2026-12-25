import { Link } from 'react-router'
import type { Bag, Coffee } from '../../api/types'
import { CoffeeBag } from '../../components/CoffeeBag'
import { FreshnessMark, StatusMark } from '../../components/Inventory'
import { formatDate, formatGrams } from '../../lib/format'
import { bagHeight, bagSize } from '../shelf/bagHeight'
import { useShelfPhoto } from '../photos/useBagPicture'
import { flavourFamily } from '../shelf/flavourFamily'

function story({ freshness, opened_on }: Bag): string {
  const days = freshness.days_since_roast
  const rest = freshness.effective_rest_days
  const age = days === null ? 'No roast date recorded.' : `Day ${days} since roast.`
  const opened = opened_on ? `opened it on ${formatDate(opened_on)}` : null
  if (rest !== null) return `${age} You rest this coffee ${rest} ${rest === 1 ? 'day' : 'days'}${opened ? `, and ${opened}` : ''}.`
  return opened ? `${age} You ${opened}.` : age
}

/** The bag in use, shown as tall as what is left in it. */
export function CoffeeBagPanel({ coffee, bag, others }: { coffee: Coffee; bag: Bag; others: number }) {
  const size = bagSize(bag.purchased_weight_mg)
  const first = [...coffee.tasting_notes].sort((a, b) => a.position - b.position)[0]
  const { freshness } = bag
  const photo = useShelfPhoto(coffee.primary_photo_id)
  return (
    <section className="coffee-bag-panel" aria-labelledby="bag-h">
      <h2 id="bag-h">The bag</h2>
      <div className="coffee-bag-panel__shelf">
        <CoffeeBag
          photo={photo}
          width={size.width}
          fullHeight={size.height}
          height={bagHeight(size.height, bag.remaining_weight_mg, bag.purchased_weight_mg)}
          family={flavourFamily(first?.note)}
          opened={bag.opening_state !== 'unopened'}
          number={freshness.days_since_roast === null ? '?' : String(freshness.days_since_roast)}
        />
        <div className="coffee-bag-panel__stock">
          <p className="coffee-bag-panel__grams figure-type">{formatGrams(bag.remaining_weight_mg)}</p>
          <p className="muted">left of {formatGrams(bag.purchased_weight_mg)}</p>
          {freshness.rest_period_reached && freshness.ready_from ? (
            <StatusMark kind="ready">{`Ready since ${formatDate(freshness.ready_from, { year: false })}`}</StatusMark>
          ) : (
            <FreshnessMark freshness={freshness} roastDate={bag.roast_date} />
          )}
        </div>
      </div>
      <p>{story(bag)}</p>
      <p><Link to={`/bags/${bag.id}`} className="link coffee-bag-panel__link">Correct the weight</Link></p>
      {others > 0 && <p className="muted">{others} more {others === 1 ? 'bag' : 'bags'} with coffee left, listed under Bags.</p>}
    </section>
  )
}
