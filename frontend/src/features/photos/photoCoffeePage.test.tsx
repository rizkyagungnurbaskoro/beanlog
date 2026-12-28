import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { CoffeeDetailPage } from '../library/CoffeeDetailPage'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { DEFAULT_OUTLINE } from './photoOutline'

vi.mock('../sensory/CoffeeSensory', () => ({ CoffeeSensorySection: () => null }))

afterEach(() => vi.unstubAllGlobals())

function syntheticPhoto(id: number, isPrimary: boolean) {
  return {
    id,
    coffee_id: 1,
    bag_id: 3,
    kind: id % 2 === 0 ? 'label' : 'package',
    caption: null,
    content_type: 'image/png',
    byte_size: 128,
    width: 1200,
    height: 800,
    original_filename: `synthetic-${id}.png`,
    is_primary: isPrimary,
    position: id - 1,
    created_at: '2026-12-01T00:00:00Z',
    file_url: `/synthetic-photos/${id}.png`,
    outline: isPrimary ? DEFAULT_OUTLINE : null,
  }
}

async function coffeePage(photoCount: number) {
  const document = photoDom()
  vi.stubGlobal('fetch', () => new Promise<Response>(() => {}))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  const items = Array.from({ length: photoCount }, (_, index) => syntheticPhoto(index + 1, photoCount > 1 && index === 0))
  client.setQueryData(['coffee', 1], {
    id: 1,
    name: 'Misty Valley',
    roaster: null,
    tasting_notes: [],
    primary_photo_id: photoCount > 1 ? 1 : null,
    country: 'Ethiopia',
    is_archived: false,
    is_wishlisted: false,
    is_favorite: false,
    is_blend: false,
    remaining_weight_mg: 0,
    active_bag_count: 0,
    photo_count: photoCount,
    roast_level: null,
  })
  client.setQueryData(['bags', { coffee: 1 }], { items: [], total: 0 })
  client.setQueryData(['photos', 1], { items, total: photoCount, limit: 10 })
  client.setQueryData(['photo', 1], items[0])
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
  return {
    host,
    client,
    items,
    done: async () => act(async () => root.unmount()),
  }
}

function tiles(grid: FakeElement): FakeElement[] {
  return grid.childNodes.filter((node): node is FakeElement => node.nodeType === 1 && node.nodeName === 'LI')
}

describe('photoCoffeePage', () => {
  it('puts landscape photos and the final add tile directly under the hero, with plain metadata and working actions', async () => {
    const view = await coffeePage(1)
    try {
      const hero = byClass(view.host, 'header', 'coffee-hero')[0]
      const section = byClass(view.host, 'section', 'coffee-page__photos')[0]
      const body = byClass(view.host, 'div', 'coffee-body')[0]
      expect(hero.nextSibling).toBe(section)
      expect(section.nextSibling).toBe(body)
      expect(byClass(view.host, 'div', 'record-main')[0].contains(section)).toBe(false)

      const rules = await cssRules('../photos/photos.css')
      expect(declared(rules, '.coffee-page__photos')).toContain('width: 100%;')
      const ratio = /aspect-ratio:\s*(\d+)\s*\/\s*(\d+)/.exec(declared(rules, '.photo-tile img'))
      expect(ratio).not.toBeNull()
      expect(Number(ratio![1])).toBeGreaterThan(Number(ratio![2]))
      // The add tile lines up with a thumbnail: same ratio, top aligned, and no track so narrow that its content makes it grow.
      const addRule = declared(rules, '.photo-tile--add:has(.uploader__start)')
      expect(addRule).toContain(`${ratio![0]};`)
      const gridRule = declared(rules, '.photo-grid')
      expect(gridRule).toContain('align-items: start;')
      // auto-fit drops empty columns, so a few tiles still span the row.
      const track = /repeat\(auto-fit, minmax\(min\(100%, (\d+)px\), 1fr\)\)/.exec(gridRule)
      expect(track).not.toBeNull()
      // At the narrowest track: 16px padding twice, a 44px button, a 12px gap and two lines of hint.
      const tileHeight = Number(track![1]) * Number(ratio![2]) / Number(ratio![1])
      expect(tileHeight).toBeGreaterThanOrEqual(2 * 16 + 44 + 12 + 40)
      expect(declared(rules, '.photo-tile--add .uploader__start .btn')).toContain('white-space: normal;')
      expect(declared(rules, '.photo-tile--add:has(.uploader)')).toContain('grid-column: 1 / -1;')

      const grid = byClass(section, 'ul', 'photo-grid')[0]
      const photoTiles = tiles(grid)
      expect(photoTiles).toHaveLength(2)
      const addTile = photoTiles.at(-1)!
      expect(addTile.getAttribute('class')).toContain('photo-tile--add')
      const metadata = byClass(photoTiles[0], 'div', 'photo-tile__meta')[0]
      expect(metadata.textContent).toContain('Packaging')
      expect(metadata.textContent).toContain('Bag #3')
      expect(metadata.textContent).not.toContain('·')

      const shelf = byText(metadata, 'button', 'Put on the shelf')!
      const remove = byText(metadata, 'button', 'Delete')!
      expect(shelf.hasAttribute('disabled')).toBe(false)
      expect(remove.hasAttribute('disabled')).toBe(false)
      const add = byText(addTile, 'button', 'Add another photo')!
      await act(async () => props(add).onClick())
      expect(byText(addTile, 'label', 'Choose a photo')).toBeDefined()
      expect(addTile.all('input').some((input) => input.getAttribute('accept') !== null)).toBe(true)
      await act(async () => props(remove).onClick())
      expect(view.host.all('dialog').some((dialog) => dialog.open && dialog.textContent.includes('Delete this photo?'))).toBe(true)
    } finally {
      await view.done()
    }
  })

  it('keeps the lone add tile to one column when there is no photo', async () => {
    const view = await coffeePage(0)
    try {
      const grid = byClass(view.host, 'ul', 'photo-grid')[0]
      expect(tiles(grid)).toHaveLength(1)
      expect(byText(tiles(grid)[0], 'button', 'Add a photo of the bag')).toBeDefined()
      const rules = await cssRules('../photos/photos.css')
      expect(declared(rules, '.photo-grid:has(> .photo-tile--add:only-child)')).toContain('repeat(auto-fill,')
    } finally {
      await view.done()
    }
  })

  it('keeps all ten photo actions aligned and restores upload as soon as there is room', async () => {
    const view = await coffeePage(10)
    try {
      const section = byClass(view.host, 'section', 'coffee-page__photos')[0]
      const grid = byClass(section, 'ul', 'photo-grid')[0]
      expect(grid.all('img')).toHaveLength(10)
      expect(tiles(grid)).toHaveLength(11)
      expect(byClass(grid, 'button', 'btn').filter((button) => button.textContent === 'Put on the shelf')).toHaveLength(9)
      expect(byClass(grid, 'button', 'btn').filter((button) => button.textContent === 'Delete')).toHaveLength(10)
      expect(tiles(grid).at(-1)!.textContent).toContain('This coffee already has 10 photos. Delete one to add another.')
      expect(byText(grid, 'button', 'Add another photo')).toBeUndefined()

      await act(async () => {
        view.client.setQueryData(['photos', 1], { items: view.items.slice(0, 9), total: 9, limit: 10 })
      })
      await settle()
      const reduced = byClass(section, 'ul', 'photo-grid')[0]
      const addTile = tiles(reduced).at(-1)!
      expect(addTile.getAttribute('class')).toContain('photo-tile--add')
      await act(async () => props(byText(addTile, 'button', 'Add another photo')!).onClick())
      expect(byText(addTile, 'label', 'Choose a photo')).toBeDefined()
    } finally {
      await view.done()
    }
  })
})
