import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import type { Coffee } from '../../api/types'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { ToastProvider } from '../../components/Toast'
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
async function open(url: string, searches: [string, Coffee[]][] = [], cached: [readonly unknown[], unknown][] = []) {
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
  for (const [q, list] of [['', SHELF], ['ny', SHELF.slice(0, 1)], ...searches] as [string, Coffee[]][]) {
    const filters = readFilters(new URLSearchParams(q ? { q } : {}))
    client.setQueryData(libraryQuery(serverQuery(filters)).queryKey, [...list])
  }
  for (const [key, data] of cached) client.setQueryData(key, data)
  const router = createMemoryRouter(
    [{ path: '/library', element: <LibraryPage /> }, { path: '/coffees/:coffeeId', element: <p>Coffee page</p> }],
    { initialEntries: [url] },
  )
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
  unmount = () => act(async () => root.unmount())

  const button = (name: string) => container.all('button').find((b) => b.textContent === name)!
  const search = () => container.all('input').find((i) => i.getAttribute('id') === 'lib-q')!
  const run = (action: () => unknown) => act(async () => { await action() })
  return {
    button,
    search,
    refetch: (queryKey: readonly unknown[]) => run(() => client.refetchQueries({ queryKey })),
    roaster: () => container.all('select').find((s) => s.getAttribute('id') === 'lib-roaster')!,
    choose: (element: FakeElement, value: string) => run(() => props(element).onChange({ target: { value } })),
    text: () => container.textContent,
    /** A mouse press on the chip or action block holding the button; says whether it kept focus where it was. */
    press: async (name: string) => {
      const link = () => container.all('a').find((a) => a.textContent === name)!
      let node = (button(name) ?? link()) as FakeElement
      while (!props(node).onMouseDown) node = node.parentNode as FakeElement
      const preventDefault = vi.fn()
      await run(() => props(node).onMouseDown({ preventDefault }))
      return preventDefault.mock.calls.length > 0
    },
    all: (tag: string) => container.all(tag),
    heading: () => container.all('h1')[0],
    listed: () => container.all('a')
      .filter((a) => a.getAttribute('class')?.includes('coffee-line__link'))
      .map((a) => a.textContent),
    url: () => router.state.location.search,
    path: () => router.state.location.pathname,
    row: (name: string) => container.all('a').find((a) => a.textContent === name)!,
    /** A plain left click on a link held from before, unless told otherwise. */
    open: (element: FakeElement, keys: { metaKey?: boolean } = {}) => run(() => {
      const event = {
        button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, ...keys,
        defaultPrevented: false,
        currentTarget: element,
        preventDefault() { this.defaultPrevented = true },
      }
      return props(element).onClick(event)
    }),
    click: (name: string) => run(() => props(button(name)).onClick()),
    /** For an element held from before: the page must not have replaced it. */
    clickElement: (element: FakeElement) => run(() => props(element).onClick()),
    back: () => run(() => router.navigate(-1)),
    type: (value: string) => run(() => props(search()).onChange({ target: { value } })),
    /** Focus leaves the search box, for another control or for nowhere. */
    leaveSearch: (to: unknown = null) => run(() => props(search()).onBlur({ relatedTarget: to })),
    keepsScroll: () => router.state.preventScrollReset,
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
    expect(page.keepsScroll()).toBe(true)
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

  it('gives Honey and honey their own chips, URL values and coffees', async () => {
    const list = [coffee(1, 'Upper', 'jasmine', 'Honey'), coffee(2, 'Lower', 'jasmine', 'honey')]
    const page = await open('/library?sort=-created_at', [], [
      [libraryQuery(serverQuery(readFilters(new URLSearchParams('sort=-created_at')))).queryKey, list],
    ])

    await page.click('Honey 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('Honey')
    expect(page.listed()).toEqual(['Upper'])

    await page.click('honey 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('honey')
    expect(page.listed()).toEqual(['Lower'])
  })

  it('keeps a leading U+FEFF in the process, which the API saves, from chip to URL to coffees', async () => {
    const marked = '\uFEFFHoney'
    const list = [coffee(1, 'Plain', 'jasmine', 'Honey'), coffee(2, 'Marked', 'jasmine', marked)]
    const page = await open('/library?sort=-created_at', [], [
      [libraryQuery(serverQuery(readFilters(new URLSearchParams('sort=-created_at')))).queryKey, list],
    ])

    await page.click(`${marked} (other spelling) 1`)
    expect(new URLSearchParams(page.url()).get('process')).toBe(marked)
    expect(page.listed()).toEqual(['Marked'])
    expect(props(page.button(`${marked} (other spelling) 1`))['aria-pressed'] as unknown).toBe(true)

    await page.click('Honey 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('Honey')
    expect(page.listed()).toEqual(['Plain'])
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

  it('keeps a press from leaving an unapplied search, on chips and on coffee rows alike', async () => {
    const page = await open('/library')
    expect(await page.press('Berry 2')).toBe(false)
    expect(await page.press('Nyeri')).toBe(false)
    await page.type('zz')
    expect(await page.press('Berry 2')).toBe(true)
    expect(await page.press('Nyeri')).toBe(true)
  })

  it('lands both a blur commit and the click on the same chip, over a cached empty search', async () => {
    const page = await open('/library', [['zz', []]])
    await page.type('zz')
    const chip = page.button('Berry 2')
    await page.leaveSearch()
    expect(page.url()).toBe('?q=zz')
    expect(chip.isConnected).toBe(true)
    await page.clickElement(chip)
    expect(page.url()).toBe('?q=zz&flavour=berry')
    expect(chip.isConnected).toBe(true)
  })

  it('lands both the typed search and a click on a coffee row', async () => {
    const page = await open('/library', [['zz', []]])
    await page.type('zz')
    expect(await page.press('Nyeri')).toBe(true)
    await page.open(page.row('Nyeri'))
    expect(page.path()).toBe('/coffees/1')
    await page.back()
    expect(page.path()).toBe('/library')
    expect(page.url()).toBe('?q=zz')
  })

  it('lands both a blur commit and a click on the same coffee row', async () => {
    const page = await open('/library')
    await page.type('ny')
    const row = page.row('Nyeri')
    await page.leaveSearch()
    expect(page.url()).toBe('?q=ny')
    expect(row.isConnected).toBe(true)
    await page.open(row)
    expect(page.path()).toBe('/coffees/1')
    await page.back()
    expect(page.url()).toBe('?q=ny')
  })

  it('leaves a click for a new tab to the browser', async () => {
    const page = await open('/library')
    await page.type('zz')
    await page.open(page.row('Nyeri'), { metaKey: true })
    expect(page.path()).toBe('/library')
    expect(page.url()).toBe('')
  })

  it('keeps the chips, and so their focus, when a chip leaves nothing', async () => {
    const page = await open('/library?flavour=floral')
    const chip = page.button('Natural 1')
    await page.clickElement(chip)
    expect(page.listed()).toEqual([])
    expect(chip.isConnected).toBe(true)
  })

  it('offers both removals for an archived address with a flavour', async () => {
    const filters = readFilters(new URLSearchParams('status=archived'))
    const page = await open('/library?status=archived&flavour=berry', [], [[libraryQuery(serverQuery(filters)).queryKey, []]])
    expect(page.text()).toContain('Berry and Archived.')
    await page.click('Remove the archive filter')
    expect(page.url()).toBe('?flavour=berry')
    expect(page.listed()).toEqual(['Nyeri', 'Kayanza'])
    await page.back()
    await page.click('Remove Berry')
    expect(page.url()).toBe('?status=archived')
  })

  it('shows no coffees or counts of the previous search while the next one loads', async () => {
    const page = await open('/library')
    await page.type('pending')
    await page.enter()
    expect(page.url()).toBe('?q=pending')
    expect(page.listed()).toEqual([])
    expect(page.text()).toContain('Loading coffees')
    expect(page.button('Berry 2')).toBeUndefined()
    expect(page.button('Berry ')).toBeDefined()
  })

  it('shows nothing of the previous roaster while the next one loads', async () => {
    const page = await open('/library')
    const select = () => page.roaster()
    await page.choose(select(), '7')
    expect(page.url()).toBe('?roaster=7')
    expect(page.listed()).toEqual([])
    expect(page.text()).toContain('Loading coffees')
    expect(page.button('Berry 2')).toBeUndefined()
  })

  it('draws nothing from the previous results while the next search loads', async () => {
    const page = await open('/library')
    expect(page.button('Washed 2')).toBeDefined()
    await page.type('pending')
    await page.enter()
    expect(page.button('Washed ')).toBeUndefined()
    expect(props(page.button('Berry '))['style'] as unknown).toMatchObject({ flexGrow: 1 })
  })

  it('asks for the process as saved, whatever its chip is labelled', async () => {
    const saved = [coffee(1, 'Literal', 'jasmine', 'Honey (as written)'), coffee(2, 'Plain', 'jasmine', 'Honey')]
    const page = await open('/library?sort=-created_at', [], [[libraryQuery(serverQuery(readFilters(new URLSearchParams('sort=-created_at')))).queryKey, saved]])
    await page.click('Honey (as written) 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('Honey (as written)')
    expect(page.listed()).toEqual(['Literal'])
  })

  it('keeps the first-coffee action when refreshing the archived count fails', async () => {
    const none = libraryQuery(serverQuery(readFilters(new URLSearchParams()))).queryKey
    const page = await open('/library', [], [[none, []], [['coffees', { archivedCount: true }], { items: [], total: 0 }]])
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    await page.refetch(['coffees', { archivedCount: true }])
    expect(page.text()).toContain('Add your first coffee')
    expect(page.text()).not.toContain('Try again')
  })

  it('gives a typed search its own history entry when a chip is pressed, so Back undoes them in turn', async () => {
    const page = await open('/library')
    await page.type('ny')
    expect(await page.press('Berry 2')).toBe(true)
    await page.click('Berry 2')
    expect(page.url()).toBe('?q=ny&flavour=berry')
    await page.back()
    expect(page.url()).toBe('?q=ny')
    await page.back()
    expect(page.url()).toBe('')
  })

  it('keeps the archived action under a press while a search is typed', async () => {
    const none = libraryQuery(serverQuery(readFilters(new URLSearchParams()))).queryKey
    const page = await open('/library', [], [[none, []], [['coffees', { archivedCount: true }], { items: [], total: 2 }]])
    await page.type('zz')
    expect(await page.press('Show archived coffees')).toBe(true)
  })

  it('selects the accented process asked for, not its other case', async () => {
    const saved = [coffee(1, 'Upper', 'jasmine', 'Élevé'), coffee(2, 'Lower', 'jasmine', 'élevé')]
    const key = libraryQuery(serverQuery(readFilters(new URLSearchParams('sort=name')))).queryKey
    const page = await open('/library', [], [[key, saved]])
    await page.click('Élevé 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('Élevé')
    expect(page.listed()).toEqual(['Upper'])
    expect(props(page.button('Élevé 1'))['aria-pressed'] as unknown).toBe(true)
    expect(props(page.button('élevé 1'))['aria-pressed'] as unknown).toBe(false)

    await page.back()
    await page.click('élevé 1')
    expect(new URLSearchParams(page.url()).get('process')).toBe('élevé')
    expect(page.listed()).toEqual(['Lower'])
    expect(props(page.button('élevé 1'))['aria-pressed'] as unknown).toBe(true)
    expect(props(page.button('Élevé 1'))['aria-pressed'] as unknown).toBe(false)
  })

  it('keeps the named search when an edit is still unapplied', async () => {
    const page = await open('/library?q=ny&flavour=floral')
    await page.type('new')
    await page.click('Keep Search “ny” only')
    expect(page.url()).toBe('?q=ny')
    expect(value(page.search())).toBe('ny')
    expect(page.listed()).toEqual(['Nyeri'])
  })

  it('lets a keyboard tab from an edited search to Keep Search, which still names the applied one', async () => {
    const page = await open('/library?q=ny&flavour=floral')
    await page.type('new')
    await page.leaveSearch({ tabIndex: 0 })
    expect(page.url()).toBe('?q=ny&flavour=floral')
    expect(value(page.search())).toBe('new')
    await page.click('Keep Search “ny” only')
    expect(page.url()).toBe('?q=ny')
  })

  it('applies an edited search on leaving the box for nowhere, even with nothing matching', async () => {
    const page = await open('/library?q=ny&flavour=floral', [['zz', []]])
    await page.type('zz')
    await page.leaveSearch()
    expect(new URLSearchParams(page.url()).get('q')).toBe('zz')
    expect(page.keepsScroll()).toBe(true)
  })

  it('applies an edited search on tabbing out when no button names the applied one', async () => {
    const page = await open('/library?q=ny&process=Natural', [['zz', []]])
    await page.click('Clear both filters')
    await page.type('zz')
    await page.leaveSearch({ tabIndex: 0 })
    expect(page.url()).toBe('?q=zz')

    await page.type('ny')
    await page.leaveSearch({ tabIndex: 0 })
    expect(page.url()).toBe('?q=ny')
  })

  it('applies an edited search on a click on the page itself, which focuses main', async () => {
    const page = await open('/library?q=ny&flavour=floral', [['zz', []]])
    await page.type('zz')
    await page.leaveSearch({ tabIndex: -1 })
    expect(new URLSearchParams(page.url()).get('q')).toBe('zz')
  })

  it('keeps the box focused under a press on the summary and the checkboxes while a search is typed', async () => {
    const page = await open('/library')
    await page.type('zz')
    const targets = [
      ...page.all('summary'),
      ...page.all('label').filter((l) => ['Favorites only', 'Include archived'].includes(l.textContent.trim())),
    ]
    expect(targets).toHaveLength(3)
    for (const target of targets) {
      const preventDefault = vi.fn()
      props(target).onMouseDown({ preventDefault })
      expect(preventDefault).toHaveBeenCalled()
    }
  })

  /** The test DOM's `focus()` does nothing; in a browser, focusing the headline blurs the search box. */
  function blurOnHeadlineFocus(page: Awaited<ReturnType<typeof open>>) {
    return vi.spyOn(page.heading(), 'focus').mockImplementation(() => {
      void props(page.search()).onBlur({ relatedTarget: { tabIndex: -1 } })
    })
  }

  it('clears every filter for good when focusing the headline blurs an edited search', async () => {
    const page = await open('/library?q=ny&flavour=floral')
    const focus = blurOnHeadlineFocus(page)
    await page.type('new')
    await page.click('Clear both filters')
    expect(focus).toHaveBeenCalled()
    expect(page.url()).toBe('')
    expect(value(page.search())).toBe('')
    await page.back()
    expect(page.url()).toBe('?q=ny&flavour=floral')
  })

  it('adds one history entry for Keep, with the same blur', async () => {
    const page = await open('/library?q=ny&flavour=floral')
    blurOnHeadlineFocus(page)
    await page.type('new')
    await page.click('Keep Floral only')
    expect(page.url()).toBe('?flavour=floral')
    await page.back()
    expect(page.url()).toBe('?q=ny&flavour=floral')
  })

  it('still applies an edited search when a person clicks the headline', async () => {
    const page = await open('/library', [['zz', []]])
    await page.type('zz')
    await page.leaveSearch({ tabIndex: -1 })
    expect(page.url()).toBe('?q=zz')
  })

  it('keeps the first-coffee action under a press while a search is typed', async () => {
    const none = libraryQuery(serverQuery(readFilters(new URLSearchParams()))).queryKey
    const page = await open('/library', [], [[none, []], [['coffees', { archivedCount: true }], { items: [], total: 0 }]])
    await page.type('zz')
    let node = page.row('Add your first coffee') as FakeElement
    while (!props(node).onMouseDown) node = node.parentNode as FakeElement
    const preventDefault = vi.fn()
    props(node).onMouseDown({ preventDefault })
    expect(preventDefault).toHaveBeenCalled()
  })

  it('moves focus to the headline when the last chip leaves an empty collection', async () => {
    const none = libraryQuery(serverQuery(readFilters(new URLSearchParams()))).queryKey
    const page = await open('/library?flavour=berry', [], [[none, []], [['coffees', { archivedCount: true }], { items: [], total: 0 }]])
    const focus = vi.spyOn(page.heading(), 'focus')
    await page.click('Berry 0')
    expect(page.url()).toBe('')
    expect(page.text()).toContain('Add your first coffee')
    expect(focus).toHaveBeenCalled()
  })

  it('moves focus to the headline when a chip only the address put there is turned off', async () => {
    const page = await open('/library?process=Anaerobic')
    const focus = vi.spyOn(page.heading(), 'focus')
    await page.click('Anaerobic 0')
    expect(page.url()).toBe('')
    expect(page.button('Anaerobic 0')).toBeUndefined()
    expect(focus).toHaveBeenCalled()
  })

  it('adds no history entry for Enter on an unchanged search', async () => {
    const page = await open('/library')
    await page.click('Berry 2')
    await page.enter()
    await page.back()
    expect(page.url()).toBe('')
  })
})
