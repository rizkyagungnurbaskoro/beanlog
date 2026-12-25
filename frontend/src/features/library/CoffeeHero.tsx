import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { Bag, Coffee } from '../../api/types'
import '../../components/CoffeeBag.css'
import { roastTone } from '../../components/roastTone'
import { altitude, catalogueNumber, formatDate } from '../../lib/format'
import { PhotoBagBody } from '../photos/PhotoBagBody'
import { PORTRAIT_HEIGHT } from '../shelf/bagHeight'
import { flavourFamily } from '../shelf/flavourFamily'

const ROASTS = ['light', 'medium-light', 'medium', 'medium-dark', 'dark']
const ORDINALS = ['first', 'second', 'third', 'fourth', 'fifth']

/** Roaster tasting notes in the order they were recorded. */
function notes(coffee: Coffee): string[] {
  return [...coffee.tasting_notes].sort((a, b) => a.position - b.position).map((n) => n.note)
}

function Roast({ level }: { level: string | null }) {
  const tone = roastTone(level)
  const at = tone ? ROASTS.indexOf(tone.replace('--roast-', '')) : -1
  const name = ROASTS[at]?.replace(/^./, (c) => c.toUpperCase())
  return (
    <div className="coffee-label__roast">
      <p>{at >= 0 ? `${name}, the ${ORDINALS[at]} of five roasts` : `Roast: ${level ?? 'not stated'}`}</p>
      {at >= 0 && (
        <span className="coffee-label__scale" aria-hidden="true">
          {ROASTS.map((roast, i) => (
            <span key={roast} data-current={i === at || undefined} style={{ background: `var(--roast-${roast})` }} />
          ))}
        </span>
      )}
    </div>
  )
}

/** The facts printed on a label: where it is from, how it was made and roasted. */
export function CoffeeLabel({ coffee: c, bag }: { coffee: Coffee; bag: Bag | undefined }) {
  const facts: [string, string | null][] = [
    ['Station', c.farm],
    ['Variety', c.variety],
    ['Process', [c.process, c.process_detail].filter(Boolean).join(', ') || null],
    ['Grown at', altitude(c.altitude_min_m, c.altitude_max_m)?.replace('–', ' to ') ?? null],
    ['Roasted', bag?.roast_date ? formatDate(bag.roast_date) : null],
  ]
  return (
    <div className="coffee-label">
      <div className="coffee-label__head">
        <strong>{[c.country, c.region].filter(Boolean).join(', ') || 'Origin not recorded'}</strong>
        <span className="num">{catalogueNumber(c.id)}</span>
      </div>
      <dl>
        {facts.map(([label, value]) => value && (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      <Roast level={c.roast_level} />
    </div>
  )
}

/** The coffee's name on its flavour colour, with its bag photo beside it, or else its label. */
export function CoffeeHero({ coffee: c, bag, portrait, actions }: {
  coffee: Coffee
  bag: Bag | undefined
  /** The straightened shelf photo once ready, with the width it was straightened at. */
  portrait?: { picture: HTMLCanvasElement; width: number } | null
  actions: ReactNode
}) {
  const tasting = notes(c)
  const family = flavourFamily(tasting[0])
  return (
    <header className={`coffee-hero coffee-hero--${family}`}>
      <div className="coffee-hero__text">
        <p>
          {c.roaster ? (
            <Link to={`/roasters/${c.roaster.id}`} className="coffee-hero__roaster">{c.roaster.name}</Link>
          ) : (
            'Roaster not recorded'
          )}
        </p>
        <h1>{c.name}</h1>
        {tasting.length > 0 ? (
          <p className="coffee-hero__notes"><span className="visually-hidden">Roaster tasting notes: </span>{tasting.join(', ')}</p>
        ) : (
          <p className="coffee-hero__notes">No roaster tasting notes recorded</p>
        )}
        {c.is_archived && <p>Archived</p>}
        <div className="coffee-hero__actions">{actions}</div>
      </div>
      {portrait ? (
        <span
          className="coffee-bag coffee-hero__photo"
          role="img"
          aria-label={`The ${c.name} bag`}
          style={{ width: portrait.width, height: PORTRAIT_HEIGHT }}
        >
          <PhotoBagBody
            picture={portrait.picture}
            width={portrait.width}
            fullHeight={PORTRAIT_HEIGHT}
            height={PORTRAIT_HEIGHT}
            opened={false}
          />
        </span>
      ) : (
        <CoffeeLabel coffee={c} bag={bag} />
      )}
    </header>
  )
}
