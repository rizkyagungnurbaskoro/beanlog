import { useState } from 'react'
import { photoUrl } from '../api/endpoints'
import { catalogueNumber } from '../lib/format'
import { roastTone } from './roastTone'

interface ArtworkProps {
  coffee: {
    id: number
    name: string
    country?: string | null
    process?: string | null
    roast_level?: string | null
    is_blend?: boolean
    primary_photo_id: number | null
  }
  square?: boolean
  /** Font size for the generated artwork (scales its typography). */
  scale?: number
  eager?: boolean
  /** Small thumbnail: origin only, no catalogue line or caption. */
  compact?: boolean
}

function tone(seed: string): number {
  let h = 0
  for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return (h % 5) + 1
}

/** The coffee's primary photo, or a typographic artwork that never pretends to be a photograph. */
export function CoffeeArtwork({ coffee, square = false, scale = 14, eager = false, compact = false }: ArtworkProps) {
  const [failedId, setFailedId] = useState<number | null>(null)
  const photoId = coffee.primary_photo_id
  const className = `art${square ? ' art--square' : ''}${compact ? ' art--compact' : ''}`

  if (photoId !== null && failedId !== photoId) {
    return (
      <div className={className}>
        <img
          src={photoUrl(photoId)}
          alt={`Photo of ${coffee.name}`}
          loading={eager ? 'eager' : 'lazy'}
          decoding="async"
          onError={() => setFailedId(photoId)}
        />
      </div>
    )
  }

  // Never invent an origin: say what is (not) known.
  const country = coffee.country ?? (coffee.is_blend ? 'Blend' : 'Origin unknown')
  const roastToken = roastTone(coffee.roast_level)
  const fieldToken = roastToken ?? `--art-${tone(coffee.country ?? coffee.name)}`
  const inkToken = roastToken ? `${roastToken}-ink` : '--art-ink'
  return (
    <div
      className={className}
      style={{ background: `var(${fieldToken})`, color: `var(${inkToken})`, fontSize: scale }}
      role="img"
      aria-label={`Artwork for ${coffee.name}, no photo yet${failedId !== null ? ' (photo could not be loaded)' : ''}`}
    >
      <div className="art__generated" aria-hidden="true">
        <span className="art__no">{catalogueNumber(coffee.id)}</span>
        <span className="art__country">
          {compact ? (coffee.country ? coffee.country.slice(0, 3).toUpperCase() : coffee.is_blend ? 'BLD' : '—') : country}
        </span>
        <span className="art__meta">
          <span>{coffee.process ?? 'Process unknown'}</span>
          <span>{roastToken ? coffee.roast_level : 'Roast not recorded'}</span>
        </span>
      </div>
      <span className="art__flag" aria-hidden="true">
        {failedId !== null ? 'Photo unavailable' : 'Artwork'}
      </span>
    </div>
  )
}
