import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, useEffect } from 'react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastContext } from '../../components/toast-context'
import { CoffeeDetailPage } from '../library/CoffeeDetailPage'
import { props } from '../inventory/fakeDom.testutil'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { DEFAULT_OUTLINE } from './photoOutline'

afterEach(() => vi.unstubAllGlobals())

describe('photoOutline coffee header', () => {
  async function page(outline: typeof DEFAULT_OUTLINE | null) {
    const document = photoDom()
    vi.stubGlobal('fetch', () => new Promise(() => {}))
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(['coffee', 1], {
      id: 1, name: 'Misty Valley', roaster: null, tasting_notes: [], primary_photo_id: 7, country: 'Ethiopia',
      is_archived: false, is_wishlisted: false, is_favorite: false, is_blend: false, remaining_weight_mg: 0,
      active_bag_count: 0, photo_count: 1, roast_level: null,
    })
    client.setQueryData(['bags', { coffee: 1 }], {
      items: [{ id: 3, status: 'finished', purchased_weight_mg: 1_000_000, remaining_weight_mg: 0 }],
      total: 1,
    })
    client.setQueryData(['photo', 7], { id: 7, file_url: '/api/v1/photos/7/file', outline })
    const { host, root } = await mount(document)
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify() {} }}>
          <MemoryRouter initialEntries={['/coffees/1']}>
            <Routes>
              <Route path="/coffees/:coffeeId" element={<CoffeeDetailPage />} />
            </Routes>
          </MemoryRouter>
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await settle()
    const header = host.all('header')[0]
    const widths = header.all('canvas').map((canvas) => canvas.getAttribute('width'))
    const shown = byClass(header, 'span', 'coffee-hero__photo').map((el) => el.style.width)
    const result = {
      widths: [...widths, ...shown],
      portrait: byClass(header, 'span', 'coffee-hero__photo').length,
      labelInHeader: byClass(header, 'div', 'coffee-label').length,
      labels: byClass(host, 'div', 'coffee-label').length,
      bagPanel: host.textContent.includes('Correct the weight'),
    }
    await act(async () => root.unmount())
    return result
  }

  it('keeps the straightened photo, unstretched, once no bag has coffee left', async () => {
    expect(await page(DEFAULT_OUTLINE)).toEqual({ widths: ['117', '117px'], portrait: 1, labelInHeader: 0, labels: 1, bagPanel: false })
  })

  it('keeps the label in the header for a photo without an outline', async () => {
    expect(await page(null)).toEqual({ widths: [], portrait: 0, labelInHeader: 1, labels: 1, bagPanel: false })
  })

  it('does not carry a chosen file from one coffee to the next', async () => {
    const document = photoDom()
    vi.stubGlobal('fetch', () => new Promise(() => {}))
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    for (const id of [1, 2]) {
      client.setQueryData(['coffee', id], {
        id, name: `Coffee ${id}`, roaster: null, tasting_notes: [], primary_photo_id: null, country: 'Ethiopia',
        is_archived: false, is_wishlisted: false, is_favorite: false, is_blend: false, remaining_weight_mg: 0,
        active_bag_count: 0, photo_count: 0, roast_level: null,
      })
      client.setQueryData(['bags', { coffee: id }], { items: [], total: 0 })
      client.setQueryData(['photos', id], { items: [] })
    }
    let go: (to: string) => void = () => {}
    function Navigation() {
      const navigate = useNavigate()
      useEffect(() => {
        go = (to) => void navigate(to)
      })
      return null
    }
    const { host, root } = await mount(document)
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify() {} }}>
          <MemoryRouter initialEntries={['/coffees/1']}>
            <Navigation />
            <Routes>
              <Route path="/coffees/:coffeeId" element={<CoffeeDetailPage />} />
            </Routes>
          </MemoryRouter>
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await settle()
    await act(async () => props(byText(host, 'button', 'Add a photo of the bag')!).onClick())
    const file = new File(['x'], 'first-coffee.jpg', { type: 'image/jpeg' })
    await act(async () => props(host.all('input').find((i) => i.getAttribute('accept') !== null)!).onChange({ target: { files: [file] } }))
    expect(host.textContent).toContain('first-coffee.jpg')
    await act(async () => go('/coffees/2'))
    await settle()
    expect(host.textContent).toContain('Coffee 2')
    expect(host.textContent).not.toContain('first-coffee.jpg')
    await act(async () => root.unmount())
  })
})
