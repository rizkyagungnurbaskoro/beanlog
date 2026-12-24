import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Session } from '../../api/brewing'
import { BagContext } from './Brew'

const draft = (rest_period_reached: boolean | null, effective_rest_days: number | null) => ({
  status: 'draft', roast_age_days: 10,
  bag: {
    id: 3, remaining_weight_mg: 98800, purchased_weight_mg: 250000, roast_date: '2026-12-12',
    freshness: { rest_period_reached, effective_rest_days, days_since_roast: 12, ready_from: '2026-12-30' },
  },
}) as unknown as Session

const render = (s: Session) => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(BagContext, { s })))

describe('Brew draft bag section', () => {
  it.each([
    ['has reached its rest period', draft(true, 7), 'Day 12 since roast, your 7-day preference'],
    ['has no resting preference', draft(null, null), 'Day 12 since roast, set rest days to track readiness'],
    ['is still resting', draft(false, 21), '(your 21-day preference)'],
  ])('has no middle dot when the bag %s', (_, session, detail) => {
    const html = render(session)
    expect(html).toContain('Bag #3')
    expect(html).toContain('Roasted 10 days before this brew')
    expect(html).toContain(detail)
    expect(html).not.toContain('·')
  })
})
