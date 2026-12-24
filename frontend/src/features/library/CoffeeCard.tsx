import { Link } from 'react-router'
import type { Coffee } from '../../api/types'
import { CoffeeArtwork } from '../../components/CoffeeArtwork'
import { Icon } from '../../components/Layout'
import { catalogueNumber, formatGrams, origin } from '../../lib/format'
import { LOW_STOCK_FRACTION, stockFraction, stockLine, useFavoriteToggle } from './coffeeHelpers'
import './library.css'

export function FavoriteButton({ coffee }: { coffee: Coffee }) {
  const toggle = useFavoriteToggle()
  const pressed = toggle.isPending ? !coffee.is_favorite : coffee.is_favorite
  return (
    <button
      type="button"
      className="icon-btn fav-btn"
      aria-pressed={pressed}
      aria-label={pressed ? `Remove ${coffee.name} from favorites` : `Mark ${coffee.name} as favorite`}
      disabled={toggle.isPending}
      onClick={() => toggle.mutate(coffee)}
    >
      <Icon name="heart" filled={pressed} size={17} />
    </button>
  )
}

function processLine(c: Coffee): string | null {
  return [c.process, c.variety].filter(Boolean).join(' · ') || null
}

export function CoffeeCard({ coffee }: { coffee: Coffee }) {
  const inStock = coffee.remaining_weight_mg > 0
  const stock = stockFraction(coffee)
  const lowStock = stock !== null && stock > 0 && stock <= LOW_STOCK_FRACTION
  return (
    <article className={`entry${coffee.is_archived ? ' entry--archived' : ''}`}>
      <Link to={`/coffees/${coffee.id}`} className="entry__media" tabIndex={-1} aria-hidden="true">
        <CoffeeArtwork coffee={coffee} />
      </Link>
      <div className="entry__body">
        <div className="entry__top">
          <span className="entry__no num">{catalogueNumber(coffee.id)}</span>
          <FavoriteButton coffee={coffee} />
        </div>
        <p className="entry__roaster">{coffee.roaster?.name ?? 'Roaster not recorded'}</p>
        <h3 className="entry__name">
          <Link to={`/coffees/${coffee.id}`} className="link-plain entry__link">
            {coffee.name}
          </Link>
        </h3>
        <dl className="entry__fields">
          <div>
            <dt className="visually-hidden">Origin</dt>
            <dd>{origin(coffee) ?? <span className="muted">Origin not recorded</span>}</dd>
          </div>
          <div>
            <dt className="visually-hidden">Process and variety</dt>
            <dd className="muted">{processLine(coffee) ?? 'Process not recorded'}</dd>
          </div>
        </dl>
        {coffee.tasting_notes.length > 0 && (
          <p className="entry__notes serif">
            <span className="visually-hidden">Roaster tasting notes: </span>
            {coffee.tasting_notes.slice(0, 4).map((n) => n.note).join(', ')}
          </p>
        )}
        {stock !== null && (
          <div className="entry__meter" data-low={lowStock} aria-hidden="true">
            <div className="entry__meter-fill" style={{ width: `${stock * 100}%` }} />
          </div>
        )}
        <p className={`entry__stock num${inStock ? ' entry__stock--in' : ''}`}>
          {coffee.is_archived ? 'Archived · ' : ''}
          {stockLine(coffee)}
        </p>
      </div>
    </article>
  )
}

export function CoffeeRow({ coffee }: { coffee: Coffee }) {
  return (
    <tr className={coffee.is_archived ? 'row--archived' : undefined}>
      <td className="num muted">{catalogueNumber(coffee.id)}</td>
      <td>
        <Link to={`/coffees/${coffee.id}`} className="link-plain row__name">
          {coffee.name}
        </Link>
        <div className="muted row__sub">{coffee.roaster?.name ?? 'Roaster not recorded'}</div>
      </td>
      <td>{origin(coffee) ?? <span className="muted">—</span>}</td>
      <td>{coffee.process ?? <span className="muted">—</span>}</td>
      <td className="hide-sm">{coffee.variety ?? <span className="muted">—</span>}</td>
      <td className="r">{coffee.active_bag_count === 0 ? <span className="muted">—</span> : formatGrams(coffee.remaining_weight_mg)}</td>
      <td className="r">
        <FavoriteButton coffee={coffee} />
      </td>
    </tr>
  )
}
