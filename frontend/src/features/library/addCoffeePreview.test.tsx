import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../components/Toast'
import { emptyBagFields, type BagFields } from '../inventory/bagFields'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { bagSize } from '../shelf/bagHeight'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { bagProblems, coffeeProblems, headline, noteCaption, previewNotes, wantsBag } from './addCoffee'
import { emptyCoffee } from './coffeeValues'
import { RegisterCoffeePage } from './RegisterCoffeePage'
import { BagBasics, BagPreview } from './RegisterParts'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
vi.stubGlobal('requestAnimationFrame', () => 0)
// The toast uses the window's timers, which the fake window lacks.
Object.assign(window, { setTimeout, clearTimeout })
afterAll(() => vi.unstubAllGlobals())

const typed = (patch: Partial<BagFields>): BagFields => ({ ...emptyBagFields(), ...patch })

const preview = (patch: Partial<Parameters<typeof BagPreview>[0]> = {}) =>
  renderToStaticMarkup(<BagPreview name="" roaster="" notes={[]} weight="" roastDate="" openedOn="" {...patch} />)

const page = (node: ReactNode) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter>{node}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )

describe('preview bag', () => {
  it('takes its colour from the first note, including one still being typed', () => {
    expect(preview()).toContain('var(--flavour-none)')
    expect(preview({ notes: previewNotes([], 'jasmine') })).toContain('var(--flavour-floral)')
    const saved = preview({ notes: previewNotes(['jasmine', 'bergamot'], 'lemon') })
    expect(saved).toContain('var(--flavour-floral)')
    expect(saved).not.toContain('var(--flavour-citrus)')
    expect(saved).toContain('jasmine, bergamot')
  })

  it('shows what was typed and keeps the shelf size order and sealed or opened shape', () => {
    const html = preview({ name: 'Gesha Village Lot 74', roaster: 'Kettle Theory', weight: '200', roastDate: '2026-12-18' })
    for (const text of ['Gesha Village Lot 74', 'Kettle Theory', '200 g', 'Roasted 18 Dec']) expect(html).toContain(text)
    expect(html).toContain(`height:${Math.round(bagSize(200_000).height * 1.6)}px`)
    expect(html).toContain('coffee-bag__body--sealed')
    expect(preview({ openedOn: '2026-12-20' })).toContain('coffee-bag__body--opened')
  })

  it('leaves the grams off the label while they are not a number', () => {
    expect(preview({ weight: 'two hundred' })).not.toContain('bag-preview__grams')
  })

  it('says why the bag has its colour', () => {
    expect(noteCaption('jasmine')).toBe('The first note decides the bag colour. Jasmine makes this one floral.')
    expect(noteCaption('mystery')).toContain('stays plain')
  })
})

describe('form mistakes', () => {
  it('asks for a number and keeps the words that were typed', () => {
    const v = typed({ weight: 'two hundred', roast_date: '2026-12-18' })
    const errors = bagProblems(v)
    expect(errors.weight).toBe('Enter grams as a number, such as 200.')
    const html = renderToStaticMarkup(<BagBasics v={v} set={() => {}} errors={errors} server={null} />)
    expect(html).toContain('value="two hundred"')
    expect(html).toContain('value="2026-12-18"')
    expect(html).toContain('aria-invalid="true"')
    expect(html).toContain('Enter grams as a number, such as 200.')
  })

  it('keeps the advice about the decimal dot for a comma', () => {
    expect(bagProblems(typed({ weight: '18,5' })).weight).toContain('Use a dot')
    expect(bagProblems(typed({ weight: '200' })).weight).toBeUndefined()
    expect(bagProblems(typed({ weight: '200.1234' })).weight).toContain('up to 3 decimals')
    expect(bagProblems(typed({ weight: '200g' })).weight).toBe('Enter grams as a number, such as 200.')
  })

  it('counts the things to fix', () => {
    const name = coffeeProblems(emptyCoffee(), '').name
    expect(name).toBe('Enter the name printed on the bag.')
    expect(headline(0)).toBe('Write the bag label')
    expect(headline(2)).toBe('Two things to fix')
  })

  it('plans a bag only once something about one is filled in', () => {
    const today = emptyBagFields().purchased_on
    expect(wantsBag(emptyBagFields(), today)).toBe(false)
    expect(wantsBag(typed({ weight: 'two hundred' }), today)).toBe(true)
    expect(wantsBag(typed({ roast_date: '2026-12-18' }), today)).toBe(true)
    expect(wantsBag(typed({ purchased_on: '2026-01-02' }), today)).toBe(true)
  })
})

describe('add coffee page', () => {
  it('opens with a plain bag, sentence-case labels and a button that can be pressed', () => {
    const html = page(<RegisterCoffeePage />)
    expect(html).toContain('<h1>Write the bag label</h1>')
    for (const label of ['Coffee name', 'Roaster', 'Roast', 'In the bag', 'Roasted on', 'Notes on the bag']) {
      expect(html).toContain(label)
    }
    expect(html).toContain('var(--flavour-none)')
    expect(html).toMatch(/<button(?![^>]*disabled)[^>]*type="submit"[^>]*>Add coffee/)
  })
})

interface Sent { path: string; key: string | undefined }

/** The mounted page over a fake server; `bagReplies` are the statuses the bag request gets in turn. */
async function mount(bagReplies: number[] = []) {
  const posts: Sent[] = []
  const reply = (body: unknown, status = 200) =>
    Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', (path: string, init?: RequestInit) => {
    if (init?.method !== 'POST') {
      return reply(path.includes('facets') ? { countries: [], processes: [], roast_levels: [], varieties: [] } : { items: [], total: 0 })
    }
    posts.push({ path, key: (init.headers as Record<string, string>)['Idempotency-Key'] })
    if (!path.endsWith('/bags')) return reply({ id: 7, name: 'Lot 74', warnings: [] }, 201)
    const status = bagReplies.shift() ?? 201
    return reply(status < 300 ? {} : { error: { code: 'busy', message: 'BeanLog is busy.' } }, status)
  })
  const router = createMemoryRouter(
    [{ path: '/library/new', element: <RegisterCoffeePage /> }, { path: '/coffees/:coffeeId', element: <p>Saved page</p> }],
    { initialEntries: ['/library/new'] },
  )
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container as unknown as Element)
  await act(async () => root.render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>,
  ))
  const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })
  const input = (label: string) =>
    container.all('label').find((l) => l.textContent.startsWith(label))!.parentNode!.all('input')[0]
  const button = (name: string) =>
    container.all('button').find((b) => b.textContent === name || b.getAttribute('aria-label') === name)!
  return {
    posts, container, input, button, settle,
    path: () => router.state.location.pathname,
    type: (element: FakeElement, value: string) => act(async () => props(element).onChange({ target: { value } })),
    press: (element: FakeElement) => act(async () => props(element).onClick()),
    submit: async () => {
      await act(async () => props(container.all('form')[0]).onSubmit({ preventDefault() {} }))
      await settle()
    },
    unmount: () => act(async () => root.unmount()),
  }
}

describe('adding the coffee', () => {
  it('keeps everything typed and sends nothing while the grams are words', async () => {
    const page = await mount()
    await page.type(page.input('Coffee name'), 'Lot 74')
    await page.type(page.input('In the bag'), 'two hundred')
    await page.type(page.input('Roasted on'), '2026-12-18')
    await page.submit()
    expect(page.posts).toEqual([])
    expect(page.container.textContent).toContain('Enter grams as a number, such as 200.')
    expect(page.container.textContent).toContain('One thing to fix')
    expect(props(page.input('Coffee name')).value as unknown).toBe('Lot 74')
    expect(props(page.input('In the bag')).value as unknown).toBe('two hundred')
    expect(props(page.input('Roasted on')).value as unknown).toBe('2026-12-18')
    await page.unmount()
  })

  it('retries only the bag after it fails, once its grams are still a number', async () => {
    const page = await mount([503])
    await page.type(page.input('Coffee name'), 'Lot 74')
    await page.type(page.input('In the bag'), '200')
    await page.submit()
    expect(page.container.textContent).toContain('The coffee was saved.')

    await page.type(page.input('In the bag'), 'two hundred')
    await page.submit()
    expect(page.posts).toHaveLength(2)
    expect(page.container.textContent).toContain('Enter grams as a number, such as 200.')

    await page.type(page.input('In the bag'), '200')
    await page.submit()
    expect(page.posts.map((p) => p.path.replace(/.*(\/coffees.*)/, '$1'))).toEqual(['/coffees', '/coffees/7/bags', '/coffees/7/bags'])
    expect(page.posts[2].key).toBe(page.posts[1].key)
    expect(page.path()).toBe('/coffees/7')
    await page.unmount()
  })

  it('puts the roaster’s own wording back when a swatch is pressed again', async () => {
    const page = await mount()
    const words = () => props(page.input('Roast level in their words')).value as unknown
    await page.type(page.input('Roast level in their words'), 'Nordic light')
    await page.press(page.button('Light roast'))
    await page.press(page.button('Dark roast'))
    expect(words()).toBe('Dark')
    await page.press(page.button('Dark roast'))
    expect(words()).toBe('Nordic light')
    await page.unmount()
  })

  it('lets a group with a mistake be closed, and opens it again on the next try', async () => {
    const page = await mount()
    const open = (action: string) => props(page.button(action))['aria-expanded'] as unknown
    await page.type(page.input('Coffee name'), 'Lot 74')
    await page.type(page.input('Altitude from'), 'high')
    await page.submit()
    expect(open('Hide where it was grown')).toBe(true)
    await page.press(page.button('Hide where it was grown'))
    expect(open('Add origin')).toBe(false)
    await page.submit()
    expect(open('Hide where it was grown')).toBe(true)
    await page.unmount()
  })
})

describe('preview panel layout', () => {
  it('pulls up to the header only when nothing stands above the page', async () => {
    const rules = await cssRules('../library/register.css')
    expect(declared(rules, '.main > .register:first-child')).toContain('margin-top')
    expect(declared(rules, '.register')).not.toMatch(/margin(-top)?:\s*calc/)
  })

  it('shortens long words and never cuts the label’s grams and date', async () => {
    const rules = await cssRules('../library/register.css')
    expect(declared(rules, '.bag-preview__label')).not.toMatch(/max-height|overflow:\s*hidden/)
    for (const part of ['name', 'roaster', 'notes']) {
      expect(declared(rules, `.bag-preview__${part}`)).toContain('line-clamp')
    }
  })
})
