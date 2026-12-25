import { QueryClient, QueryClientProvider, QueryObserver } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { cupping, type Cupping, type JournalEntry, type Summary, type Tasting } from '../../api/sensory'
import { CupList } from './Cup'
import { VisitsPage } from './Explore'
import { JournalPage } from './Journal'
import { invalidateSensory, sessionSaved } from './sensoryFormat'
import { cuppingHeadline, journalCup, recordCup, sampleCup, tableOf, tasteHeadline } from './cups'
import { confirmed, REREAD, visitSessions } from './cupSessions'
import { CuppingOnTable, CuppingResult, UnfinishedCupping } from './LastCupping'

const SECRET = 'Sekret Geisha'
const ROASTER = 'Hidden Roastery'

const UNASSESSED = {
  aroma: null, sweetness: null, acidity: null, body: null, clarity: null, bitterness: null,
  astringency: null, aftertaste: null, balance: null, enjoyment: null, observed_notes: [], notes: null,
}

/** A record that wrongly still carries its identity: the screen must not use it. */
const IDENTITY = {
  coffee: { id: 7, name: SECRET }, coffee_label: SECRET,
  roaster: { id: 8, name: ROASTER }, roaster_label: ROASTER,
}

function entry(over: Partial<JournalEntry> = {}): JournalEntry {
  return {
    ...UNASSESSED, source: 'tasting', id: 1, origin: 'tasting', tasted_at: '2026-11-25T05:00:00Z', time_known: true,
    context: 'home', coffee: null, roaster: null, coffee_label: 'Guji Hambela', roaster_label: null,
    identity_hidden: false, detail: null, visit: null, cupping: null, is_archived: false, ...over,
  }
}

function sample(id: number, label: string, over: Partial<Tasting> = {}): Tasting {
  return {
    ...UNASSESSED, ...IDENTITY, id, sample_label: label, tasted_at: '2026-11-25T05:00:00Z', identity_hidden: true, is_preferred: false, is_archived: false,
    cupping: { id: 3, title: 'Blind naturals', blind: true, revealed: false, status: 'draft' },
    ...over,
  } as Tasting
}

function session(samples: Tasting[]): Cupping {
  return {
    id: 3, status: 'draft', title: 'Blind naturals', purpose: null, conclusion: null, identity_hidden: true, held_at: '2026-11-25T05:00:00Z',
    dose_mg: 11_000, water_mg: 200_000, water_temp_c: 93, samples,
  } as Cupping
}

const render = (node: ReactNode) => renderToStaticMarkup(
  <QueryClientProvider client={new QueryClient()}><MemoryRouter>{node}</MemoryRouter></QueryClientProvider>,
)
const renderCups = (...entries: JournalEntry[]) => render(<CupList cups={entries.map((e) => journalCup(e))} label="Cups" />)

/** Text, attributes and URLs alike. */
function expectNoIdentity(html: string) {
  for (const word of [SECRET, ROASTER, 'Sekret', 'Geisha', '/coffees/7', '/roasters/8']) expect(html).not.toContain(word)
}

describe('tasting cup', () => {
  it('keeps a blind sample nameless in text, labels and links', () => {
    const html = renderCups(entry({
      ...IDENTITY, origin: 'cupping', context: 'cupping', identity_hidden: true,
      detail: 'Sample A · Blind naturals', enjoyment: 7, observed_notes: ['strawberry', 'winey'],
    }))
    expectNoIdentity(html)
    expect(html).toContain('Blind sample A')
    expect(html).toContain('Enjoyment 7 of 10')
    expect(html).toContain('strawberry, winey')
    expect(html).toContain('--flavour-berry')
    expect(html).toContain('href="/journal/tastings/1"')
  })

  it('keeps blind samples nameless on the cupping blocks and visit cups', () => {
    const samples = [sample(1, 'A', { enjoyment: 7, sweetness: 3, is_preferred: true }), sample(2, 'B')]
    const html = render(
      <>
        <CuppingOnTable c={session(samples)} />
        <CuppingResult c={session(samples)} />
        <CupList cups={samples.map(sampleCup)} label="Coffees tasted here" />
      </>,
    )
    expectNoIdentity(html)
    expect(html).toContain('You preferred Blind sample A')
    expect(html).toContain('Taste sample B')
    expect(html).toContain('href="/journal/tastings/2/edit"')
    expect(cuppingHeadline('t', [sample(1, 'A', { enjoyment: 9 }), sample(2, 'B', { enjoyment: 5 })])).toBe('Blind sample A scored highest')
  })

  it('lays the whole journal page out as three tables without naming a blind sample', () => {
    const client = new QueryClient()
    const items = [
      entry({ ...IDENTITY, id: 1, origin: 'cupping', context: 'cupping', identity_hidden: true, detail: 'Sample A · Blind naturals', enjoyment: 7 }),
      entry({ id: 2, context: 'cafe', enjoyment: 8 }),
    ]
    client.setQueryData(['journal', { limit: 24, offset: 0 }], { items, total: 2 })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><JournalPage /></MemoryRouter></QueryClientProvider>,
    )
    expectNoIdentity(html)
    for (const text of ['At home', 'At the cupping table', 'Out', 'Blind sample A', 'Guji Hambela', 'No cups here.']) expect(html).toContain(text)
  })

  it('keeps the hidden text of a wide cupping table inside its own scroller', async () => {
    const body = declared(await cssRules('../sensory/sensory.css'), '.taste-result__scroll')
    expect(body).toContain('position: relative')
    expect(body).toContain('overflow-x: auto')
  })

  it('drops cached names no page is showing once a record may have turned blind', () => {
    const client = new QueryClient()
    const keys = [['journal', {}], ['journal-summary'], ['cupping', 3], ['visit', 1], ['tasting', 1]]
    for (const key of keys) client.setQueryData(key, { name: SECRET })
    invalidateSensory(client)
    for (const key of keys) expect(client.getQueryData(key)).toBeUndefined()
  })

  describe('an open draft that turns blind, then back to /journal', () => {
    /** The cache as /journal left it while the session was still open. */
    function openCache(staleTime = 0) {
      const client = new QueryClient({ defaultOptions: { queries: { staleTime } } })
      const open = sample(1, 'A', { identity_hidden: false, enjoyment: 7 })
      client.setQueryData(['journal', { limit: 24, offset: 0 }], { total: 1, items: [entry({
        ...IDENTITY, origin: 'cupping', context: 'cupping', detail: 'Sample A · Blind naturals', cupping: { id: 3, name: 'Blind naturals' }, enjoyment: 7,
      })] })
      client.setQueryData(['journal-summary'], {
        entries: 1, descriptors_basis: 0, top_descriptors: [], countries: [], processes: [], favorite_coffees: [],
        highest_rated: [{ source: 'tasting', id: 1, origin: 'cupping', name: SECRET, enjoyment: 7 }],
      })
      client.setQueryData(['cuppings', { status: 'draft', limit: 10 }], { items: [{ id: 3, sample_count: 1 }] })
      client.setQueryData(['cupping', 3], { ...session([open]), identity_hidden: false })
      return client
    }
    const journalPage = (client: QueryClient) => renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><JournalPage /></MemoryRouter></QueryClientProvider>,
    )

    it('has dropped the names when the switch was made here', () => {
      const client = openCache()
      invalidateSensory(client)
      expect(journalPage(client)).not.toContain(SECRET)
    })

    it('shows only the letter while re-reading, when the switch was made elsewhere', () => {
      const html = journalPage(openCache())
      expect(html).not.toContain(SECRET)
      expect(html).toContain('Sample A')
      // The cached draft may have been completed since, so it waits to be read.
      expect(html).not.toContain('Unfinished:')
      expect(html).toContain('Loading the unfinished cupping')
    })

    it('does not trust a cache still fresh under the app settings', () => {
      // The app keeps answers fresh for 15 s, so nothing would refetch them unasked.
      const html = journalPage(openCache(15_000))
      expect(html).not.toContain(SECRET)
      expect(html).not.toContain('/coffees/7')
      expect(html).toContain('Sample A')
    })

    it('drops favourite coffees until the summary has been read again', () => {
      const client = openCache(15_000)
      client.setQueryData(['journal-summary'], {
        entries: 1, descriptors_basis: 0, top_descriptors: [], countries: [], processes: [], highest_rated: [],
        favorite_coffees: [{ id: 7, name: SECRET }],
      })
      const html = journalPage(client)
      expect(html).not.toContain('>' + SECRET + '</a>')
      expect(html).not.toContain('Favourites you have tasted')
    })

    it('keeps the favourite names and links out after the switch is made here', () => {
      const client = openCache(15_000)
      client.setQueryData(['journal-summary'], {
        entries: 1, descriptors_basis: 0, top_descriptors: [], countries: [], processes: [],
        highest_rated: [{ source: 'tasting', id: 1, origin: 'cupping', name: SECRET, enjoyment: 7 }],
        favorite_coffees: [{ id: 7, name: SECRET }],
      })
      invalidateSensory(client)
      expectNoIdentity(journalPage(client))
    })

    it('trusts a record once this page has read it, and no sooner', async () => {
      const client = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000 } } })
      client.setQueryData(['cupping', 3], session([]))
      const observer = new QueryObserver(client, { queryKey: ['cupping', 3], queryFn: async () => session([]), ...REREAD })
      expect(confirmed(observer.getCurrentResult())).toBe(false)
      const stop = observer.subscribe(() => {})
      await vi.waitFor(() => expect(confirmed(observer.getCurrentResult())).toBe(true))
      stop()
    })
  })

  describe('a sample looked up for its stages', () => {
    const row = entry({ origin: 'cupping', context: 'cupping', coffee_label: null, detail: 'Sample A · Blind naturals', cupping: { id: 3, name: 'Blind naturals' } })
    const page = (client: QueryClient) => renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><JournalPage /></MemoryRouter></QueryClientProvider>,
    )

    it('shows a neutral loading cup, not a dashed one, while the lookup is running', () => {
      const client = new QueryClient()
      client.setQueryData(['journal', { limit: 24, offset: 0 }], { items: [row], total: 1 })
      const html = page(client)
      expect(html).not.toContain('cup--empty')
      expect(html).toContain('cup--waiting')
      expect(html).toContain('Loading note')
      expect(html).not.toContain('Not tasted yet')
    })

    it('offers a retry, not a dashed ring, when the lookup fails', async () => {
      const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
      client.setQueryData(['journal', { limit: 24, offset: 0 }], { items: [row], total: 1 })
      await client.prefetchQuery({ queryKey: ['cupping', 3], queryFn: () => Promise.reject(new Error('offline')), retry: false })
      const html = page(client)
      expect(html).not.toContain('cup--empty')
      expect(html).toContain('Could not load your notes')
      expect(html).toContain('Try again')
      expect(html).toContain('Note not loaded')
    })

    it('does not count a stage that only has its label', () => {
      const stages = [{ label: 'hot', temperature_c: null, observed_notes: [], notes: null }]
      expect(sampleCup(sample(1, 'A', { stages })).tasted).toBe(false)
    })

    it('writes the start of a stage comment when there is no descriptor', () => {
      const stages = [{ label: 'cool', temperature_c: null, observed_notes: [], notes: 'thin and papery, ' + 'x'.repeat(200) }]
      const cup = sampleCup(sample(1, 'A', { stages }))
      expect(cup.tasted).toBe(true)
      expect(cup.family).toBe('none')
      expect(cup.notes[0]).toMatch(/^thin and papery, x+…$/)
      expect(cup.notes[0].length).toBeLessThanOrEqual(61)
    })
  })

  it('reads on past a full page of sessions to find one held at a visit', async () => {
    const page = (items: object[], offset: number) => ({ items, total: 101, limit: 100, offset }) as unknown as Awaited<ReturnType<typeof cupping.list>>
    const list = vi.spyOn(cupping, 'list').mockImplementation(async (q) => q?.offset
      ? page([{ id: 101, sample_count: 2, visit: { id: 1, name: 'Bar' } }], 100)
      : page(Array.from({ length: 100 }, (_, i) => ({ id: i + 1, sample_count: 2, visit: null })), 0))
    expect((await visitSessions(12)).map((s) => s.id)).toEqual([101])
    expect(list).toHaveBeenCalledTimes(2)
    list.mockRestore()
  })

  it('keeps a long note in the unfinished panel on screen, and small buttons at full size', async () => {
    const rules = await cssRules('../sensory/sensory.css')
    expect(declared(rules, '.taste-unfinished__cup')).toContain('overflow-wrap: anywhere')
    expect(declared(rules, '.taste-unfinished__cup')).toContain('minmax(0, 8rem)')
    expect(declared(rules, '.sx-page :is(.btn, .visit-photos button)')).toContain('min-height: var(--tap)')
  })

  it('discards a first request that was already out when the session turned blind', async () => {
    const client = new QueryClient()
    const answers: ((name: string) => void)[] = []
    const queryFn = () => new Promise<string>((resolve) => answers.push(resolve))
    const observer = new QueryObserver(client, { queryKey: ['journal', {}], queryFn, ...REREAD })
    const stop = observer.subscribe(() => {})
    await sessionSaved(client, { id: 3 })
    await vi.waitFor(() => expect(answers.length).toBe(2))
    answers[0](SECRET)
    answers[1]('Sample A')
    await vi.waitFor(() => expect(observer.getCurrentResult().data).toBe('Sample A'))
    stop()
  })

  it('keeps the saved answer for a session that was being read while it was saved', async () => {
    const client = new QueryClient()
    client.setQueryData(['cupping', 3], { name: SECRET })
    const observer = new QueryObserver(client, { queryKey: ['cupping', 3], queryFn: () => new Promise<object>(() => {}), ...REREAD })
    const stop = observer.subscribe(() => {})
    await sessionSaved(client, { id: 3 })
    expect(JSON.stringify(client.getQueryData(['cupping', 3]))).not.toContain(SECRET)
    stop()
  })

  it('reads an open page again inside the freshness window, and doubts an invalidated record', () => {
    expect(REREAD.refetchInterval).toBeLessThan(15_000)
    expect(REREAD.refetchIntervalInBackground).toBe(true)
    const read = { isFetchedAfterMount: true, fetchStatus: 'fetching', isError: false }
    expect(confirmed(read, { isInvalidated: false })).toBe(true)
    expect(confirmed(read, { isInvalidated: true })).toBe(false)
  })

  it('does not offer a session the list still calls a draft but that has been completed', () => {
    const client = new QueryClient()
    client.setQueryData(['cuppings', { status: 'draft', limit: 10 }], { items: [{ id: 3, sample_count: 1 }] })
    client.setQueryData(['cupping', 3], { ...session([sample(1, 'A')]), status: 'completed' })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><UnfinishedCupping /></MemoryRouter></QueryClientProvider>,
    )
    expect(html).not.toContain('Unfinished:')
    expect(html).not.toContain('Taste sample')
  })

  it('asks for no tasting on the strength of a cached untasted sample', () => {
    const html = render(<CuppingOnTable c={session([sample(1, 'A')])} rereading />)
    expect(html).not.toContain('Taste sample')
    expect(html).not.toContain('cup--empty')
    expect(html).toContain('Open the session')
  })

  it('dates a finished session by the day in Jakarta', () => {
    const html = render(<CuppingResult c={{ ...session([]), held_at: '2026-11-25T23:00:00Z' }} />)
    expect(html).toContain('26 Nov 2026')
  })

  it('gives links that stand alone a full target', async () => {
    const rules = await cssRules('../sensory/sensory.css')
    for (const selector of ['.sx-page .page-header a.link, .taste-page .ix-context__more a', '.taste-link']) {
      expect(declared(rules, selector)).toContain('min-height: var(--tap)')
    }
  })

  it('counts a stage as an assessment, so nothing asks for that sample again', () => {
    const stages = [{ label: 'hot', temperature_c: null, observed_notes: ['jasmine'], notes: null }]
    expect(sampleCup(sample(1, 'A', { stages }))).toMatchObject({ tasted: true, notes: ['jasmine'], family: 'floral' })
    const panel = render(<CuppingOnTable c={session([sample(1, 'A', { stages })])} />)
    expect(panel).toContain('1 of 1 cup tasted')
    expect(panel).not.toContain('Taste sample')
    expect(panel).not.toContain('cup--empty')
  })

  it('shows the cups of a cupping held at a visit', () => {
    const client = new QueryClient()
    client.setQueryData(['journal', { origin: 'visit', limit: 12 }], { items: [], total: 0 })
    client.setQueryData(['cuppings', 'at-visits'], [{ id: 3, sample_count: 2, visit: { id: 1, name: 'Bar' } }])
    client.setQueryData(['cupping', 3], { ...session([sample(1, 'A', { enjoyment: 8 }), sample(2, 'B')]), visit: { id: 1, name: 'Bar' } })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><VisitsPage /></MemoryRouter></QueryClientProvider>,
    )
    expectNoIdentity(html)
    expect(html).toContain('Blind sample A')
    // Untasted by the cache alone, so it waits for a fresh read before it is drawn dashed.
    expect(html).toContain('cup--waiting')
    expect(html).not.toContain('No cups from a visit yet.')
    expect(render(<CupList cups={[recordCup(sample(2, 'B'), true)]} label="Cups" />)).toContain('cup--empty')
  })

  it('wraps a long sample label inside its button', async () => {
    const body = declared(await cssRules('../sensory/sensory.css'), '.taste-actions .btn')
    expect(body).toContain('white-space: normal')
    expect(body).toContain('overflow-wrap: anywhere')
  })

  it('says when there is no note, in the colour for none', () => {
    const html = renderCups(entry({ coffee_label: 'Hotel filter', enjoyment: 3 }))
    expect(html).toContain('Hotel filter')
    expect(html).toContain('No notes')
    expect(html).toContain('--flavour-none')
    expect(html).toContain('Enjoyment 3 of 10')
    expect(html).not.toContain('cup--empty')
  })

  it('draws a dashed ring for a sample not tasted yet', () => {
    const html = renderCups(entry({ origin: 'cupping', context: 'cupping', identity_hidden: true, coffee_label: null, detail: 'Sample B · Blind naturals' }))
    expect(html).toContain('cup--empty')
    expect(html).toContain('Blind sample B')
    expect(html).toContain('Not tasted yet')
    expect(html).not.toContain('Enjoyment')
    expect(html).not.toContain('--flavour-')
  })

  it('fills the cup of an unrated tasting and of a sample with only a comment', () => {
    for (const e of [entry(), entry({ origin: 'cupping', notes: 'thin' })]) {
      const html = renderCups(e)
      expect(html).not.toContain('cup--empty')
      expect(html).toContain('Enjoyment not rated')
    }
  })

  it('puts each context on one table', () => {
    expect(['home', 'brew', 'cupping', 'cafe', 'roastery', 'event', 'other'].map((c) => tableOf(c as JournalEntry['context'])))
      .toEqual(['home', 'home', 'cupping', 'out', 'out', 'out', 'out'])
  })

  it('states a finding only when one note leads', () => {
    const summary = (top: [string, number][], basis: number) =>
      ({ descriptors_basis: basis, top_descriptors: top.map(([label, count]) => ({ label, count })) }) as Summary
    expect(tasteHeadline(summary([['Peach', 5], ['jasmine', 3]], 14))).toEqual({
      title: 'You find peach more than any other note', basis: 'In 5 of the 14 tastings where you wrote notes.',
    })
    for (const s of [undefined, summary([], 0), summary([['peach', 2], ['lime', 2]], 6), summary([['peach', 2]], 2)]) {
      expect(tasteHeadline(s).title).toBe('Taste')
    }
  })
})
