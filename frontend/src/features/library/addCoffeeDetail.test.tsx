import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterAll, describe, expect, it, vi } from 'vitest'
import type { Coffee } from '../../api/types'
import { ToastProvider } from '../../components/Toast'
import { props, type FakeElement, type FakeNode } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { CoffeeDetailPage } from './CoffeeDetailPage'
import { RegisterCoffeePage } from './RegisterCoffeePage'

vi.mock('../sensory/CoffeeSensory', () => ({ CoffeeSensorySection: () => null }))

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
vi.stubGlobal('requestAnimationFrame', () => 0)
// The toast uses the window's timers, which the fake window lacks.
Object.assign(window, { setTimeout, clearTimeout })
afterAll(() => vi.unstubAllGlobals())

async function mount(path: string, entry: string, element: ReactNode, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  const router = createMemoryRouter([{ path, element }], { initialEntries: [entry] })
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container as unknown as Element)
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <ToastProvider>
          <RouterProvider router={router} />
        </ToastProvider>
      </QueryClientProvider>,
    )
  })
  return {
    container,
    settle: () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) }),
    unmount: async () => {
      await act(async () => root.unmount())
      document.body.removeChild(container)
    },
  }
}

function stallNetwork() {
  vi.stubGlobal('fetch', () => new Promise<Response>(() => {}))
}

function registerPage() {
  stallNetwork()
  return mount('/library/new', '/library/new', <RegisterCoffeePage />)
}

function coffee(patch: Partial<Coffee> = {}): Coffee {
  return {
    id: 7,
    roaster_id: 4,
    roaster: { id: 4, name: 'Harbor Lane Roasters' } as Coffee['roaster'],
    name: 'Guji Hambela Washed',
    country: 'Ethiopia',
    region: 'Guji',
    farm: 'Hambela washing station',
    producer: null,
    cooperative: null,
    lot: null,
    variety: 'Heirloom',
    process: 'Washed',
    process_detail: null,
    altitude_min_m: 1950,
    altitude_max_m: 2200,
    harvest_year: null,
    harvest_note: null,
    roast_level: 'light',
    is_blend: false,
    blend_description: null,
    roaster_description: null,
    personal_notes: null,
    default_rest_days: null,
    enjoyment_rating: null,
    repurchase: null,
    is_favorite: false,
    wishlisted_at: '2026-12-01T00:00:00Z',
    wishlist_note: null,
    is_wishlisted: false,
    archived_at: null,
    is_archived: false,
    tasting_notes: [
      { id: 1, note: 'jasmine', position: 0 },
      { id: 2, note: 'bergamot', position: 1 },
      { id: 3, note: 'white peach', position: 2 },
      { id: 4, note: 'honey', position: 3 },
    ],
    active_bag_count: 0,
    remaining_weight_mg: 0,
    purchased_weight_mg: 0,
    primary_photo_id: null,
    photo_count: 0,
    created_at: '2026-11-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...patch,
  } as Coffee
}

async function detailPage(patch: Partial<Coffee> = {}) {
  const c = coffee(patch)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['coffee', c.id], c)
  client.setQueryData(['bags', { coffee: c.id }], { items: [], total: 0, limit: 200, offset: 0 })
  client.setQueryData(['brews', { coffee: c.id, compared: true }], { items: [], total: 0, limit: 4, offset: 0 })
  const patches: { path: string; body: Record<string, unknown> }[] = []
  vi.stubGlobal('fetch', (path: string, init?: RequestInit) => {
    if (init?.method !== 'PATCH') return new Promise<Response>(() => {})
    const body = JSON.parse(String(init.body)) as Record<string, unknown>
    patches.push({ path, body })
    return Promise.resolve(new Response(JSON.stringify({ ...c, ...body, warnings: [] }), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    }))
  })
  const page = await mount('/coffees/:coffeeId', `/coffees/${c.id}`, <CoffeeDetailPage />, client)
  return { ...page, c, patches }
}

function elements(node: FakeNode): FakeElement[] {
  return node.childNodes.flatMap((child) => [
    ...(child.nodeType === 1 ? [child as FakeElement] : []),
    ...elements(child),
  ])
}

function hasClass(node: FakeElement, name: string): boolean {
  return (node.getAttribute('class') ?? '').split(/\s+/).includes(name)
}

function byClass(node: FakeNode, name: string): FakeElement | undefined {
  return elements(node).find((element) => hasClass(element, name))
}

function nameOf(control: FakeElement, root: FakeNode): string {
  const aria = control.getAttribute('aria-label')
  if (aria) return aria
  if (control.nodeName === 'BUTTON' || control.nodeName === 'A') return control.textContent
  const id = control.getAttribute('id')
  const label = root.all('label').find((candidate) => candidate.getAttribute('for') === id)
  return label?.all('span')[0]?.textContent ?? label?.textContent ?? ''
}

/** Native tab candidates in document order, without controls a keyboard cannot reach. */
function tabStops(root: FakeNode): FakeElement[] {
  return elements(root).filter((element) => {
    const kind = element.nodeName
    if (!['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'A'].includes(kind)) return false
    if (kind === 'A' && !element.hasAttribute('href')) return false
    if (kind === 'INPUT' && element.getAttribute('type') === 'hidden') return false
    const explicit = element.getAttribute('tabindex')
    if (explicit !== null && Number(explicit) < 0) return false
    for (let current: FakeNode | null = element; current; current = current.parentNode) {
      if (current.nodeType !== 1) continue
      const ancestor = current as FakeElement
      if (ancestor.hasAttribute('disabled') || ancestor.hasAttribute('hidden')) return false
      if (ancestor.nodeName === 'DIALOG' && !ancestor.open) return false
    }
    return true
  })
}

function fieldNames(root: FakeNode): string[] {
  return elements(root).filter((element) => ['LABEL', 'LEGEND'].includes(element.nodeName)).map((element) =>
    element.all('span')[0]?.textContent ?? element.textContent,
  )
}

function expectIncreasing(positions: number[]) {
  for (const position of positions) expect(position).toBeGreaterThanOrEqual(0)
  expect(positions).toEqual([...positions].sort((a, b) => a - b))
  expect(new Set(positions).size).toBe(positions.length)
}

async function addNote(root: FakeElement, note: string) {
  const input = () => root.all('input').find((candidate) => candidate.getAttribute('id') === 'tasting-notes')!
  await act(async () => props(input()).onChange({ target: { value: note } }))
  await act(async () => props(input()).onKeyDown({ key: 'Enter', preventDefault() {} }))
}

describe('addCoffeeDetail', () => {
  it('uses the pictured split and orders roaster, bag facts and roast in DOM and tab order', async () => {
    const page = await registerPage()
    try {
      const fields = fieldNames(page.container)
      expectIncreasing(['Roaster', 'In the bag', 'Roasted on', 'Roast'].map((name) => fields.indexOf(name)))

      const controls = tabStops(page.container)
      const tabs = controls.map((control) => nameOf(control, page.container))
      expectIncreasing(['Roaster', 'In the bag', 'Roasted on', 'Light roast'].map((name) => tabs.indexOf(name)))
      expect(controls.some((control) => Number(control.getAttribute('tabindex')) > 0)).toBe(false)

      const rules = await cssRules('../library/register.css')
      const split = declared(rules, '.register')
      expect(split).toContain('grid-template-columns: minmax(0, 4fr) minmax(0, 8fr);')
      expect(split).toContain('gap: var(--space-9);')
      // The desktop picture keeps roast beside roaster; the phone and focus order stay unchanged.
      const roast = declared(rules, '.register__roast')
      expect(roast).toContain('grid-column: 2;')
      expect(roast).toContain('grid-row: 2;')
    } finally {
      await page.unmount()
    }
  })

  it('turns notes entered on Add coffee into flavour-coloured chips', async () => {
    const page = await registerPage()
    try {
      for (const note of ['jasmine', 'bergamot', 'peach']) await addNote(page.container, note)
      const chips = elements(page.container).filter((element) => hasClass(element, 'note-chip'))
      expect(chips).toHaveLength(3)
      for (const [index, family] of ['floral', 'citrus', 'orchard'].entries()) {
        expect(chips[index].textContent.startsWith(['jasmine', 'bergamot', 'peach'][index])).toBe(true)
        expect(chips[index].style.background).toBe(`var(--flavour-${family})`)
        expect(chips[index].style.color).toBe(`var(--flavour-${family}-ink)`)
      }
      expect(page.container.textContent).toContain('Jasmine makes this one floral')
    } finally {
      await page.unmount()
    }
  })

  it('keeps working wishlist, Edit and favourite controls in a page header outside the hero', async () => {
    const page = await detailPage()
    try {
      const header = byClass(page.container, 'coffee-page__header')!
      const actions = byClass(header, 'coffee-page__actions')!
      const hero = byClass(page.container, 'coffee-hero')!
      expect(header).toBeDefined()
      expect(hero.contains(header)).toBe(false)
      expect(elements(hero).some((element) => hasClass(element, 'coffee-page__actions'))).toBe(false)
      expect(hero.textContent).toContain('Harbor Lane Roasters')
      expect(hero.textContent).toContain('Guji Hambela Washed')
      expect(hero.textContent).toContain('jasmine, bergamot, white peach, honey')

      const wishlist = actions.all('button').find((button) => button.textContent === 'Add to wishlist')!
      const favorite = actions.all('button').find((button) => button.getAttribute('aria-label') === 'Mark Guji Hambela Washed as favorite')!
      const edit = actions.all('a').find((link) => link.textContent === 'Edit')!
      expect(edit.getAttribute('href')).toBe('/coffees/7/edit')
      for (const control of [wishlist, edit, favorite]) {
        expect(actions.contains(control)).toBe(true)
        expect(tabStops(actions).some((candidate) => candidate === control)).toBe(true)
        expect(control.getAttribute('class')).toContain('btn--sm')
      }

      await act(async () => props(favorite).onClick())
      await page.settle()
      expect(page.patches).toContainEqual({ path: '/api/v1/coffees/7', body: { is_favorite: true } })

      await act(async () => props(wishlist).onClick())
      const dialog = page.container.all('dialog').find((candidate) => candidate.open && candidate.textContent.includes('Add to wishlist'))
      expect(dialog).toBeDefined()
    } finally {
      await page.unmount()
    }
  })

  it('right-aligns the external header actions and gives the tasting-note lead the 24px token', async () => {
    const rules = await cssRules('../library/coffee-page.css')
    expect(declared(rules, '.coffee-page__header')).toContain('justify-content: flex-end;')
    expect(declared(rules, '.coffee-page__actions')).toContain('justify-content: flex-end;')
    expect(declared(rules, '.coffee-page .coffee-page__actions .btn')).toContain('font-size: var(--text-sm);')
    expect(declared(rules, '.coffee-hero__notes')).toContain('font-size: var(--text-xl);')
    expect(declared(await cssRules('../../styles/tokens.css'), ':root')).toContain('--text-xl: 1.5rem;')
  })
})
