// The draft page mounted and driven: what was typed must outlive saving, failing and refetching.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterAll, describe, expect, it, vi } from 'vitest'
import type { Session } from '../../api/brewing'
import { ToastProvider } from '../../components/Toast'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { SessionPage } from './Brew'

const document = await vi.hoisted(async () => (await import('../inventory/fakeDom.testutil')).installFakeDom())
afterAll(() => vi.unstubAllGlobals())

const draft = {
  id: 1, status: 'draft', coffee_id: 1, coffee_name: 'Guji Hambela', recipe_name: null, method: 'pour_over', steps: [],
  updated_at: '2026-12-25T01:00:00Z', brewed_at: '2026-12-25T01:00:00Z', review: null, objective: null, experiment_id: null,
  planned_dose_mg: 15_000, planned_water_mg: 250_000, planned_temp_c: 94, planned_grind_setting: '21', planned_time_s: 180, planned_ratio: '1:16.7',
  dose_mg: null, water_mg: null, water_temp_c: null, grind_setting: null, brew_time_s: null, ratio: null, roast_age_days: 45,
  brewer_id: null, grinder_id: null, filter_id: null, brewer_name: null, grinder_name: null, filter_name: null, water_note: null, observations: null,
  bag: { id: 3, status: 'active', remaining_weight_mg: 98_800, purchased_weight_mg: 250_000, roast_date: null, freshness: { days_since_roast: 45 } },
} as unknown as Session

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

async function mount(post: (attempt: number) => Response) {
  const server = { session: draft, keys: [] as string[] }
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      server.session = { ...server.session, updated_at: '2026-12-25T02:00:00Z' }
      return json(server.session)
    }
    if (init?.method === 'POST') {
      server.keys.push((init.headers as Record<string, string>)['Idempotency-Key'])
      return post(server.keys.length)
    }
    if (url.includes('/brews/1')) return json(server.session)
    return json(url.includes('equipment') ? [] : { tasting_notes: [] })
  })
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
  client.setQueryData(['brew', 1], draft)
  const router = createMemoryRouter([{ path: '/lab/brews/:sessionId', element: <SessionPage /> }], { initialEntries: ['/lab/brews/1'] })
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
  const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)) })
  const button = (name: string) => container.all('button').find((b) => b.textContent === name)
  const press = async (name: string) => {
    const b = button(name)!
    await act(async () => {
      if (props(b).onClick) props(b).onClick()
      else props(container.all('form')[0]).onSubmit({ preventDefault() {} })
    })
    await settle()
  }
  const nextTime = () => container.all('textarea').find((x) => (props(x).maxLength as unknown) === 5000) as FakeElement
  const enjoyment = () => container.all('input').filter((i) => (props(i).name as unknown) === 'enjoyment')[7]
  await act(async () => props(nextTime()).onChange({ target: { value: 'Grind finer' } }))
  await act(async () => props(enjoyment()).onChange())
  const typed = () => [props(nextTime()).value as unknown, props(enjoyment()).checked as unknown]
  return { server, client, container, press, button, typed, settle, unmount: () => act(async () => root.unmount()) }
}

const lost = () => { throw new TypeError('offline') }

describe('the draft page', () => {
  it('keeps the tasting when the draft is saved and read again', async () => {
    const page = await mount(lost)
    await page.press('Save draft')
    expect(page.client.getQueryData<Session>(['brew', 1])?.updated_at).toBe('2026-12-25T02:00:00Z')
    expect(page.typed()).toEqual(['Grind finer', true])
    expect(page.container.textContent).toContain('The tasting is kept only when you save the brew.')
    await page.unmount()
  })

  it('keeps every tasting field and brew edit through Save draft', async () => {
    const page = await mount(lost)
    const all = (tag: string) => page.container.all(tag)
    const radio = (name: string, n: number) => all('input').filter((i) => (props(i).name as unknown) === name)[n - 1]
    const byMax = (maxLength: number) => all('input').filter((i) => (props(i).maxLength as unknown) === maxLength)
    const grind = () => byMax(200)[0]
    const note = () => byMax(100)[0]
    const type = (element: () => FakeElement, value: string) => act(async () => props(element()).onChange({ target: { value } }))
    await act(async () => props(radio('sweetness', 4)).onChange())
    await act(async () => props(radio('acidity', 3)).onChange())
    await type(grind, '19')
    await type(note, 'peach')
    await act(async () => props(note()).onKeyDown({ key: 'Enter', preventDefault() {} }))
    await type(note, 'hon') // still being typed, not yet a note
    await page.press('Save draft')
    expect(page.client.getQueryData<Session>(['brew', 1])?.updated_at).toBe('2026-12-25T02:00:00Z')
    expect(page.typed()).toEqual(['Grind finer', true])
    expect([props(radio('sweetness', 4)).checked, props(radio('acidity', 3)).checked] as unknown[]).toEqual([true, true])
    expect([props(grind()).value, props(note()).value] as unknown[]).toEqual(['19', 'hon'])
    expect(page.button('peach')).toBeDefined()
    await page.unmount()
  })

  it('keeps what was typed through a lost response, going back and trying again', async () => {
    const page = await mount(lost)
    await page.press('Save brew')
    expect(page.container.textContent).toContain('This brew isn’t saved yet')
    expect(page.container.textContent).toContain('Guji Hambela, 15 g, enjoyment 8')
    await page.press('Try saving again')
    await page.press('Back to the form')
    expect(page.button('Try saving again')).toBeUndefined()
    expect(page.typed()).toEqual(['Grind finer', true])
    expect(page.server.keys).toHaveLength(2)
    expect(page.server.keys[1]).toBe(page.server.keys[0])
    await page.unmount()
  })

  it('stays on the form when a lost attempt is followed by a refusal', async () => {
    const page = await mount((attempt) => (attempt === 1 ? lost() : json({ code: 'validation_error', detail: 'Water is too high.' }, 422)))
    await page.press('Save brew')
    page.server.session = { ...draft, status: 'completed' }
    await act(async () => { await page.client.invalidateQueries({ queryKey: ['brew', 1] }) })
    await page.press('Try saving again')
    expect(page.container.textContent).toContain('Water is too high.')
    expect(page.typed()).toEqual(['Grind finer', true])
    await page.unmount()
  })

  it('says so, and keeps the tasting, when the brew was saved somewhere else', async () => {
    const page = await mount(() => json({ code: 'session_already_completed', detail: 'Already completed.' }, 409))
    page.server.session = { ...draft, status: 'completed' }
    await page.press('Save brew')
    expect(page.container.textContent).toContain('This brew was already saved, perhaps in another tab')
    expect(page.button('Open the saved brew')).toBeDefined()
    expect(page.button('Save brew')).toBeUndefined()
    expect(page.typed()).toEqual(['Grind finer', true])
    await page.unmount()
  })

  it('lets the form go after a plain refusal without losing what was typed', async () => {
    const page = await mount(() => json({ code: 'insufficient_stock', detail: 'Not enough in the bag.' }, 409))
    await page.press('Save brew')
    expect(page.container.textContent).toContain('Not enough in the bag.')
    expect(page.typed()).toEqual(['Grind finer', true])
    await page.unmount()
  })
})
