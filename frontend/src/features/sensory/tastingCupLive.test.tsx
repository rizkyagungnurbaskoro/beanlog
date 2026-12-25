// Mounted pages against a stand-in server: what happens between requests, timers and focus.
import { focusManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../components/Toast'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { props, type FakeElement, type FakeNode } from '../inventory/fakeDom.testutil'
import { CuppingPage } from './Cupping'
import { lettered, sampleCup } from './cups'
import { VisitPage, VisitsPage } from './Explore'
import { JournalPage } from './Journal'
import { CuppingResult } from './LastCupping'
import { sessionSaved } from './sensoryFormat'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
afterAll(() => vi.unstubAllGlobals())

const SECRET = 'Sekret Geisha'
const EMPTY = {
  aroma: null, sweetness: null, acidity: null, body: null, clarity: null, bitterness: null, astringency: null,
  aftertaste: null, balance: null, enjoyment: null, observed_notes: [] as string[], notes: null, stages: [] as object[],
}
const stage = (note: string) => [{ label: 'warm', temperature_c: 60, observed_notes: [note], notes: null }]

/** The server's side: one draft cupping at a visit, which can be turned blind. */
let server = { blind: false, stages: [] as object[], failLookups: false, hold: false, holdPath: '', held: [] as (() => void)[], label: 'A', status: 'draft', visit: true }

const identity = () => (server.blind ? { coffee: null, coffee_label: null } : { coffee: { id: 7, name: SECRET }, coffee_label: SECRET })
const row = () => ({
  ...EMPTY, ...identity(), source: 'tasting', id: 1, origin: 'cupping', context: 'cupping', tasted_at: '2026-11-25T05:00:00Z',
  time_known: true, roaster: null, roaster_label: null, identity_hidden: server.blind, detail: `Sample ${server.label} · Naturals`,
  visit: null, cupping: { id: 3, name: 'Naturals' }, is_archived: false,
})
const sample = () => ({
  ...EMPTY, ...identity(), id: 1, sample_label: server.label, identity_hidden: server.blind, is_preferred: false, is_archived: false,
  roaster: null, roaster_label: null, roaster_notes: [], tasted_at: '2026-11-25T05:00:00Z', stages: server.stages,
  cupping: { id: 3, title: 'Naturals', blind: server.blind, revealed: false, status: server.status },
})
const session = () => ({
  id: 3, sample_count: 1, assessed_count: 0, status: server.status, visit: server.visit ? { id: 1, name: 'Bar' } : null, title: 'Naturals', purpose: null, conclusion: null, identity_hidden: server.blind,
  held_at: '2026-11-25T05:00:00Z', dose_mg: null, water_mg: null, water_temp_c: null, samples: [sample()],
})
const summary = () => ({
  entries: 1, brew_reviews: 0, tastings: 1, rated: 0, coffees_tasted: 1, unidentified: 0, cupping_sessions: 1,
  descriptors_basis: 1, top_descriptors: [{ label: 'jasmine', count: 1 }], countries: [], processes: [],
  highest_rated: [{ source: 'tasting', id: 1, origin: 'cupping', name: server.blind ? 'Hidden sample' : SECRET, enjoyment: 7 }],
  favorite_coffees: server.blind ? [] : [{ id: 7, name: SECRET }],
})
const page = (items: object[]) => ({ items, total: items.length, limit: 25, offset: 0 })

function answer(url: URL): [number, unknown] {
  const path = url.pathname.replace('/api/v1', '')
  if (path.startsWith('/intelligence')) return [200, { sample: { assessments: 0 } }]
  if (path === '/journal') return [200, page(url.searchParams.get('origin') === 'visit' ? [] : [row()])]
  if (path === '/journal/summary') return [200, summary()]
  if (path === '/cupping') return [200, page([{ id: 3, sample_count: 1, status: url.searchParams.get('status') ?? 'draft', visit: { id: 1, name: 'Bar' } }])]
  if (path === '/cupping/3') return server.failLookups ? [500, { error: { code: 'x', message: 'Broken.' } }] : [200, session()]
  return [200, page([])]
}

beforeEach(() => {
  server = { blind: false, stages: [], failLookups: false, hold: false, holdPath: '', held: [], label: 'A', status: 'draft', visit: true }
  vi.stubGlobal('fetch', (input: string) => {
    // The answer is fixed when the request arrives, as on a real server.
    const [status, body] = answer(new URL(input, 'http://localhost'))
    const response = () => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
    return server.hold || (server.holdPath && input.includes(server.holdPath)) ? new Promise<Response>((resolve) => server.held.push(() => resolve(response()))) : Promise.resolve(response())
  })
  phone(false)
})

const phone = (matches: boolean) => Object.assign(window, { matchMedia: () => ({ matches, addEventListener() {}, removeEventListener() {} }) })

let root: Root | null = null
afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  focusManager.setFocused(undefined)
  vi.useRealTimers()
})

const tick = (ms = 0) => act(async () => { await (vi.isFakeTimers() ? vi.advanceTimersByTimeAsync(ms) : new Promise((r) => setTimeout(r, ms || 20))) })

async function mount(at = '/journal', client = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: false } } })) {
  const router = createMemoryRouter(
    [{ path: '/journal', element: <JournalPage /> }, { path: '/journal/cupping/:sessionId', element: <CuppingPage /> }, { path: '/explore', element: <VisitsPage /> }, { path: '/away', element: <p>Away</p> }],
    { initialEntries: [at] },
  )
  const container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container as unknown as Element)
  await act(async () => root!.render(
    <QueryClientProvider client={client}><ToastProvider><RouterProvider router={router} /></ToastProvider></QueryClientProvider>,
  ))
  await tick()
  return { container, router, client }
}

const elements = (node: FakeNode): FakeElement[] => node.childNodes.flatMap((c) => (c.nodeType === 1 ? [c as FakeElement, ...elements(c)] : []))
/** Everything a person or a screen reader could get at: text, link targets and labels. */
const exposed = (node: FakeNode) => node.textContent + elements(node).map((e) => [...e.attributes.values()].join(' ')).join(' ')
const byClass = (node: FakeNode, name: string) => elements(node).filter((e) => (e.getAttribute('class') ?? '').split(' ').includes(name))
/** Cup colours as React was told to set them; the stand-in DOM drops custom properties. */
const colours = (node: FakeNode) => byClass(node, 'cup').map((c) => (props(c).style as unknown as Record<string, string> | undefined)?.['--cup'])
function expectNoName(node: FakeNode) {
  expect(exposed(node)).not.toContain(SECRET)
  expect(exposed(node)).not.toContain('/coffees/7')
}

describe('a draft turned blind', () => {
  it('never takes a name from a request that started before the switch', async () => {
    server.hold = true
    const { container, router, client } = await mount()
    const old = server.held.splice(0)
    expect(old.length).toBeGreaterThan(0)
    await act(async () => router.navigate('/away'))
    server.blind = true
    server.hold = false
    await act(async () => { await sessionSaved(client, session()) })
    await act(async () => router.navigate('/journal'))
    await act(async () => old.forEach((release) => release()))
    await tick()
    expect(container.textContent).toContain('Blind sample A')
    expectNoName(container)
  })

  it('does the same when the page is open while the save lands', async () => {
    server.hold = true
    const { container, client } = await mount()
    const old = server.held.splice(0)
    server.blind = true
    server.hold = false
    await act(async () => { await sessionSaved(client, session()) })
    await act(async () => old.forEach((release) => release()))
    await tick()
    expect(container.textContent).toContain('Blind sample A')
    expectNoName(container)
  })

  it.each(['/journal', '/explore'])('on another device stops being named on an open %s within 15 seconds', async (at) => {
    vi.useFakeTimers()
    const { container } = await mount(at)
    await tick(100)
    expect(container.textContent).toContain(SECRET)
    server.blind = true
    await tick(15_000)
    expect(container.textContent).toContain('Blind sample A')
    expectNoName(container)
  })

  it.each(['/journal', '/explore'])('on another device stops being named on %s when the window is focused', async (at) => {
    vi.useFakeTimers()
    const { container } = await mount(at)
    await tick(100)
    server.blind = true
    await act(async () => { focusManager.setFocused(false); focusManager.setFocused(true) })
    await tick(100)
    expectNoName(container)
  })
})

describe('a note kept only in a stage', () => {
  /** A session cached before its stage note was written. */
  function cached() {
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: false } } })
    client.setQueryData(['cupping', 3], session())
    return client
  }

  it('shows loading, not the cached untasted sample, while it is read again', async () => {
    server.holdPath = '/cupping/3'
    const { container } = await mount('/journal', cached())
    expect(server.held.length).toBeGreaterThan(0)
    expect(container.textContent).toContain('Loading note')
    expect(byClass(container, 'cup--empty')).toHaveLength(0)
    expect(container.textContent).not.toContain('Not tasted')
    expect(container.textContent).not.toContain('Taste sample')
  })

  it('offers Try again when the lookup fails, even with a cache', async () => {
    server.failLookups = true
    const { container } = await mount('/journal', cached())
    expect(container.textContent).toContain('Could not load your notes')
    expect(container.all('button').some((b) => b.textContent === 'Try again')).toBe(true)
    expect(byClass(container, 'cup--empty')).toHaveLength(0)
    expect(container.textContent).not.toContain('Taste sample')
  })

  it.each(['/journal', '/explore'])('is written and coloured on %s, and not asked for again', async (at) => {
    server.stages = stage('jasmine')
    const { container } = await mount(at, cached())
    expect(container.textContent).toContain('jasmine')
    expect(container.textContent).not.toContain('Taste sample')
    expect(colours(container)).toContain('var(--flavour-floral)')
    expect(byClass(container, 'cup--empty')).toHaveLength(0)
  })

  it.each([['/journal', 'tasting'], ['/explore', 'visit']] as const)('shows on %s for a %s on its own', async (at, origin) => {
    const own = { ...row(), id: 5, origin, context: 'cafe', cupping: null, identity_hidden: false, detail: null }
    vi.stubGlobal('fetch', (input: string) => {
      const url = new URL(input, 'http://localhost')
      const body = url.pathname.endsWith('/journal') ? page([own])
        : url.pathname.endsWith('/tastings/5') ? { ...sample(), id: 5, cupping: null, sample_label: null, stages: stage('jasmine') }
          : url.pathname.endsWith('/journal/summary') ? { ...summary(), highest_rated: [], favorite_coffees: [] }
            : url.pathname.includes('/intelligence') ? { sample: { assessments: 0 } } : page([])
      return Promise.resolve(new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } }))
    })
    const { container } = await mount(at)
    expect(container.textContent).toContain('jasmine')
    expect(container.textContent).not.toContain('No notes')
    expect(colours(container)).toContain('var(--flavour-floral)')
  })
})

describe('what an open page may still claim', () => {
  async function opened(at: string) {
    vi.useFakeTimers()
    const mounted = await mount(at)
    await tick(100)
    return mounted.container
  }

  it.each(['/journal', '/explore'])('stops naming on %s when the re-read after a switch stalls', async (at) => {
    const container = await opened(at)
    expect(container.textContent).toContain(SECRET)
    server.blind = true
    server.hold = true
    await tick(15_000)
    expect(server.held.length).toBeGreaterThan(0)
    expectNoName(container)
  })

  it.each(['/journal', '/explore'])('never prints a sample label that is the coffee name on %s', async (at) => {
    server.label = SECRET
    server.blind = true
    const container = await opened(at)
    expect(container.textContent).toContain('Blind sample A')
    if (at === '/journal') expect(container.textContent).toContain('Taste sample A')
    expectNoName(container)
    server.hold = true
    await tick(15_000)
    expectNoName(container)
  })

  it('shows loading, not a cached untasted cup, on each later re-read', async () => {
    const container = await opened('/journal')
    expect(container.textContent).toContain('Taste sample A')
    server.holdPath = '/cupping/3'
    await tick(10_100)
    expect(server.held.length).toBeGreaterThan(0)
    expect(container.textContent).toContain('Loading note')
    expect(byClass(container, 'cup--empty')).toHaveLength(0)
    expect(container.textContent).not.toContain('Taste sample')
  })

  it('takes cups off Explore once their session is unlinked from the visit', async () => {
    const container = await opened('/explore')
    expect(byClass(container, 'cup').length).toBeGreaterThan(0)
    server.visit = false
    await tick(10_100)
    expect(byClass(container, 'cup')).toHaveLength(0)
    expect(container.textContent).toContain('No cups from a visit yet')
  })
})

describe('sweep: a sample labelled with its coffee name, turned blind', () => {
  /** Text and every attribute, so aria-label, title, alt and href are all covered. */
  const clean = (node: FakeNode) => {
    expectNoName(node)
    expect(exposed(node)).not.toContain(SECRET.toLowerCase())
  }

  // 'note' draws the cup from the journal row alone, 'none' from the session lookup.
  describe.each(['none', 'note'])('row with %s', (noted) => {
    const rows = () => {
      const answering = globalThis.fetch
      if (noted === 'note') {
        vi.stubGlobal('fetch', (input: string) => {
          const url = new URL(input, 'http://localhost')
          return url.pathname.endsWith('/journal') && url.searchParams.get('origin') !== 'visit'
            ? Promise.resolve(new Response(JSON.stringify(page([{ ...row(), observed_notes: ['plum'] }])), { headers: { 'content-type': 'application/json' } }))
            : answering(input)
        })
      }
    }

    it.each(['/journal', '/explore'])('switched in this tab, then back to %s', async (at) => {
      server.label = SECRET
      rows()
      const { container, router, client } = await mount(at)
      await act(async () => router.navigate('/away'))
      server.blind = true
      await act(async () => { await sessionSaved(client, session()) })
      await act(async () => router.navigate(at))
      clean(container)
      await tick()
      expect(container.textContent).toContain('Blind sample A')
      clean(container)
    })

    it.each(['/journal', '/explore'])('switched elsewhere, during and after the re-read of %s', async (at) => {
      server.label = SECRET
      rows()
      const { container, router } = await mount(at)
      await act(async () => router.navigate('/away'))
      server.blind = true
      server.hold = true
      await act(async () => router.navigate(at))
      await tick()
      expect(server.held.length).toBeGreaterThan(0)
      clean(container)
      server.hold = false
      await act(async () => server.held.splice(0).forEach((release) => release()))
      await tick()
      expect(container.textContent).toContain('Blind sample A')
      clean(container)
    })
  })
})

it('gives an unprintable label a letter no other sample uses', () => {
  const two = lettered([{ ...sample(), id: 1, sample_label: SECRET }, { ...sample(), id: 2, sample_label: 'A' }] as never)
  expect(two.map((t) => sampleCup({ ...t, identity_hidden: true }).name)).toEqual(['Blind sample B', 'Blind sample A'])
})

it.each([['draft', 'Unfinished: Naturals'], ['completed', 'Open Naturals']])(
  'finds the %s session behind a full page of sessions with no samples', async (status, shown) => {
    server.status = status
    const empty = Array.from({ length: 100 }, (_, i) => ({ id: 100 + i, sample_count: 0, status }))
    const answering = globalThis.fetch
    vi.stubGlobal('fetch', (input: string) => {
      const url = new URL(input, 'http://localhost')
      if (!url.pathname.endsWith('/cupping') || url.searchParams.get('status') !== status) return answering(input)
      const items = url.searchParams.get('offset') === '100' ? [{ id: 3, sample_count: 1, status }] : empty
      return Promise.resolve(new Response(JSON.stringify({ items, total: 101, limit: 100, offset: 0 }), { headers: { 'content-type': 'application/json' } }))
    })
    const { container } = await mount()
    await tick()
    expect(container.textContent).toContain(shown)
  })

it('does not show a cached draft as unfinished before its status is read', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: false } } })
  client.setQueryData(['cupping', 3], { ...session(), samples: [{ ...sample(), stages: stage('jasmine') }] })
  server.holdPath = '/cupping/3'
  const { container } = await mount('/journal', client)
  expect(exposed(container)).toContain('Loading the unfinished cupping')
  expect(container.textContent).not.toContain('Unfinished:')
  expect(container.textContent).not.toContain('Finish the session')
})

it('counts a stage note as an assessment when completing a session', async () => {
  const dialog = Object.getPrototypeOf(document.createElement('dialog')) as Record<string, unknown>
  Object.assign(dialog, { showModal() {}, close() {} })
  server.stages = stage('jasmine')
  const { container } = await mount('/journal/cupping/3')
  const open = container.all('button').find((b) => b.textContent === 'Complete session')!
  await act(async () => (props(open).onClick as () => void)())
  expect(container.textContent).toContain('Preferred sample')
  expect(container.textContent).not.toContain('no assessment yet')
})

it('shows what was written in Notes rather than "No notes"', () => {
  expect(sampleCup({ ...sample(), notes: 'like black tea' } as never).notes).toEqual(['like black tea'])
})

describe('the journal page', () => {
  it('opens the filters when a note link sets one, and counts the results', async () => {
    const { container, router } = await mount()
    const details = () => container.all('details')[0]
    const hasClear = () => container.all('button').some((b) => b.textContent === 'Clear filters')
    expect(props(details()).open as unknown).toBe(false)
    expect(hasClear()).toBe(false)
    const link = container.all('a').find((a) => a.textContent === 'jasmine')!
    expect(link.getAttribute('href')).toBe('/journal?note=jasmine')
    await act(async () => router.navigate(link.getAttribute('href')!))
    await tick()
    expect(props(details()).open as unknown).toBe(true)
    expect(hasClear()).toBe(true)
    expect(container.all('input').map((i) => props(i).value as unknown)).toContain('jasmine')
    // What docs/qa/sensory-acceptance.mjs waits for.
    expect(container.all('p').some((p) => /^1 entry$/.test(p.textContent))).toBe(true)
  })

  it.each([[true, ['Unfinished: Naturals', 'Naturals']], [false, ['Naturals', 'Unfinished: Naturals']]])(
    'puts the panels in reading order (phone: %s)', async (narrow, expected) => {
      phone(narrow)
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      vi.stubGlobal('fetch', (input: string) => {
        const url = new URL(input, 'http://localhost')
        const done = url.pathname.endsWith('/cupping/4')
        const [, body] = url.pathname.endsWith('/cupping') && url.searchParams.get('status') === 'completed'
          ? [200, page([{ id: 4, sample_count: 1 }])] : done ? [200, { ...session(), id: 4, status: 'completed' }] : answer(url)
        return Promise.resolve(new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } }))
      })
      const { container } = await mount('/journal', client)
      const headings = container.all('h2').map((h) => h.textContent).filter((t) => t.includes('Naturals') || t.includes('scored'))
      expect(headings).toEqual(expected)
    })
})

it('dates a session held at 06:00 in Jakarta on that day', () => {
  vi.stubEnv('TZ', 'UTC')
  const html = renderToStaticMarkup(
    <RouterProvider router={createMemoryRouter([{ path: '/', element: <CuppingResult c={{ ...session(), samples: [], held_at: '2026-11-25T23:00:00Z' } as never} /> }])} />,
  )
  expect(html).toContain('26 Nov 2026')
  vi.unstubAllEnvs()
})

it('gives Cupping here and Open Taste DNA a 44 px target', async () => {
  const client = new QueryClient()
  client.setQueryData(['visit', 1], {
    id: 1, venue_name: 'Bar', kind: 'cafe', visited_on: '2026-11-25', city: null, country: null, roaster: null, website: null,
    enjoyment: null, would_return: null, tastings: [], photos: [], cupping: [{ id: 3, title: 'Naturals', sample_count: 1 }],
  })
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}><ToastProvider>
      <RouterProvider router={createMemoryRouter([{ path: '/explore/:visitId', element: <VisitPage /> }], { initialEntries: ['/explore/1'] })} />
    </ToastProvider></QueryClientProvider>,
  )
  expect(html).toContain('class="taste-link" href="/journal/cupping/3"')
  const rules = await cssRules('../sensory/sensory.css')
  expect(declared(rules, '.taste-link')).toContain('min-height: var(--tap)')
  expect(declared(rules, '.sx-page .page-header a.link, .taste-page .ix-context__more a')).toContain('min-height: var(--tap)')
})
