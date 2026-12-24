import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import type { BrewNext as BrewNextItem } from '../../api/intelligence'
import { ButtonLink } from '../../components/Button'
import { ErrorState } from '../../components/States'
import { formatGrams } from '../../lib/format'
import { PourSchedule } from './PourSchedule'
import type { ShelfItem } from './shelfItems'
import { recommendationQuery, useShelf } from './useShelf'

/** A lone catalogue rating is not an average of anything, and is named for what it is. */
function ratingSentence({ mean, reasons }: BrewNextItem): string {
  const basis = reasons.find((r) => r.component === 'enjoyment')?.basis
  if (mean === null) return ''
  if (basis === 'assessments') return ` Your rated assessments average ${mean} out of 10, with each kind weighted equally.`
  if (basis === 'catalogue') return ` Its catalogue rating is ${mean} out of 10, with no rated brew, tasting or cupping yet.`
  return ''
}

function BrewNext({ items }: { items: ShelfItem[] }) {
  const q = useQuery(recommendationQuery)
  if (q.isPending) return null
  if (q.isError) return <ErrorState error={q.error} onRetry={() => void q.refetch()} title="The next brew suggestion didn’t load" />
  const next = q.data.brew_next.items[0]
  // The suggestion is cached apart from the stock. One for a bag no longer on the shelf, or for a
  // coffee the stock now has as archived, is not shown.
  const bag = next && items.find((item) => item.bag.id === next.bag_id)?.bag
  if (!next || !bag || bag.coffee.is_archived) return null
  return (
    <section className="next-brew" aria-labelledby="next-brew-h">
      <h2 id="next-brew-h">Brew the {next.coffee.name} next</h2>
      <p className="muted">
        It ranks first among your active coffees in stock.
        {ratingSentence(next)} {formatGrams(bag.remaining_weight_mg)} is left.
        {next.resting && ' By your preference it is still resting.'}
      </p>
      {next.recipe && <PourSchedule versionId={next.recipe.version_id} label={next.recipe.label} />}
      <div className="next-brew__actions">
        <ButtonLink to={next.action.href} variant="primary">Brew this</ButtonLink>
        <Link to={`/coffees/${next.coffee.coffee_id}`} className="link next-brew__more">See this coffee</Link>
      </div>
    </section>
  )
}

interface Decision {
  key: string
  item: ShelfItem
  title: string
  detail: string
  to: string
  action: string
}

function decisions(items: ShelfItem[]): Decision[] {
  const low = items.filter((item) => item.low).map((item) => ({
    key: `low-${item.bag.id}`,
    item,
    title: `${item.bag.coffee.name} is nearly gone`,
    detail: `${formatGrams(item.bag.remaining_weight_mg)} of ${formatGrams(item.bag.purchased_weight_mg)}.${
      item.rating === null ? '' : ` You gave it ${item.rating} out of 10.`
    }${item.bag.coffee.is_archived ? ' Restore it to the library before buying it again.' : ''}`,
    to: `/coffees/${item.bag.coffee.id}`,
    // An archived coffee's page offers no new bag until it is restored.
    action: item.bag.coffee.is_archived ? 'Open the archived coffee' : 'Buy it again',
  }))
  const undated = items.filter((item) => item.bag.roast_date === null).map((item) => ({
    key: `date-${item.bag.id}`,
    item,
    title: `${item.bag.coffee.name} has no roast date`,
    detail: 'Without one, its rest cannot be tracked.',
    to: `/bags/${item.bag.id}`,
    action: 'Add the date',
  }))
  return [...low, ...undated]
}

/** What to brew and what needs attention, under the shelf. */
export function NextSteps() {
  const { items } = useShelf()
  if (!items || items.length === 0) return null
  const list = decisions(items)
  return (
    <div className="next-steps">
      <BrewNext items={items} />
      {list.length > 0 && (
        <section className="decisions" aria-labelledby="decisions-h">
          <h2 id="decisions-h">Needs a decision</h2>
          <ul>
            {list.map((d) => (
              <li key={d.key}>
                <span className="decisions__swatch" style={{ background: `var(--flavour-${d.item.family})` }} aria-hidden="true" />
                <div>
                  <h3>{d.title}</h3>
                  <p className="muted">{d.detail}</p>
                  <Link to={d.to} className="link decisions__action">
                    {d.action}
                    <span className="visually-hidden">: {d.item.bag.coffee.name}</span>
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
