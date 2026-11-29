import { Link } from 'react-router'
import type { Bag } from '../../api/types'
import { CoffeeArtwork } from '../../components/CoffeeArtwork'
import { FreshnessMark, LifecycleMark, PackagingText, Remaining, StockMeter } from '../../components/Inventory'
import { formatDate } from '../../lib/format'
import './inventory.css'

export function BagRow({ bag, action }: { bag: Bag; action?: React.ReactNode }) {
  return (
    <li className="bag-row">
      <div className="bag-row__thumb" aria-hidden="true">
        <CoffeeArtwork coffee={bag.coffee} square compact scale={9} />
      </div>
      <div className="bag-row__main">
        <p className="bag-row__roaster">{bag.coffee.roaster_name ?? 'Roaster not recorded'}</p>
        <Link to={`/bags/${bag.id}`} className="link-plain bag-row__name">
          {bag.coffee.name} <span className="muted num">· bag #{bag.id}</span>
        </Link>
        <p className="bag-row__meta">
          {bag.status === 'active' ? <FreshnessMark freshness={bag.freshness} roastDate={bag.roast_date} /> : <LifecycleMark bag={bag} />}
          <PackagingText bag={bag} />
          <span className="muted num">Roasted {formatDate(bag.roast_date)}</span>
        </p>
      </div>
      <div className="bag-row__stock">
        <Remaining bag={bag} />
        <StockMeter bag={bag} />
      </div>
      {action && <div className="bag-row__action">{action}</div>}
    </li>
  )
}
