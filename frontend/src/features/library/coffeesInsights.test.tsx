import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import type { Coffee } from '../../api/types'
import { ToastProvider } from '../../components/Toast'
import { RoastScores } from '../intelligence/RoastChart'
import { roastScores } from '../intelligence/roastScores'
import { props } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { libraryQuery, readFilters, serverQuery } from './coffeeFilters'
import { LibraryPage } from './LibraryPage'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
afterAll(() => vi.unstubAllGlobals())

function coffee(id: number, name: string, note: string | null, extra: Partial<Coffee> = {}): Coffee {
  return {
    id,
    name,
    country: 'Ethiopia',
    process: 'Washed',
    roast_level: null,
    is_blend: false,
    is_archived: false,
    enjoyment_rating: null,
    tasting_notes: note ? [{ id, note, position: 0 }] : [],
    remaining_weight_mg: 250_000,
    purchased_weight_mg: 250_000,
    ...extra,
  } as Coffee
}

const SHELF = [
  coffee(1, 'Nyeri', 'blackcurrant', { country: 'Kenya' }),
  coffee(2, 'Kayanza', 'strawberry', { process: 'Natural' }),
  coffee(3, 'Huila', 'red grape', { country: 'Colombia' }),
  coffee(4, 'Guji', 'jasmine'),
  coffee(5, 'Tarrazu', 'apricot', { country: 'Costa Rica', process: 'Honey' }),
  coffee(6, 'Mystery', null, { country: null, process: null }),
]

function clientAt(url: string, list: Coffee[] = SHELF) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
  const filters = readFilters(new URL(url, 'http://localhost').searchParams)
  client.setQueryData(libraryQuery(serverQuery(filters)).queryKey, list)
  return client
}

function drawLibrary(url: string, list: Coffee[] = SHELF) {
  return renderToStaticMarkup(
    <QueryClientProvider client={clientAt(url, list)}>
      <MemoryRouter initialEntries={[url]}>
        <ToastProvider><LibraryPage /></ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

let unmount: (() => Promise<void>) | undefined
afterEach(async () => {
  await unmount?.()
  unmount = undefined
})

async function openLibrary(url: string) {
  vi.stubGlobal('fetch', () => new Promise(() => {}))
  const router = createMemoryRouter([{ path: '/library', element: <LibraryPage /> }], { initialEntries: [url] })
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container as unknown as Element)
  await act(async () => root.render(
    <QueryClientProvider client={clientAt(url)}>
      <ToastProvider><RouterProvider router={router} /></ToastProvider>
    </QueryClientProvider>,
  ))
  unmount = () => act(async () => root.unmount())
  const button = (name: string) => container.all('button').find((b) => b.textContent === name)!
  return {
    button,
    click: (name: string) => act(async () => { props(button(name)).onClick() }),
    url: () => router.state.location.search,
    listed: () => container.all('a').filter((a) => a.getAttribute('class')?.includes('coffee-line__link')).map((a) => a.textContent),
  }
}

const PICTURE = [
  coffee(11, 'Boquete', 'jasmine', { roast_level: 'light', enjoyment_rating: 10 }),
  coffee(12, 'Guji', 'jasmine', { roast_level: 'light', enjoyment_rating: 9 }),
  coffee(13, 'Nyeri', 'jasmine', { roast_level: 'light', enjoyment_rating: 8 }),
  coffee(17, 'Huila', 'honey', { roast_level: 'medium-light', enjoyment_rating: 9 }),
  coffee(18, 'Huehuetenango', 'peach', { roast_level: 'medium-light', enjoyment_rating: 8 }),
  coffee(19, 'Tarrazu', 'honey', { roast_level: 'medium-light', enjoyment_rating: 7 }),
  coffee(14, 'Aceh', 'cocoa', { roast_level: 'medium', enjoyment_rating: 7 }),
  coffee(15, 'House', 'cocoa', { roast_level: 'medium', enjoyment_rating: 7 }),
  coffee(16, 'Cerrado', 'cocoa', { roast_level: 'medium', enjoyment_rating: 6 }),
  coffee(20, 'Kona', 'cocoa', { roast_level: 'medium-dark', enjoyment_rating: 6 }),
  coffee(21, 'Blend', 'cocoa', { roast_level: 'medium-dark', enjoyment_rating: 5 }),
  coffee(22, 'Espresso', 'cocoa', { roast_level: 'medium-dark', enjoyment_rating: 4 }),
]

function drawInsights() {
  return renderToStaticMarkup(
    <MemoryRouter><RoastScores model={roastScores(PICTURE)} /></MemoryRouter>,
  )
}

describe('coffeesInsights', () => {
  it('uses 19px row names and keeps resulting flavour widths proportional at 390px', async () => {
    const rules = await cssRules('../library/coffees.css')
    expect(declared(rules, '.coffee-line__main h3')).toContain('font-size: 1.1875rem')
    const strip = declared(rules, '.flavour-strip')
    expect(strip).toContain('flex-wrap: nowrap')
    expect(strip).toContain('overflow-x: auto')
    const segment = declared(rules, '.flavour-strip button')
    expect(segment).toContain('flex-shrink: 0')
    expect(segment).toContain('min-width: 44px')
    expect(segment).toContain('overflow-wrap: anywhere')

    const html = drawLibrary('/library')
    const basis = (label: string) => {
      const match = html.match(new RegExp(`<button[^>]*flex-basis:(\\d+)px[^>]*><span>${label}<\\/span>`))
      expect(match, label).not.toBeNull()
      return Number(match![1])
    }
    // The bases overflow 390px, so this no-wrap, no-shrink strip uses them as the resulting widths.
    const bases = [...html.matchAll(/flex-basis:(\d+)px/g)].map((match) => Number(match[1]))
    expect(bases).toHaveLength(9)
    expect(bases.reduce((sum, width) => sum + width, 0)).toBeGreaterThan(390)
    const oneWidth = basis('Floral')
    const threeWidth = basis('Berry')
    expect(oneWidth).toBe(88)
    expect(threeWidth).toBe(3 * oneWidth)
  })

  it('shrinks a dominant flavour proportionally so every filter fits at 1440px', async () => {
    const crowded = [
      ...Array.from({ length: 20 }, (_, i) => coffee(100 + i, `Berry ${i}`, 'blackcurrant')),
      coffee(120, 'Cocoa', 'cocoa'),
    ]
    const html = drawLibrary('/library', crowded)
    expect(html).toMatch(/<button[^>]*flex-grow:20;flex-basis:1760px[^>]*><span>Berry<\/span>/)
    expect(html).toMatch(/<button[^>]*flex-grow:1;flex-basis:88px[^>]*><span>Cocoa and nut<\/span>/)

    // At this viewport the content is 1280px: proportional shrink fits every segment without clipping.
    const bases = [...html.matchAll(/flex-basis:(\d+)px/g)].map((match) => Number(match[1]))
    expect(bases).toHaveLength(9)
    const totalBasis = bases.reduce((sum, width) => sum + width, 0)
    expect(totalBasis).toBe(2464)
    const scale = 1280 / totalBasis
    const widths = bases.map((width) => width * scale)
    expect(widths.reduce((sum, width) => sum + width, 0)).toBeCloseTo(1280)
    expect(Math.min(...widths)).toBeGreaterThanOrEqual(44)
    expect(widths[3]).toBeCloseTo(20 * widths[6])

    const rules = await cssRules('../library/coffees.css')
    expect(declared(rules, '.flavour-strip button')).toContain('flex-shrink: 1')
  })

  it('reads the no-match finding, named filters, recovery and ghosts before the full filter strip', () => {
    const html = drawLibrary('/library?flavour=floral&process=Honey')
    const finding = html.indexOf('No Honey-process coffee starts floral')
    const named = html.indexOf('Two filters are on: Floral and Honey.')
    const recovery = html.indexOf('>Clear both filters<')
    const ghosts = html.indexOf('class="coffees__ghosts"')
    const strip = html.indexOf('class="flavour-strip"')
    expect(finding).toBeGreaterThanOrEqual(0)
    expect(named).toBeGreaterThan(finding)
    expect(recovery).toBeGreaterThan(named)
    expect(ghosts).toBeGreaterThan(recovery)
    expect(strip).toBeGreaterThan(ghosts)
  })

  it('keeps the pressed chip mounted and removes one no-match filter', async () => {
    const page = await openLibrary('/library?flavour=floral')
    const chip = page.button('Honey 1')
    await page.click('Honey 1')
    expect(page.url()).toBe('?flavour=floral&process=Honey')
    expect(page.listed()).toEqual([])
    expect(chip.isConnected).toBe(true)

    await page.click('Keep Honey only')
    expect(page.url()).toBe('?process=Honey')
    expect(page.listed()).toEqual(['Tarrazu'])
  })

  it('keeps each roast name and average together in one compact band', async () => {
    const html = drawInsights()
    expect(html).toMatch(/<span class="rs-roast"[^>]*><strong>Light<\/strong><span class="num">average 9.0<\/span><\/span>/)
    expect(html).toMatch(/<span class="rs-roast"[^>]*><strong>Medium-dark<\/strong><span class="num">average 5.0<\/span><\/span>/)
    expect(html).toContain('min-width:58.5rem')
    expect(html).not.toContain('>3 coffees</span>')
    const rules = await cssRules('../intelligence/roastScores.css')
    expect(declared(rules, '.rs-roast')).toContain('flex-wrap: nowrap')
    expect(declared(rules, '.rs-roast strong')).toContain('white-space: nowrap')
    expect(declared(rules, '.rs-roast strong')).toContain('flex: none')
    expect(declared(rules, '.rs-roast strong')).not.toContain('flex-basis: 100%')
  })

  it('flattens note chips into fields with one shared legend and a title-size finding', async () => {
    const html = drawInsights()
    expect(html.match(/class="rs-legend"/g)).toHaveLength(1)
    expect(html.indexOf('class="rs-legend"')).toBeGreaterThan(html.indexOf('class="ix-cols"'))
    expect(html).toContain('aria-label="jasmine, Floral"')
    expect(html).toContain('>Floral</li>')
    expect(html).toContain('>Cocoa and nut</li>')

    const rules = await cssRules('../intelligence/roastScores.css')
    expect(declared(rules, '.rs-families')).toContain('display: flex')
    expect(declared(rules, '.rs-families > div')).toContain('display: contents')
    expect(declared(rules, '.rs-families > div')).not.toContain('7rem')
    expect(declared(rules, '.rs-notes h2')).toContain('font-size: var(--text-title)')
  })
})
