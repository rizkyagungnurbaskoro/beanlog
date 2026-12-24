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
import { props } from './fakeDom.testutil'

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

describe('BagDialogs: what saving the edit dialog sends', () => {
  it.each([
    ['never touched', []],
    ['changed and then put back', ['2026-01-05', '']],
    ['typed as the value the refresh then brings', ['2026-02-03']],
  ])('sends only what differs from the bag when the roast date was %s', async (_, typed: string[]) => {
    const sent: unknown[] = []
    vi.stubGlobal('fetch', (_: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') sent.push(JSON.parse(String(init.body)))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, bag(1))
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
    const form = () => dialog().all('form')[0]
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My note' } }))
    // The first date field is the roast date; it starts empty.
    const roast = () => dialog().all('input').find((i) => (props(i).type as unknown) === 'date')!
    for (const value of typed) await act(async () => props(roast()).onChange({ target: { value } }))
    // Another device dated the roast; the refresh brings it in under the open dialog.
    await act(async () => {
      client.setQueryData(bagQuery(1).queryKey, { ...bag(1), roast_date: '2026-02-03' })
      await new Promise((resolve) => setTimeout(resolve))
    })
    expect(dialog().all('input').map((i) => props(i).value as unknown)).toContain('2026-02-03')
    await act(async () => props(form()).onSubmit({ preventDefault() {} }))
    expect(sent).toEqual([{ notes: 'My note' }])

    await act(async () => root.unmount())
  })

  it.each([
    ['rest_days', 'Rest before brewing', { rest_days: 7 }, '07', { rest_days: 10 }, null],
    ['price', 'Price', { price: '12.00', currency: 'USD' }, '12', { price: '15.00', currency: 'USD' }, null],
    ['rest_days across two refreshes', 'Rest before brewing', { rest_days: 7 }, '07', { rest_days: 10 }, { typed: '010', after: { rest_days: 12 } }],
    ['rest_days a refresh has already saved', 'Rest before brewing', { rest_days: 7 }, '8', { rest_days: 8 }, { typed: '', after: { rest_days: 12 } }],
  ])('does not send %s retyped to mean the same, over a newer one', async (_, label, before, typed, after, again) => {
    const sent: unknown[] = []
    vi.stubGlobal('fetch', (_url: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') sent.push(JSON.parse(String(init.body)))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, { ...bag(1), ...before })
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
    const input = () => dialog().all('label').find((l) => l.textContent.startsWith(label))!.parentNode!.all('input')[0]
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(input()).onChange({ target: { value: typed } }))
    expect(props(input()).value as unknown).toBe(typed)
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My note' } }))
    const refresh = (change: object) => act(async () => {
      client.setQueryData(bagQuery(1).queryKey, { ...bag(1), ...change })
      await new Promise((resolve) => setTimeout(resolve))
    })
    await refresh(after)
    if (again) {
      if (again.typed) await act(async () => props(input()).onChange({ target: { value: again.typed } }))
      await refresh(again.after)
    }
    // The field shows what the bag now holds.
    expect(String(props(input()).value)).toBe(String(Object.values(again?.after ?? after)[0]))
    await act(async () => props(dialog().all('form')[0]).onSubmit({ preventDefault() {} }))
    expect(sent).toEqual([{ notes: 'My note' }])

    await act(async () => root.unmount())
  })

  it('drops a typed amount when a refresh changes the price and currency, and says what was typed', async () => {
    const sent: unknown[] = []
    vi.stubGlobal('fetch', (_: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') sent.push(JSON.parse(String(init.body)))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, { ...bag(1), price: '12.00', currency: 'USD' })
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
    const field = (label: string, tag: string) => dialog().all('label').find((l) => l.textContent.startsWith(label))!.parentNode!.all(tag)[0]
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(field('Price', 'input')).onChange({ target: { value: '13' } }))
    await act(async () => {
      client.setQueryData(bagQuery(1).queryKey, { ...bag(1), price: '20.00', currency: 'EUR' })
      await new Promise((resolve) => setTimeout(resolve))
    })
    expect(props(field('Price', 'input')).value as unknown).toBe('20.00')
    expect(props(field('Currency', 'select')).value as unknown).toBe('EUR')
    expect(dialog().textContent).toContain('what you typed was not applied: price 13 USD.')
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My note' } }))
    await act(async () => props(dialog().all('form')[0]).onSubmit({ preventDefault() {} }))
    expect(sent).toEqual([{ notes: 'My note' }])

    await act(async () => root.unmount())
  })

  it('drops a roast date draft when another device saved a different one', async () => {
    const sent: unknown[] = []
    vi.stubGlobal('fetch', (_: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') sent.push(JSON.parse(String(init.body)))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, bag(1))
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
    const roast = () => dialog().all('input').find((i) => (props(i).type as unknown) === 'date')!
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(roast()).onChange({ target: { value: '2026-01-20' } }))
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My note' } }))
    await act(async () => {
      client.setQueryData(bagQuery(1).queryKey, { ...bag(1), roast_date: '2026-02-03' })
      await new Promise((resolve) => setTimeout(resolve))
    })
    expect(props(roast()).value as unknown).toBe('2026-02-03')
    expect(dialog().textContent).toContain('what you typed was not applied: roast date 2026-01-20.')
    await act(async () => props(dialog().all('form')[0]).onSubmit({ preventDefault() {} }))
    expect(sent).toEqual([{ notes: 'My note' }])

    await act(async () => root.unmount())
  })

  it.each([
    ['EUR', false],
    ['USD', true],
  ])('does not send the old amount with a picked currency when the amount changes elsewhere, now in %s', async (currency, warns) => {
    const sent: unknown[] = []
    vi.stubGlobal('fetch', (_: string, init?: RequestInit) => {
      if (init?.method === 'PATCH') sent.push(JSON.parse(String(init.body)))
      return new Promise(() => {})
    })
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(bagQuery(1).queryKey, { ...bag(1), price: '12.00', currency: 'USD' })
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
    const field = (label: string, tag: string) => dialog().all('label').find((l) => l.textContent.startsWith(label))!.parentNode!.all(tag)[0]
    await act(async () => props(container.all('button').find((b) => b.textContent === 'Edit details')!).onClick())
    await act(async () => props(field('Currency', 'select')).onChange({ target: { value: 'EUR' } }))
    await act(async () => props(dialog().all('textarea')[0]).onChange({ target: { value: 'My note' } }))
    await act(async () => {
      client.setQueryData(bagQuery(1).queryKey, { ...bag(1), price: '20.00', currency })
      await new Promise((resolve) => setTimeout(resolve))
    })
    expect(props(field('Price', 'input')).value as unknown).toBe('20.00')
    expect(dialog().textContent.includes('what you typed was not applied: currency EUR.')).toBe(warns)
    if (warns) {
      // Choosing it again is a choice made against the amount now shown.
      await act(async () => props(field('Currency', 'select')).onChange({ target: { value: 'EUR' } }))
      expect(dialog().textContent).not.toContain('was not applied')
    }
    await act(async () => props(dialog().all('form')[0]).onSubmit({ preventDefault() {} }))
    expect(sent).toEqual([warns ? { price: '20.00', currency: 'EUR', notes: 'My note' } : { notes: 'My note' }])

    await act(async () => root.unmount())
  })

})
