import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import type { Session } from '../../api/brewing'
import type { JournalEntry } from '../../api/sensory'
import { SignInPage } from '../../auth/SignInPage'
import { ToastProvider } from '../../components/Toast'
import { DraftWorkspace, NotSaved } from '../brewing/BrewSaveForm'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { JournalPage } from './Journal'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
Object.assign(window, {
  location: { hash: '', search: '', pathname: '/' },
  history: { replaceState() {} },
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  setTimeout,
})
afterAll(() => vi.unstubAllGlobals())

const ENTRY = {
  aroma: null, sweetness: null, acidity: null, body: null, clarity: null, bitterness: null,
  astringency: null, aftertaste: null, balance: null, enjoyment: 7, observed_notes: ['peach'], notes: null,
  source: 'tasting', id: 1, origin: 'tasting', tasted_at: '2026-11-25T05:00:00Z', time_known: true,
  context: 'home', coffee: null, roaster: null, coffee_label: 'Guji Hambela', roaster_label: null,
  identity_hidden: false, detail: null, visit: null, cupping: null, is_archived: false,
} as JournalEntry

const EMPTY_SUMMARY = {
  entries: 0, brew_reviews: 0, tastings: 0, rated: 0, coffees_tasted: 0, unidentified: 0, cupping_sessions: 0,
  descriptors_basis: 0, top_descriptors: [], countries: [], processes: [], highest_rated: [], favorite_coffees: [],
}

const DRAFT = {
  id: 1, status: 'draft', coffee_id: 1, coffee_name: 'Guji Hambela', recipe_name: null, method: 'pour_over', steps: [],
  updated_at: '2026-12-25T01:00:00Z', brewed_at: '2026-12-25T01:00:00Z', review: null, objective: null, experiment_id: null,
  planned_dose_mg: 15_000, planned_water_mg: 250_000, planned_temp_c: 94, planned_grind_setting: '21', planned_time_s: 180, planned_ratio: '1:16.7',
  dose_mg: null, water_mg: null, water_temp_c: null, grind_setting: null, brew_time_s: null, ratio: null, roast_age_days: 45,
  brewer_id: null, grinder_id: null, filter_id: null, brewer_name: null, grinder_name: null, filter_name: null, water_note: null, observations: null,
  bag: { id: 3, status: 'active', remaining_weight_mg: 98_800, purchased_weight_mg: 250_000, roast_date: null, freshness: { days_since_roast: 45 } },
} as unknown as Session

const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } })
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })

function render(node: ReactNode, client = new QueryClient()): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ToastProvider><MemoryRouter>{node}</MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  )
}

let root: Root | null = null
let mounted: FakeElement | null = null

async function mount(node: ReactNode, client: QueryClient): Promise<FakeElement> {
  const container = document.createElement('div')
  mounted = container
  document.body.appendChild(container)
  root = createRoot(container as unknown as Element)
  await act(async () => root!.render(
    <QueryClientProvider client={client}>
      <ToastProvider><MemoryRouter>{node}</MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  ))
  await settle()
  return container
}

afterEach(async () => {
  if (root) await act(async () => root!.unmount())
  root = null
  mounted?.parentNode?.removeChild(mounted)
  mounted = null
  vi.unstubAllGlobals()
})

describe('tasteSaveSignin', () => {
  it('keeps Taste search in the header and opens its form without adding a persistent row', async () => {
    const client = new QueryClient()
    client.setQueryData(['journal', { limit: 24, offset: 0 }], { items: [ENTRY], total: 1 })
    const html = render(<JournalPage />, client)
    const header = html.match(/<header class="taste-band__head">[\s\S]*?<\/header>/)?.[0] ?? ''

    expect(header).toContain('class="taste-filter__control"')
    expect(header).toContain('aria-controls="taste-filter-panel"')
    expect(header).toContain('aria-expanded="false"')
    expect(header).toContain('Search and filter')
    expect(html).not.toContain('id="taste-filter-panel"')
    expect(html).toContain('</section><div class="taste-lower">')
    expect(declared(await cssRules('../sensory/sensory.css'), '.taste-result h2')).toContain('font-size: var(--text-title);')

    vi.stubGlobal('fetch', async (input: string) => {
      const path = new URL(input, 'http://localhost').pathname
      if (path.includes('/intelligence')) return json({ sample: { assessments: 0 } })
      if (path.endsWith('/journal/summary')) return json(EMPTY_SUMMARY)
      return json({ items: [], total: 0, limit: 25, offset: 0 })
    })
    const liveClient = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
    liveClient.setQueryData(['journal', { limit: 24, offset: 0 }], { items: [], total: 0 })
    const container = await mount(<JournalPage />, liveClient)
    const disclosure = container.all('details')[0]
    const filterForm = () => container.all('form').find((form) => form.getAttribute('aria-label') === 'Filter the journal')

    expect(props(disclosure).open as unknown).toBe(false)
    expect(filterForm()).toBeUndefined()
    await act(async () => {
      disclosure.open = true // The native summary activation, followed by its toggle event.
      props(disclosure).onToggle({ currentTarget: disclosure })
    })
    expect(props(disclosure).open as unknown).toBe(true)
    expect(filterForm()).toBeDefined()
  })

  it('opens the timer, applies its seconds, and hides it when an expanded save fails', async () => {
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') throw new TypeError('offline')
      return json(url.includes('equipment') ? [] : { tasting_notes: [] })
    })
    const container = await mount(
      <DraftWorkspace
        s={DRAFT}
        below={<p>Timer steps and bag</p>}
        timer={(onUse) => <button type="button" onClick={() => onUse(192)}>Use as brew time</button>}
        onHold={() => undefined}
        onRelease={() => undefined}
        onCompleted={() => undefined}
      />,
      new QueryClient({ defaultOptions: { queries: { retry: false } } }),
    )
    const timer = () => container.all('details').find((item) => item.getAttribute('class') === 'save-brew__timer')!
    const time = () => container.all('input').find((input) => (props(input).className as unknown) === 'input num' && props(input).inputMode === undefined)!

    const form = container.all('form').find((item) => item.getAttribute('aria-labelledby') === 'actual-h')!
    const save = container.all('div').find((item) => item.getAttribute('class') === 'save-brew')!
    expect(timer().open).toBe(false)
    expect(props(save).hidden as unknown).toBe(false)
    expect(timer().contains(form)).toBe(false)
    expect(container.all('summary').some((item) => item.textContent === 'Time the brew')).toBe(true)
    timer().open = true // A native details disclosure needs no React state or remount.
    const useTime = container.all('button').find((button) => button.textContent === 'Use as brew time')!
    expect(timer().contains(useTime)).toBe(true)
    await act(async () => props(useTime).onClick())
    expect(props(time()).value as unknown).toBe('3:12')

    await act(async () => props(form).onSubmit({ preventDefault() {} }))
    await settle()
    expect(container.textContent).toContain('This brew isn’t saved yet')
    expect(timer().open).toBe(true)
    expect(props(timer()).hidden as unknown).toBe(true)
    expect(declared(await cssRules('../brewing/saveBrew.css'), '.save-brew__timer[hidden]')).toContain('display: none;')
  })

  it('makes the not-saved banner square and full width', async () => {
    const html = render(
      <NotSaved error={new Error('offline')} brewSaved={false} summary="Guji Hambela, 15 g" pending={false} onRetry={() => undefined} onBack={() => undefined} />,
    )
    const band = declared(await cssRules('../brewing/saveBrew.css'), '.not-saved__band')

    expect(html).toContain('This brew isn’t saved yet')
    expect(band).toContain('border-radius: 0;')
    expect(band).toContain('box-shadow: 0 0 0 100vmax var(--color-danger);')
    expect(band).toContain('clip-path: inset(0 -100vmax);')
  })

  it('stands a naturally sized sign-in bag on a thin board with compact account links', async () => {
    const client = new QueryClient()
    client.setQueryData(['auth', 'config'], { registration: 'invite', password_min_length: 12 })
    const html = render(<SignInPage onSignedIn={() => undefined} />, client)
    const rules = await cssRules('../../auth/auth.css')
    const bag = declared(rules, '.auth-bag')

    expect(html).toContain('Use a recovery code')
    expect(html).toContain('I have an invite code')
    expect(html).not.toContain('Forgot your password?')
    expect(declared(rules, '.auth-page--split::after')).toContain('height: var(--space-2);')
    expect(bag).toContain('flex: 0 0 auto;')
    expect(bag).toContain('margin-top: auto;')
    expect(declared(rules, '.auth-label__foot')).toContain('font-size: var(--text-sm);')
  })
})
