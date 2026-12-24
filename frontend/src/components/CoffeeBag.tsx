import type { FlavourFamily } from '../features/shelf/flavourFamily'
import './CoffeeBag.css'

/**
 * A drawn bag, sizes in px. An opened bag is tied and stands in front of a faded
 * shape of its full size; a sealed one has a crimped top. Decoration only: the
 * element around it must say the same in words.
 */
export function CoffeeBag({ width, fullHeight, height, family, opened, number }: {
  width: number
  fullHeight: number
  height: number
  family: FlavourFamily
  opened: boolean
  number: string
}) {
  return (
    <span className="coffee-bag" style={{ width, height: fullHeight }} aria-hidden="true">
      {opened && <span className="coffee-bag__ghost" />}
      <span
        className={`coffee-bag__body coffee-bag__body--${opened ? 'opened' : 'sealed'}${height < 60 ? ' coffee-bag__body--low' : ''}`}
        style={{ height }}
      >
        <span className="coffee-bag__top" style={{ backgroundColor: `var(--flavour-${family})` }} />
        <span className="coffee-bag__skin" style={{ backgroundColor: `var(--flavour-${family})` }} />
        <span className="coffee-bag__valve" />
        <span className="coffee-bag__number figure-type">{number}</span>
      </span>
    </span>
  )
}
