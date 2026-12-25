import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Coffee } from '../../api/types'
import {
  activeFilters, applyFilters, byRegion, headline, libraryQuery, processCounts, readFilters, serverQuery, withChanges, without,
} from './coffeeFilters'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { ToastProvider } from '../../components/Toast'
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
function load(url: string, list: Coffee[] = SHELF, archived?: number, roaster?: { id: number; name: string }): string {
  const client = new QueryClient()
  if (roaster) client.setQueryData(['roaster', roaster.id], roaster)
  if (archived !== undefined) client.setQueryData(['coffees', { archivedCount: true }], { items: [], total: archived })
  const filters = readFilters(new URL(url, 'http://localhost').searchParams)
  client.setQueryData(libraryQuery(serverQuery(filters)).queryKey, list)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <ToastProvider>
          <LibraryPage />
        </ToastProvider>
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
    expect(html).toMatch(/<span>Citrus<\/span> <strong[^>]*>0</)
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
    expect(html).toContain('No Honey-process coffee starts floral')
    expect(html).toContain('Two filters are on: Floral and Honey.')
    expect(html).toContain('>Clear both filters<')
    expect(html).toContain('>Keep Honey only<')
    expect(html).toContain('>Keep Floral only<')
  })

  it('removes one filter or both and leaves the sort', () => {
    const at = params('flavour=floral&process=Honey&sort=-created_at')
    expect(withChanges(at, without([{ key: 'flavour' }, { key: 'process' }], 'process')).toString()).toBe('process=Honey&sort=-created_at')
    expect(withChanges(at, without([{ key: 'flavour' }, { key: 'process' }], 'flavour')).toString()).toBe('flavour=floral&sort=-created_at')
    expect(withChanges(at, without([{ key: 'flavour' }, { key: 'process' }])).toString()).toBe('sort=-created_at')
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
    expect(names('process=Natural')).toEqual(['Kayanza'])
    expect(names('process=natural')).toEqual([])
    expect(names('noprocess=1')).toEqual(['Mystery'])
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

  it('reads every process value literally, apart from having none', () => {
    const list = [
      coffee(1, 'Tilde', null, { process: '~none' }),
      coffee(2, 'Old', null, { process: 'not-recorded' }),
      coffee(3, 'Blank', null, { process: null }),
      coffee(4, 'Words', null, { process: 'Not recorded' }),
    ]
    const names = (search: string) => applyFilters(list, readFilters(params(search))).map((c) => c.name)
    expect(names('process=~none')).toEqual(['Tilde'])
    expect(names('process=not-recorded')).toEqual(['Old'])
    expect(names('process=Not+recorded')).toEqual(['Words'])
    expect(names('noprocess=1')).toEqual(['Blank'])
    const chips = processCounts(list)
    expect(chips.map((c) => c.label)).toEqual(['~none', 'Not recorded (as written)', 'not-recorded', 'Not recorded'])
    expect(new Set(chips.map((c) => c.key)).size).toBe(4)
  })

  it('swaps one way of asking for a process for the other', () => {
    expect(withChanges(params('process=Honey'), { noprocess: '1' }).toString()).toBe('noprocess=1')
    expect(withChanges(params('noprocess=1'), { process: 'honey' }).toString()).toBe('process=honey')
    expect(withChanges(params('noprocess=1&flavour=berry'), { process: null }).toString()).toBe('flavour=berry')
  })

  it('shows a linked roaster and a differently cased origin as chosen in their lists', () => {
    const html = load('/library?roaster=207&country=ethiopia')
    expect(html).toMatch(/<option value="207" selected="">Roaster 207</)
    expect(html).toMatch(/<option selected="">ethiopia</)
  })

  it('draws a light-medium roast with the medium-light swatch', () => {
    const html = load('/library', [coffee(1, 'Huila', null, { roast_level: 'Light-medium' })])
    expect(html).toContain('background-color:var(--roast-medium-light)')
    expect(html).not.toContain('coffee-line__swatch--unknown')
  })

  it('keeps the first-coffee action in an empty collection with archived records included', () => {
    const html = load('/library?status=all', [])
    expect(html).toContain('No coffees yet')
    expect(html).toContain('Add your first coffee')
  })

  it('offers to take off the archived restriction as well as the flavour', () => {
    const html = load('/library?status=archived&flavour=berry', [])
    expect(html).toContain('Berry and Archived.')
    expect(html).toContain('>Remove the archive filter<')
    expect(html).toContain('>Remove Berry<')
    expect(headline(2, readFilters(params('status=archived')))).toBe('Two coffees archived')
    expect(headline(0, readFilters(params('status=archived')))).toBe('No archived coffees')
  })

  it('names a linked roaster that is not in the loaded list, or numbers it', () => {
    const at = '/library?roaster=207&flavour=berry'
    expect(load(at, [], undefined, { id: 207, name: 'Kohana' })).toContain('Berry and Kohana.')
    expect(load(at, [])).toContain('Berry and Roaster 207.')
  })

  it('wraps an unbroken search or process name instead of widening the page', async () => {
    const rules = await cssRules('../library/coffees.css')
    for (const selector of ['.coffees__nothing', '.coffees__actions .btn', '.coffees__chips button']) {
      expect(declared(rules, selector), selector).toContain('overflow-wrap: anywhere')
    }
    expect(declared(rules, '.coffees__nothing')).toContain('grid-template-columns: minmax(0, 1fr)')
    expect(declared(rules, '.coffees__actions .btn')).toContain('white-space: normal')
    for (const selector of ['.coffees__chips > div', '.coffees__chips button', '.coffees__head h1']) {
      expect(declared(rules, selector), selector).toContain('min-width: 0')
    }
  })

  it('never gives two filters the same name', () => {
    const html = load('/library?flavour=berry&process=Berry', [])
    expect(html).toContain('Flavour Berry and Process Berry.')
    expect(html).toContain('>Keep Flavour Berry only<')
    expect(html).toContain('>Keep Process Berry only<')
  })

  it('folds process case as the database does, keeping accented capitals apart', () => {
    const list = [coffee(1, 'Upper', null, { process: 'Élevé' }), coffee(2, 'Lower', null, { process: 'élevé' })]
    expect(processCounts(list)).toHaveLength(2)
    expect(applyFilters(list, readFilters(params('process=%C3%A9lev%C3%A9'))).map((c) => c.name)).toEqual(['Lower'])
  })

  it('tells coffees of the same name apart, and only those', () => {
    const at = (id: number, name: string, roaster: string | null) =>
      coffee(id, name, null, { roaster: roaster === null ? null : { id, name: roaster } as Coffee['roaster'] })
    const html = load('/library', [at(1, 'Guji', 'Kohana'), at(2, 'Guji', 'Onyx'), at(3, 'Huila', 'Onyx'), at(4, 'Sidra', null), at(5, 'Sidra', null)])
    expect(html).toContain('aria-label="Guji, Kohana"')
    expect(html).toContain('aria-label="Guji, Onyx"')
    expect(html).toMatch(/aria-label="Sidra, Roaster not recorded, [^"]*4"/)
    expect(html).toMatch(/aria-label="Sidra, Roaster not recorded, [^"]*5"/)
    expect(html).not.toContain('aria-label="Huila')
  })

  it('keeps every sort the API offers from a saved link', () => {
    for (const sort of ['-name', 'created_at', 'updated_at', 'enjoyment_rating', 'harvest_year']) {
      expect(readFilters(params(`sort=${sort}`)).sort).toBe(sort)
    }
    expect(load('/library?sort=-name')).not.toContain('<h2>Africa</h2>')
  })

  it('never repeats a filter name, even when a roaster is called like a disambiguated one', () => {
    const labels = activeFilters(readFilters(params('flavour=berry&process=Berry&roaster=7')), 'Flavour Berry').map((a) => a.label)
    expect(new Set(labels).size).toBe(3)
  })

  it('never gives two process chips one label', () => {
    const list = [null, 'Not recorded', 'Not recorded (as written)'].map((process, i) => coffee(i + 1, `C${i}`, null, { process }))
    expect(new Set(processCounts(list).map((c) => c.label)).size).toBe(3)
  })

  it('keeps spellings that differ only in ASCII case as two processes', () => {
    const list = [coffee(1, 'Upper', null, { process: 'Honey' }), coffee(2, 'Lower', null, { process: 'honey' })]
    const names = (process: string) => applyFilters(list, readFilters(params(`process=${process}`))).map((c) => c.name)
    expect(processCounts(list).map((c) => c.value).sort()).toEqual(['Honey', 'honey'])
    expect(names('Honey')).toEqual(['Upper'])
    expect(names('honey')).toEqual(['Lower'])
  })

  it('never labels two process chips so that they look the same', () => {
    const spellings = ['\uFEFFHoney', 'Honey', 'Hon\u200Bey', 'Caf\u00E9', 'Cafe\u0301']
    const chips = processCounts(spellings.map((process, i) => coffee(i + 1, `C${i}`, null, { process })))
    const seen = chips.map((c) => c.label.normalize('NFC').replace(/\p{Cf}/gu, ''))
    expect(new Set(seen).size).toBe(spellings.length)
    expect(chips.find((c) => c.value === 'Honey')!.label).toBe('Honey')
  })

  it('prints the process in the no-match headline exactly as written', () => {
    const at = (query: string) => headline(0, readFilters(params(query)))
    expect(at('process=%C3%89lev%C3%A9')).toBe('No Élevé coffee')
    expect(at('process=%C3%89lev%C3%A9&flavour=berry')).toBe('No Élevé coffee starts with berry')
    expect(at('process=Honey&flavour=floral')).toBe('No Honey-process coffee starts floral')
    expect(at('process=honey&flavour=floral')).toBe('No honey-process coffee starts floral')
    expect(at('process=SL%20Washed')).toBe('No SL Washed coffee')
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
