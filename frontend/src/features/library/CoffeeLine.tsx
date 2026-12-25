import type { MouseEvent } from 'react'
import { Link } from 'react-router'
import type { Coffee } from '../../api/types'
import { roastTone } from '../../components/roastTone'
import { formatGrams } from '../../lib/format'
import { bagHeight } from '../shelf/bagHeight'
import { capitalise, familyOf, NO_PROCESS, processKey } from './coffeeFilters'

const BAG_HEIGHT = 32

function markKind(process: string): string {
  const key = process.toLowerCase()
  if (key === NO_PROCESS) return 'unknown'
  if (key.includes('anaerobic')) return 'anaerobic'
  if (key.includes('wet') && key.includes('hull')) return 'hulled'
  return ['washed', 'natural', 'honey'].find((kind) => key.includes(kind)) ?? 'other'
}

/** A bean in a ring; the words next to it say the same. */
export function ProcessMark({ process }: { process: string }) {
  return (
    <svg className={`process-mark process-mark--${markKind(process)}`} viewBox="0 0 20 20" aria-hidden="true">
      <circle className="process-mark__ring" cx="10" cy="10" r="8.5" />
      <ellipse className="process-mark__bean" cx="10" cy="10" rx="3.5" ry="5" transform="rotate(30 10 10)" />
      <path className="process-mark__bean" d="M12.4 5.8c-3.6 2.4-1.2 6-4.8 8.4" />
    </svg>
  )
}

export function CoffeeLine({ coffee, apart, open }: {
  coffee: Coffee
  /** Set when another coffee has this name. */
  apart?: string[]
  /** Runs before the link follows; preventing the event takes the navigation over. */
  open: (event: MouseEvent, to: string) => void
}) {
  const to = `/coffees/${coffee.id}`
  const left = coffee.remaining_weight_mg
  const notes = coffee.tasting_notes.map((n) => n.note).join(', ')
  const roast = coffee.roast_level?.trim()
  // "Light-medium" is the same roast as the mapper's "Medium-light".
  const tone = roastTone(roast?.replace(/^light([\s-]+)medium$/i, 'medium-light'))
  return (
    <li className="coffee-line">
      <span className="coffee-line__bag" aria-hidden="true">
        <span
          className={left > 0 ? undefined : 'coffee-line__gone'}
          style={left > 0 ? {
            height: bagHeight(BAG_HEIGHT, left, coffee.purchased_weight_mg),
            backgroundColor: `var(--flavour-${familyOf(coffee)})`,
          } : undefined}
        />
      </span>
      <div className="coffee-line__main">
        <h3>
          <Link
            to={to}
            className="link-plain coffee-line__link"
            aria-label={apart && [coffee.name, ...apart].join(', ')}
            onClick={(event) => open(event, to)}
          >
            {coffee.name}
          </Link>
        </h3>
        {apart?.map((words) => <p key={words}>{words}</p>)}
        <p>
          {notes || 'No notes yet'}
        </p>
        {coffee.is_archived && <p>Archived</p>}
      </div>
      <p className="coffee-line__process">
        <ProcessMark process={processKey(coffee.process)} />
        <span><span className="visually-hidden">Process: </span>{coffee.process || 'Not recorded'}</span>
      </p>
      <p className="coffee-line__roast">
        <span
          className={`coffee-line__swatch${tone ? '' : ' coffee-line__swatch--unknown'}`}
          style={tone ? { backgroundColor: `var(${tone})` } : undefined}
          aria-hidden="true"
        />
        <span><span className="visually-hidden">Roast: </span>{roast ? capitalise(roast) : 'Not recorded'}</span>
      </p>
      <p className="coffee-line__score">
        {coffee.enjoyment_rating === null ? (
          <span className="muted">Not scored</span>
        ) : (
          <><strong className="figure-type">{coffee.enjoyment_rating}</strong> of 10</>
        )}
      </p>
      <p className="coffee-line__left">{left > 0 ? `${formatGrams(left)} left` : <span className="muted">None left</span>}</p>
    </li>
  )
}
