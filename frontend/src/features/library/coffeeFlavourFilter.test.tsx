import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Coffee } from '../../api/types'
import {
  applyFilters, byRegion, headline, libraryQuery, readFilters, serverQuery, withChanges, without,
} from './coffeeFilters'
import { LibraryPage } from './LibraryPage'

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
  coffee(3, 'Huila', 'red grape', { country: 'Colombia', remaining_weight_mg: 0 }),
  coffee(4, 'Guji', 'jasmine'),
  coffee(5, 'Tarrazu', 'apricot', { country: 'Costa Rica', process: 'Honey', enjoyment_rating: 7 }),
  coffee(6, 'Mystery', null, { country: null, process: null }),
]

/** The page as a fresh load of this address would draw it. */
function load(url: string, list: Coffee[] = SHELF, archived?: number): string {
  const client = new QueryClient()
  if (archived !== undefined) client.setQueryData(['coffees', { archivedCount: true }], { items: [], total: archived })
  const filters = readFilters(new URL(url, 'http://localhost').searchParams)
  client.setQueryData(libraryQuery(serverQuery(filters)).queryKey, list)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <LibraryPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const listed = (html: string) => [...html.matchAll(/coffee-line__link" href="[^"]*"[^>]*>([^<]*)</g)].map((m) => m[1])
const params = (search: string) => new URLSearchParams(search)

describe('coffee flavour filter', () => {
  it('shows only the berry coffees for a berry address and marks Berry as chosen', () => {
    const html = load('/library?flavour=berry')
    expect(listed(html)).toEqual(['Nyeri', 'Kayanza', 'Huila'])
    expect(html).toContain('Three coffees start with berry')
    expect(html).toMatch(/aria-pressed="true"[^>]*--flavour-berry[^>]*><span>Berry<\/span> <strong[^>]*>3</)
  })

  it('counts every family in the strip, whatever is chosen', () => {
    const html = load('/library?flavour=berry')
    expect(html).toMatch(/<span>Floral<\/span> <strong[^>]*>1</)
    expect(html).toMatch(/<span>No recognised first note<\/span> <strong[^>]*>1</)
    expect(html).not.toContain('<span>Citrus</span>')
  })

  it('keeps the filter in the address next to search and sort', () => {
    const next = withChanges(params('q=ken&sort=-created_at&offset=24&view=list'), { flavour: 'berry' })
    expect(next.toString()).toBe('q=ken&sort=-created_at&flavour=berry')
    expect(withChanges(next, { flavour: null }).toString()).toBe('q=ken&sort=-created_at')
    expect(serverQuery(readFilters(next))).toMatchObject({ q: 'ken', sort: '-created_at' })
  })

  it('fills the search box from the address and combines it with the flavour', () => {
    const html = load('/library?q=ke&flavour=berry', SHELF.slice(0, 2))
    expect(html).toMatch(/id="lib-q"[^>]*value="ke"/)
    expect(listed(html)).toEqual(['Nyeri', 'Kayanza'])
    expect(html).toContain('Two coffees match')
  })

  it('names both filters when nothing matches and offers to remove either', () => {
    const html = load('/library?flavour=floral&process=Honey')
    expect(listed(html)).toEqual([])
    expect(html).toContain('No honey-process coffee starts floral')
    expect(html).toContain('Two filters are on: Floral and Honey.')
    expect(html).toContain('>Clear both filters<')
    expect(html).toContain('>Keep Honey only<')
    expect(html).toContain('>Keep Floral only<')
  })

  it('removes one filter or both and leaves the sort', () => {
    const at = params('flavour=floral&process=Honey&sort=-created_at')
    expect(withChanges(at, without('process')).toString()).toBe('process=Honey&sort=-created_at')
    expect(withChanges(at, without('flavour')).toString()).toBe('flavour=floral&sort=-created_at')
    expect(withChanges(at, without()).toString()).toBe('sort=-created_at')
  })

  it('names a search as one of the two filters', () => {
    const html = load('/library?q=nyeri&flavour=floral', SHELF.slice(0, 1))
    expect(html).toContain('No coffee matches both filters')
    expect(html).toContain('Floral and Search “nyeri”')
  })

  it('offers each of three filters for removal', () => {
    const html = load('/library?flavour=floral&process=Honey&stock=out')
    for (const label of ['Floral', 'Honey', 'None left']) expect(html).toContain(`>Remove ${label}<`)
  })

  it('filters by process, unrecorded process and stock', () => {
    const names = (search: string) => applyFilters(SHELF, readFilters(params(search))).map((c) => c.name)
    expect(names('process=natural')).toEqual(['Kayanza'])
    expect(names('process=not-recorded')).toEqual(['Mystery'])
    expect(names('stock=out')).toEqual(['Huila'])
    expect(names('flavour=berry&stock=in')).toEqual(['Nyeri', 'Kayanza'])
    expect(names('flavour=nonsense&stock=maybe')).toHaveLength(SHELF.length)
  })

  it('groups by region in name order and runs one list for another sort', () => {
    expect(byRegion(SHELF).map((g) => [g.region, g.coffees.length])).toEqual([
      ['Africa', 3], ['The Americas', 2], ['Blends and unknown origin', 1],
    ])
    expect(load('/library')).toContain('<h2>Africa</h2>')
    const sorted = load('/library?sort=-enjoyment_rating')
    expect(sorted).not.toContain('<h2>Africa</h2>')
    expect(listed(sorted)).toEqual(SHELF.map((c) => c.name))
  })

  it('never says a coffee with an unrecognised note has no notes', () => {
    const html = load('/library?flavour=none', [coffee(7, 'Gedeb', 'juicy'), coffee(8, 'Mystery', null)])
    expect(listed(html)).toEqual(['Gedeb', 'Mystery'])
    expect(html).toContain('Two coffees have no recognised first note')
    expect(html).toMatch(/<span>No recognised first note<\/span> <strong[^>]*>2</)
    const juicy = load('/library?flavour=none', [coffee(7, 'Gedeb', 'juicy')])
    expect(juicy).toContain('One coffee has no recognised first note')
    expect(juicy).toContain('juicy')
    expect(juicy).not.toContain('no notes')
    expect(juicy).not.toContain('No notes')
  })

  it('keeps a recorded country it does not know apart from unknown origin', () => {
    const list = [
      coffee(1, 'Kona', null, { country: 'United States of America' }),
      coffee(2, 'Elsewhere', null, { country: 'Ruritania' }),
      coffee(3, 'Blend', null, { is_blend: true }),
    ]
    expect(byRegion(list).map((g) => g.region)).toEqual(['The Americas', 'Other origins', 'Blends and unknown origin'])
  })

  it('speaks only of the first note when a later one is recognised', () => {
    const gedeb = coffee(7, 'Gedeb', 'juicy', {
      tasting_notes: [{ id: 1, note: 'juicy', position: 0 }, { id: 2, note: 'jasmine', position: 1 }],
    })
    const html = load('/library?flavour=none', [gedeb])
    expect(html).toContain('One coffee has no recognised first note')
    expect(html).toContain('juicy, jasmine')
    expect(html).not.toContain('no recognised note')
  })

  it('states the number of coffees, and invites the first one when there are none', () => {
    expect(headline(14, readFilters(params('')))).toBe('Fourteen coffees')
    expect(headline(1, readFilters(params('flavour=none')))).toBe('One coffee has no recognised first note')
    const empty = load('/library', [], 0)
    expect(empty).toContain('No coffees yet')
    expect(empty).toContain('Add your first coffee')
  })

  it('does not call a fully archived collection empty', () => {
    const html = load('/library', [], 2)
    expect(html).toContain('Every coffee is archived')
    expect(html).toContain('>Show archived coffees<')
    expect(html).not.toContain('No coffees yet')
  })
})
