import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { Bag } from '../../api/types'
import { NextSteps } from './NextSteps'
import { recommendationQuery } from './useShelf'

function bag(left: number, archived = false): Bag {
  return {
    id: 1,
    coffee: { id: 1, name: 'Coffee 1', is_archived: archived },
    status: 'active',
    opening_state: 'opened',
    purchased_weight_mg: 250_000,
    remaining_weight_mg: left,
    roast_date: '2026-01-01',
    freshness: { days_since_roast: 5 },
  } as Bag
}

function render(stock: Bag, recommendation?: object): string {
  const client = new QueryClient()
  client.setQueryData(['bags', { shelf: true }], [stock])
  client.setQueryData(['coffees', { shelf: true }], [{ id: 1, tasting_notes: [], enjoyment_rating: null }])
  if (recommendation) client.setQueryData(['intel', 'recommendations'], { brew_next: { items: [recommendation] } })
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <NextSteps />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('NextSteps', () => {
  it.each([
    ['assessments', 'Your rated assessments average 8.4 out of 10, with each kind weighted equally.', 'catalogue rating'],
    ['catalogue', 'Its catalogue rating is 8.4 out of 10, with no rated brew, tasting or cupping yet.', 'average'],
  ])('words a rating from %s for what it is', (basis, sentence, never) => {
    const html = render(bag(100_000), {
      coffee: { coffee_id: 1, name: 'Coffee 1' },
      bag_id: 1,
      mean: 8.4,
      remaining_mg: 100_000,
      resting: false,
      recipe: null,
      reasons: [{ component: 'enjoyment', basis }],
      action: { href: '/lab/brew' },
    })
    expect(html).toContain('Brew the Coffee 1 next')
    expect(html).toContain('It ranks first among your active coffees in stock.')
    expect(html).toContain(sentence)
    // One basis covers brews, tastings and cuppings, so a cupping-only score must not be called either of the others.
    if (basis === 'assessments') expect(html).not.toMatch(/rated brews|and tastings/)
    expect(html).not.toContain(never)
  })

  it('drops a cached suggestion for a bag that is no longer on the shelf', () => {
    const html = render(bag(100_000), {
      coffee: { coffee_id: 2, name: 'Coffee 2' },
      bag_id: 2,
      mean: null,
      remaining_mg: 100_000,
      resting: false,
      recipe: null,
      reasons: [],
      action: { href: '/lab/brew?bag=2' },
    })
    expect(html).not.toContain('Coffee 2')
    expect(html).not.toContain('Brew this')
  })

  it('drops a cached suggestion for a coffee the stock now has as archived', () => {
    const html = render(bag(100_000, true), {
      coffee: { coffee_id: 1, name: 'Coffee 1' },
      bag_id: 1,
      mean: null,
      remaining_mg: 100_000,
      resting: false,
      recipe: null,
      reasons: [],
      action: { href: '/lab/brew?bag=1' },
    })
    expect(html).not.toContain('ranks first')
    expect(html).not.toContain('Brew this')
  })

  it('does not offer to buy an archived coffee again', () => {
    const html = render(bag(20_000, true))
    expect(html).not.toContain('>Buy it again<')
    expect(html).toContain('Open the archived coffee')
  })

  it('says how to reconnect and offers a retry when the suggestion is opened offline', async () => {
    onlineManager.setOnline(false)
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(['bags', { shelf: true }], [bag(100_000)])
    client.setQueryData(['coffees', { shelf: true }], [{ id: 1, tasting_notes: [], enjoyment_rating: null }])
    // Would never settle if the request were paused while offline.
    await client.prefetchQuery(recommendationQuery)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <NextSteps />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    onlineManager.setOnline(true)
    vi.unstubAllGlobals()
    expect(html).toContain('The next brew suggestion didn’t load')
    expect(html).toContain('Check your connection and try again.')
    expect(html).toMatch(/<button[^>]*>Try again<\/button>/)
  })
})
