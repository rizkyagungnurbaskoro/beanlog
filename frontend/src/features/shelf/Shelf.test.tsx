import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { Bag, Coffee } from '../../api/types'
import { BagRow } from '../inventory/BagRow'
import { bagQuery } from '../inventory/bagQueries'
import { cssRules, declared } from './cssRules.testutil'
import { Shelf } from './Shelf'
import { shelfHeadline, shelfItems, stockLine } from './shelfItems'
import { catalogQuery, historyQuery, stockQuery } from './useShelf'

function bag(id: number, left: number, days: number | null, opening: Bag['opening_state'] = 'opened'): Bag {
  return {
    id,
    coffee: { id, name: `Coffee ${id}` },
    status: 'active',
    opening_state: opening,
    purchased_weight_mg: 250_000,
    remaining_weight_mg: left,
    roast_date: days === null ? null : '2026-01-01',
    freshness: { days_since_roast: days },
  } as Bag
}
const coffee = {
  id: 1,
  enjoyment_rating: null,
  tasting_notes: [{ id: 2, note: 'lime', position: 1 }, { id: 1, note: 'jasmine', position: 0 }],
} as unknown as Coffee

function render(bags: Bag[]): string {
  const client = new QueryClient()
  client.setQueryData(['bags', { shelf: true }], bags)
  client.setQueryData(['coffees', { shelf: true }], [coffee, { id: 2, tasting_notes: [] }])
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Shelf />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('shelf', () => {
  it('makes each bag in stock a link that reads name, grams, age and first note', () => {
    const html = render([bag(1, 98_800, 45), bag(2, 250_000, null, 'unopened'), bag(3, 0, 10)])
    expect(html).toContain('aria-label="Coffee 1, 98.8 g left, 45 days since roast, jasmine"')
    expect(html).toContain('aria-label="Coffee 2, 250 g left, no roast date, no tasting notes yet"')
    expect(html).toContain('href="/bags/1"')
    expect(html).not.toContain('href="/bags/3"')
    expect(html).toContain('>?<')
    expect(html).toContain('250 g, no roast date')
    expect(html).toContain('var(--flavour-floral)')
    expect(html).toContain('var(--flavour-none)')
    expect(html).toContain('Two bags on the shelf')
  })

  it.each([
    ['never had a bag', 0, undefined, 'h1', 'Add your first coffee', 'Start with a bag you have open'],
    ['used up its bags', 2, undefined, 'h1', 'Add your first coffee', 'No bag has coffee left in it.'],
    ['is still asking', undefined, undefined, 'h1', 'Add your first coffee', 'Only the name is required.'],
    ['is on a bag page', 1, 4, 'h2', 'Add your first coffee', 'No bag has coffee left in it.'],
  ])('keeps the empty shelf and its action when it %s', (_, total, currentId, tag, action, lede) => {
    const client = new QueryClient()
    client.setQueryData(['bags', { shelf: true }], [bag(4, 0, 10)])
    client.setQueryData(['coffees', { shelf: true }], [])
    if (total !== undefined) client.setQueryData(['bags', { any: true }], { items: [], total })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Shelf currentId={currentId} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain(`<${tag} class="shelf-band__title">Your shelf is empty`)
    expect(html).toContain(action)
    expect(html).toContain(lede)
  })

  it('shows the empty shelf when the catalogue fails but there are no bags', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(['bags', { shelf: true }], [])
    client.setQueryData(['bags', { any: true }], { items: [], total: 0 })
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    try {
      await client.prefetchQuery(catalogQuery)
    } finally {
      vi.unstubAllGlobals()
    }
    expect(client.getQueryState(catalogQuery.queryKey)?.status).toBe('error')
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Shelf />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain('Your shelf is empty')
    expect(html).toContain('Add your first coffee')
    expect(html).not.toContain('didn’t load')
  })

  it.each([stockQuery, catalogQuery, historyQuery, bagQuery(1)])('fails instead of waiting when offline ($queryKey)', async (options) => {
    onlineManager.setOnline(false)
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    try {
      const request = new QueryClient().fetchQuery({ ...options, retry: false } as typeof stockQuery)
      await expect(request).rejects.toMatchObject({ kind: 'network' })
    } finally {
      onlineManager.setOnline(true)
      vi.unstubAllGlobals()
    }
  })

  it('keeps a sealed bag sealed after a stock adjustment', () => {
    const [item] = shelfItems([bag(1, 240_000, 5, 'unopened')], [])
    expect(item.opened).toBe(false)
    expect(stockLine(item)).toBe('240 g of 250, sealed')
  })

  it('orders by age, undated last, and states what is nearly gone', () => {
    const items = shelfItems([bag(1, 200_000, null), bag(2, 24_000, 3), bag(3, 100_000, 30)], [])
    expect(items.map((i) => i.bag.id)).toEqual([3, 2, 1])
    expect(shelfHeadline(items)).toBe('Three bags on the shelf, one nearly gone')
    expect(stockLine(items[0])).toBe('100 g of 250')
  })
})

describe('shelf layout', () => {
  it('wraps a long roaster name in an inventory row', async () => {
    const name = 'R'.repeat(200)
    const long = {
      ...bag(1, 98_800, 45),
      coffee: { id: 1, name: 'Coffee 1', roaster_name: name, origin_country: null, process: null },
      freshness: { state: 'ready', label: 'Ready', detail: '', days_since_roast: 45 },
    } as unknown as Bag
    const html = renderToStaticMarkup(<MemoryRouter><ul><BagRow bag={long} /></ul></MemoryRouter>)
    expect(html).toContain(`<p class="bag-row__roaster">${name}</p>`)
    const rule = declared(await cssRules('../inventory/inventory.css'), '.bag-row__roaster')
    expect(rule).toContain('overflow-wrap: anywhere;')
    expect(rule).toContain('min-width: 0;')
  })

  it.each([
    ['shelf.css', '.next-steps .btn'],
    ['shelf.css', '.next-brew__more'],
    ['shelf.css', '.decisions__action'],
    ['shelf.css', '.shelf-band__link'],
    ['shelf.css', '.shelf-band__actions .btn'],
    ['shelf.css', '.shelf-failed .btn'],
    ['../inventory/inventory.css', '.bag-row__name'],
    ['../inventory/inventory.css', '.bag-records__register'],
    ['../inventory/inventory.css', '.bag-page__coffee'],
  ])('gives %s %s a 44 px target', async (file, selector) => {
    expect(declared(await cssRules(file), selector)).toContain('min-height: var(--tap);')
  })

  it('pulls the espresso band up only when the preview notice is not above it', async () => {
    const pulled = (await cssRules('shelf.css')).filter((rule) => /margin(-top)?:\s*calc\(-1/.test(rule.body))
    expect(pulled.length).toBeGreaterThan(0)
    // The notice is main's first child, so a `:first-child` wrapper or nav cannot sit below it.
    for (const selector of pulled.flatMap((rule) => rule.selectors)) {
      expect(selector).toMatch(/^(\.main > div:first-child > \.shelf-band|\.section-pages:first-child)/)
    }
  })
})

describe('a coffee registered between the stock and catalogue readings', () => {
  const show = (client: QueryClient) => renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Shelf />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  const seeded = () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(stockQuery.queryKey, [bag(1, 98_800, 45), bag(2, 200_000, 5)])
    client.setQueryData(catalogQuery.queryKey, [coffee])
    return client
  }

  it('is read by id, so its bag keeps its note and colour', () => {
    const client = seeded()
    client.setQueryData(['coffee', 2], { ...coffee, id: 2, tasting_notes: [{ id: 3, note: 'cocoa', position: 0 }] })
    expect(show(client)).toContain('aria-label="Coffee 2, 200 g left, 5 days since roast, cocoa"')
  })

  it('is waited for rather than shown without notes', () => {
    expect(show(seeded())).not.toContain('no tasting notes yet')
  })

  it('warns when it cannot be read', async () => {
    const client = seeded()
    await client.prefetchQuery({ queryKey: ['coffee', 2], queryFn: () => Promise.reject(new Error('unreachable')) })
    expect(show(client)).toContain('Your shelf didn’t refresh')
  })
})

describe('shelf refresh that fails', () => {
  it.each([
    ['bags, with bags saved', [bag(1, 98_800, 45)], stockQuery, 'href="/bags/1"'],
    ['notes, with bags saved', [bag(1, 98_800, 45)], catalogQuery, 'href="/bags/1"'],
    ['bags, with an empty shelf saved', [], stockQuery, 'Your shelf is empty'],
  ])('warns and offers a retry: %s', async (_, saved, failing, still) => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(stockQuery.queryKey, saved)
    client.setQueryData(catalogQuery.queryKey, [coffee])
    await client.prefetchQuery(failing as typeof stockQuery)
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Shelf />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    vi.unstubAllGlobals()
    expect(html).toContain('Your shelf didn’t refresh, so it may be out of date')
    expect(html).toMatch(/<button[^>]*>Try again<\/button>/)
    expect(html).toContain(still)
  })
})
