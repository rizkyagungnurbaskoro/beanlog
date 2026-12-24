import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Bag } from '../../api/types'
import { ToastProvider } from '../../components/Toast'
import { BagDetailPage } from './BagDetailPage'
import { bagQuery } from './bagQueries'
import { props } from './fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { catalogQuery, stockQuery } from '../shelf/useShelf'

const document = await vi.hoisted(async () => (await import('./fakeDom.testutil')).installFakeDom())

afterEach(() => {
  onlineManager.setOnline(true)
  // The fake DOM is installed once for the file, so only the fetch stub is undone.
  vi.stubGlobal('fetch', undefined)
})

function render(client: QueryClient): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/bags/1']}>
          <Routes>
            <Route path="/bags/:bagId" element={<BagDetailPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

const sample = {
  id: 1,
  coffee: { id: 1, name: 'Sample coffee', roaster_name: null },
  status: 'active',
  opening_state: 'unopened',
  purchased_weight_mg: 250_000,
  remaining_weight_mg: 250_000,
  roast_date: null,
  price: null,
  currency: null,
  freshness: { days_since_roast: null, effective_rest_days: null, rest_period_reached: null, ready_from: null },
} as Bag

describe('BagDetailPage', () => {
  it('says how to reconnect and offers a retry when an uncached bag is opened offline', async () => {
    onlineManager.setOnline(false)
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    // Would never settle if the request were paused while offline.
    await client.prefetchQuery(bagQuery(1))
    const html = render(client)
    expect(html).not.toContain('Getting your shelf')
    expect(html).toContain('Check the connection, then try again.')
    expect(html).toMatch(/<button[^>]*>Try again<\/button>/)
  })

  it('keeps a loaded bag on screen and warns with a retry when a refresh fails', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(bagQuery(1).queryKey, sample)
    await client.prefetchQuery(bagQuery(1))
    expect(client.getQueryState(bagQuery(1).queryKey)?.status).toBe('error')
    const html = render(client)
    expect(html).toContain('Sample coffee, bag #1')
    expect(html).toContain('This bag didn’t refresh, so it may be out of date')
    expect(html).toContain('Check your connection and try again.')
    expect(html).toMatch(/<button[^>]*>Try again<\/button>/)
  })

  it('keeps the retry when a refresh of a loaded bag answers not found', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response('{}', { status: 404 })))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(bagQuery(1).queryKey, sample)
    await client.prefetchQuery(bagQuery(1))
    const html = render(client)
    expect(html).toContain('This bag didn’t refresh, so it may be out of date')
    expect(html).toMatch(/<button[^>]*>Try again<\/button>/)
  })

  it('keeps the open edit dialog and its draft when a refresh fails, with the warning and retry inside', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, sample)
    client.setQueryData(stockQuery.queryKey, [])
    client.setQueryData(catalogQuery.queryKey, [])
    const router = createMemoryRouter([{ path: '/bags/:bagId', element: <BagDetailPage /> }], { initialEntries: ['/bags/1'] })
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container as unknown as Element)
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </QueryClientProvider>,
    ))
    const dialog = () => container.all('dialog').find((d) => d.open)!
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My draft' } }))
    expect(dialog().textContent).not.toContain('didn’t refresh')

    await act(async () => {
      await client.refetchQueries({ queryKey: bagQuery(1).queryKey })
      await new Promise((resolve) => setTimeout(resolve))
    })
    expect(client.getQueryState(bagQuery(1).queryKey)?.status).toBe('error')
    expect(dialog().textContent).toContain('Edit bag details')
    expect(dialog().textContent).toContain('This bag didn’t refresh, so it may be out of date')
    expect(dialog().all('button').map((b) => b.textContent)).toContain('Try again')
    expect(props(dialog().all('textarea')[0]).value as unknown).toBe('My draft')

    await act(async () => root.unmount())
  })

  it('shows only the shelf skeleton while an uncached bag is loading, even with the shelf saved', () => {
    vi.stubGlobal('fetch', () => new Promise(() => {}))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(stockQuery.queryKey, [])
    client.setQueryData(catalogQuery.queryKey, [])
    const html = render(client)
    expect(html).toContain('Getting your shelf')
    expect(html).toContain('shelf-blank__bag')
    expect(html).not.toContain('skeleton')
    expect(html).not.toContain('Your shelf is empty')
  })

  it('wraps a long roaster name, keeps fields tall enough and writes freshness without dots', async () => {
    const roaster = 'r'.repeat(200)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(bagQuery(1).queryKey, {
      ...sample,
      coffee: { ...sample.coffee, roaster_name: roaster },
      roast_date: '2026-01-01',
      freshness: { days_since_roast: 12, effective_rest_days: 7, rest_period_reached: true, ready_from: '2026-01-08', rest_source: 'bag' },
    })
    const html = render(client)
    expect(html).toMatch(new RegExp(`class="link bag-page__coffee"[^>]*>Coffee from ${roaster}<`))
    expect(html).toContain('Day 12 since roast, your 7-day preference')
    expect(html).not.toContain('·')

    const rules = await cssRules('../inventory/inventory.css')
    expect(declared(rules, '.bag-page__coffee')).toContain('overflow-wrap: anywhere;')
    expect(declared(rules, '.bag-page__coffee')).toContain('min-width: 0;')
    // The edit dialog is rendered inside .bag-page, so its fields take this rule.
    expect(declared(rules, ':is(.bag-records, .bag-page) :is(.btn, .input, .select, .segmented button)')).toContain('min-height: var(--tap);')
  })
})
