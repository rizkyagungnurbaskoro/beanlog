import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterAll, describe, expect, it, vi } from 'vitest'
import type { Bag } from '../../api/types'
import { ToastProvider } from '../../components/Toast'
import { catalogQuery, stockQuery } from '../shelf/useShelf'
import { BagDetailPage } from './BagDetailPage'
import { bagQuery } from './bagQueries'
import { props, type FakeElement } from './fakeDom.testutil'

const document = await vi.hoisted(async () => (await import('./fakeDom.testutil')).installFakeDom())
afterAll(() => vi.unstubAllGlobals())

const bag = (id: number) => ({
  id,
  coffee: { id, name: `Coffee ${id}`, roaster_name: null },
  status: 'active',
  opening_state: 'unopened',
  purchased_weight_mg: 250_000,
  remaining_weight_mg: 250_000,
  opened_on: null,
  purchased_on: null,
  roast_date: null,
  rest_days: null,
  price: null,
  currency: null,
  notes: `Notes of bag ${id}`,
  freshness: { days_since_roast: null, effective_rest_days: null, rest_period_reached: null, ready_from: null },
}) as Bag

const entry = {
  id: 71, event_type: 'consumption', delta_mg: -15_000, effective_delta_mg: null, corrects_event_id: null,
  reason: 'Entry of bag 1', occurred_at: '2026-01-01T00:00:00Z',
}

describe('BagDetailPage between bags', () => {
  it('drops the dialog, its draft and the ledger position when the bag changes', async () => {
    const requests: string[] = []
    vi.stubGlobal('fetch', (url: string) => {
      requests.push(String(url))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    for (const id of [1, 2]) client.setQueryData(bagQuery(id).queryKey, bag(id))
    client.setQueryData(stockQuery.queryKey, [])
    client.setQueryData(catalogQuery.queryKey, [])
    for (const type of ['', 'consumption']) {
      for (const offset of [0, 20]) {
        const items = [{ ...entry, reason: offset ? 'Older entry of bag 1' : entry.reason }]
        client.setQueryData(['events', 1, { offset, type }], { items, total: 40, limit: 20, offset })
      }
    }

    const router = createMemoryRouter([{ path: '/bags/:bagId', element: <BagDetailPage /> }], { initialEntries: ['/bags/1'] })
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container as unknown as Element)
    const go = (to: string | number) => act(async () => { await router.navigate(to as string) })
    const button = (name: string) => container.all('button').find((b) => b.textContent === name)
    const click = (element: FakeElement) => act(async () => props(element).onClick())
    const filter = () => container.all('select').find((s) => s.textContent.startsWith('All entries'))!
    const openDialogs = () => container.all('dialog').filter((d) => d.open)
    const notes = () => openDialogs()[0].all('textarea')[0]

    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </QueryClientProvider>,
    ))
    expect(container.textContent).toContain('Entry of bag 1')
    expect(button('Correct')).toBeDefined()
    await act(async () => props(filter()).onChange({ target: { value: 'consumption' } }))
    await click(button('Next')!)
    expect(container.textContent).toContain('Older entry of bag 1')

    // Bag 2's ledger never arrives: nothing of bag 1's may stand in for it.
    await go('/bags/2')
    expect(container.textContent).toContain('Coffee 2, bag #2')
    expect(container.textContent).not.toContain('entry of bag 1')
    expect(container.textContent).not.toContain('Entry of bag 1')
    expect(button('Correct')).toBeUndefined()
    expect(props(filter()).value as unknown).toBe('')
    const ledger = requests.filter((url) => url.includes('/bags/2/events'))
    expect(ledger).toHaveLength(1)
    expect(ledger[0]).toContain('offset=0')
    expect(ledger[0]).not.toContain('event_type')

    await click(button('Edit details')!)
    await act(async () => props(notes()).onChange({ target: { value: 'Draft written for bag 2' } }))
    expect(props(notes()).value as unknown).toBe('Draft written for bag 2')

    // Browser Back, with bag 1 still cached: the dialog is gone, so bag 1 cannot take bag 2's draft.
    await go(-1)
    expect(container.textContent).toContain('Coffee 1, bag #1')
    expect(openDialogs()).toHaveLength(0)
    await click(button('Edit details')!)
    expect(props(notes()).value as unknown).toBe('Notes of bag 1')

    await act(async () => root.unmount())
  })
})
