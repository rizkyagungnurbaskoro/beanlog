import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import type { Coffee } from '../../api/types'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { libraryQuery, readFilters, serverQuery } from './coffeeFilters'
import { LibraryPage } from './LibraryPage'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
afterAll(() => vi.unstubAllGlobals())

function coffee(id: number, name: string, note: string, process: string): Coffee {
  return {
    id,
    name,
    country: 'Ethiopia',
    process,
    roast_level: null,
    is_blend: false,
    is_archived: false,
    enjoyment_rating: null,
    tasting_notes: [{ id, note, position: 0 }],
    remaining_weight_mg: 250_000,
    purchased_weight_mg: 250_000,
  } as Coffee
}

const SHELF = [
  coffee(1, 'Nyeri', 'blackcurrant', 'Washed'),
  coffee(2, 'Kayanza', 'strawberry', 'Natural'),
  coffee(3, 'Guji', 'jasmine', 'Washed'),
  coffee(4, 'Tarrazu', 'apricot', 'Honey'),
]
const ALL = SHELF.map((c) => c.name)

let unmount: (() => Promise<void>) | undefined
afterEach(async () => {
  await unmount?.()
  unmount = undefined
})

/** The page under a real router, with the list already loaded for each search. */
async function open(url: string) {
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  for (const [q, list] of [['', SHELF], ['ny', SHELF.slice(0, 1)]] as const) {
    const filters = readFilters(new URLSearchParams(q ? { q } : {}))
    client.setQueryData(libraryQuery(serverQuery(filters)).queryKey, [...list])
  }
  const router = createMemoryRouter([{ path: '/library', element: <LibraryPage /> }], { initialEntries: [url] })
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container as unknown as Element)
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  ))
  unmount = () => act(async () => root.unmount())

  const button = (name: string) => container.all('button').find((b) => b.textContent === name)!
  const search = () => container.all('input').find((i) => i.getAttribute('id') === 'lib-q')!
  const run = (action: () => unknown) => act(async () => { await action() })
  return {
    button,
    search,
    heading: () => container.all('h1')[0],
    listed: () => container.all('a')
      .filter((a) => a.getAttribute('class')?.includes('coffee-line__link'))
      .map((a) => a.textContent),
    url: () => router.state.location.search,
    click: (name: string) => run(() => props(button(name)).onClick()),
    back: () => run(() => router.navigate(-1)),
    type: (value: string) => run(() => props(search()).onChange({ target: { value } })),
    leaveSearch: () => run(() => props(search()).onBlur()),
    enter: () => run(() => props(container.all('form')[0]).onSubmit({ preventDefault() {} })),
  }
}
const value = (element: FakeElement) => props(element).value as unknown

describe('coffee flavour filter, used', () => {
  it('puts a clicked flavour in the URL, and Back returns the filter before it', async () => {
    const page = await open('/library')
    expect(page.listed()).toHaveLength(4)

    await page.click('Berry 2')
    expect(page.url()).toBe('?flavour=berry')
    expect(page.listed()).toEqual(['Nyeri', 'Kayanza'])

    await page.click('Washed 2')
    expect(page.url()).toBe('?flavour=berry&process=Washed')
    expect(page.listed()).toEqual(['Nyeri'])

    await page.back()
    expect(page.url()).toBe('?flavour=berry')
    expect(page.listed()).toEqual(['Nyeri', 'Kayanza'])
    expect(props(page.button('Berry 2'))['aria-pressed'] as unknown).toBe(true)

    await page.back()
    expect(page.url()).toBe('')
    expect([...page.listed()].sort()).toEqual([...ALL].sort())
  })

  it('keeps one of two unmatched filters, moves focus to the headline and comes back', async () => {
    const page = await open('/library?flavour=floral&process=Honey')
    expect(page.listed()).toEqual([])
    const focus = vi.spyOn(page.heading(), 'focus')

    await page.click('Keep Honey only')
    expect(page.url()).toBe('?process=Honey')
    expect(page.listed()).toEqual(['Tarrazu'])
    expect(focus).toHaveBeenCalled()

    await page.back()
    expect(page.url()).toBe('?flavour=floral&process=Honey')
    expect(page.listed()).toEqual([])

    await page.click('Keep Floral only')
    expect(page.url()).toBe('?flavour=floral')
    expect(page.listed()).toEqual(['Guji'])
  })

  it('removes one of three filters', async () => {
    const page = await open('/library?flavour=floral&process=Honey&stock=in')
    await page.click('Remove Honey')
    expect(page.url()).toBe('?flavour=floral&stock=in')
    expect(page.listed()).toEqual(['Guji'])
  })

  it('keeps a typed search when a chip is clicked, and Back undoes them in turn', async () => {
    const page = await open('/library')
    await page.type('ny')
    await page.leaveSearch()
    await page.click('Berry 1')
    expect(page.url()).toBe('?q=ny&flavour=berry')
    expect(page.listed()).toEqual(['Nyeri'])

    await page.back()
    expect(page.url()).toBe('?q=ny')
    expect(value(page.search())).toBe('ny')

    await page.back()
    expect(page.url()).toBe('')
    expect(value(page.search())).toBe('')
    expect(page.listed()).toHaveLength(4)
  })

  it('adds no history entry for Enter on an unchanged search', async () => {
    const page = await open('/library')
    await page.click('Berry 2')
    await page.enter()
    await page.back()
    expect(page.url()).toBe('')
  })
})
