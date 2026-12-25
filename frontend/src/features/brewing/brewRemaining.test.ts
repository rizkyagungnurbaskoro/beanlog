import { createElement } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Session } from '../../api/brewing'
import { parseGramsToMg } from '../../lib/format'
import { brewRemaining, brewsLeftLine } from './brewRemaining'
import { BagForecast } from './BrewSaveForm'

const mg = (grams: string) => parseGramsToMg(grams)

describe('brewRemaining', () => {
  it('leaves 83.8 g from 98.8 g after a 15 g dose, with no rounding drift', () => {
    expect(brewRemaining(98_800, mg('15'))).toEqual({ kind: 'ok', nowMg: 98_800, afterMg: 83_800, brewsLeft: 5 })
    expect(brewRemaining(98_800, mg('15.2'))).toMatchObject({ afterMg: 83_600 })
    expect(brewRemaining(15_000, mg('15'))).toMatchObject({ kind: 'ok', afterMg: 0, brewsLeft: 0 })
  })

  it('never reports a negative weight for a dose larger than what is left', () => {
    expect(brewRemaining(10_000, mg('15'))).toEqual({ kind: 'short', nowMg: 10_000, shortMg: 5_000 })
    expect(brewRemaining(0, mg('15'))).toEqual({ kind: 'short', nowMg: 0, shortMg: 15_000 })
  })

  it('claims nothing when a weight is missing', () => {
    for (const left of [null, undefined, Number.NaN]) expect(brewRemaining(left, 15_000)).toEqual({ kind: 'unknown' })
    for (const dose of [null, undefined, 0, mg(''), mg('fifteen')]) expect(brewRemaining(98_800, dose)).toEqual({ kind: 'no-dose', nowMg: 98_800 })
  })

  it('says how many more brews that is', () => {
    expect(brewsLeftLine(5, '15 g')).toBe('Enough for five more brews at 15 g.')
    expect(brewsLeftLine(1, '15 g')).toBe('Enough for one more brew at 15 g.')
    expect(brewsLeftLine(0, '15 g')).toBe('Not enough for another brew at 15 g.')
  })
})

describe('BagForecast', () => {
  const session = {
    coffee_id: 1,
    bag: { id: 3, remaining_weight_mg: 98_800, purchased_weight_mg: 250_000, freshness: { days_since_roast: 45 } },
  } as unknown as Session
  const render = (doseMg: number | null) => {
    const client = new QueryClient()
    client.setQueryData(['coffee', 1], { tasting_notes: [{ note: 'jasmine', position: 0 }] })
    return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(BagForecast, { s: session, doseMg })))
  }

  it('shows what will be left before saving, on the shared bag at its height now', () => {
    const html = render(15_000)
    expect(html).toContain('>83.8 g</p>')
    expect(html).toContain('98.8 g now, less 15 g')
    expect(html).toContain('coffee-bag')
    expect(html).toContain('var(--flavour-floral)')
    expect(html).toContain('>45<')
    expect(html).toContain('height:130px') // 240 × (0.24 + 0.76 × 98.8 / 250)
    expect(html).not.toContain('--from-height') // the bag moves only after a save
  })

  it('explains an oversized dose without a negative figure', () => {
    const html = render(100_000)
    expect(html).toContain('That is 1.2 g more than the bag holds')
    expect(html).not.toContain('−')
  })
})
