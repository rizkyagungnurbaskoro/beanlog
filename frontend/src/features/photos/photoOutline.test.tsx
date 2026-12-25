import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { Photo } from '../../api/types'
import { CoffeeBag } from '../../components/CoffeeBag'
import { ToastContext } from '../../components/toast-context'
import { installFakeDom, props, type FakeElement } from '../inventory/fakeDom.testutil'
import { bagHeight } from '../shelf/bagHeight'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { byClass, byText, mount, photoDom } from './photoDom.testutil'
import { affine, bagMesh, BIG_STEP, DEFAULT_OUTLINE, moveByKey, nearestPoint, outlineUsable, placePoint, rollGeometry, STEP, straighten } from './photoOutline'
import { PhotoBagBody } from './PhotoBagBody'
import { OutlineEditor } from './OutlineEditor'

describe('photoOutline roll-out', () => {
  it('keeps the bottom of the photo and cuts the top with the drawn bag’s height formula', () => {
    const height = bagHeight(255, 130_000, 340_000)
    const { strip, body, sourceTop } = rollGeometry(255, height, true)
    expect(body + strip).toBe(height)
    expect(sourceTop + body).toBe(255) // the last row of the picture stays on the shelf
    expect(strip).toBe(12)
  })

  it('shows a sealed, full bag whole and rolls an opened one even when full', () => {
    expect(rollGeometry(255, 255, false)).toEqual({ strip: 0, body: 255, sourceTop: 0 })
    expect(rollGeometry(255, 255, true)).toEqual({ strip: 12, body: 243, sourceTop: 12 })
    expect(rollGeometry(160, 38, true)).toEqual({ strip: 12, body: 26, sourceTop: 134 })
  })

  it('mirrors the rows under the tie from the body’s own height, so they follow it while it moves', () => {
    const picture = { width: 106, height: 255 } as HTMLCanvasElement
    const html = renderToStaticMarkup(<PhotoBagBody picture={picture} width={106} fullHeight={255} height={130} opened />)
    expect(html).toContain('clip-path:inset(0 0 calc(100% - 12px) 0)')
    expect(html).toContain('top:calc(24px - 100%)')
    // Turned over, row s of the picture lies at (top + fullHeight - s): at any height of the
    // body, the row at the tie is the first one left on the shelf below it.
    for (const height of [255, 190, 130]) {
      const { strip, sourceTop } = rollGeometry(255, height, true)
      expect(2 * strip - height + 255 - sourceTop).toBe(strip)
    }
  })
})

describe('photoOutline transition', () => {
  it('moves the strip and the bag together over one 400 ms height transition', async () => {
    const document = photoDom()
    const { host, root } = await mount(document)
    const picture = { width: 106, height: 255 } as HTMLCanvasElement
    const show = (height: number) => act(async () => root.render(
      <PhotoBagBody picture={picture} width={106} fullHeight={255} height={height} opened />,
    ))
    const roll = () => byClass(host, 'span', 'coffee-bag__roll')[0]
    const placed = () => [roll().style.clipPath, (roll().childNodes[0] as unknown as FakeElement).style.top]
    await show(50)
    const before = placed()
    const tie = () => byClass(host, 'span', 'coffee-bag__tie')[0].style.top
    const tied = tie()
    await show(40) // a small bag near empty: the strip and tie keep their place on the body
    expect(tie()).toBe(tied)
    expect(placed()).toEqual(before)
    await show(130)
    // Nothing about the strip is set for the new weight: it follows the body's own height.
    expect(placed()).toEqual(before)
    expect(byClass(host, 'span', 'coffee-bag__body')[0].style.height).toBe('130px')
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  it('animates only the body height, and not at all with reduced motion', async () => {
    const fs = await vi.importActual<{ readFileSync: (file: URL, encoding: 'utf8') => string }>('node:fs')
    const css = fs.readFileSync(new URL('../../components/CoffeeBag.css', import.meta.url), 'utf8')
    expect(css.match(/transition|animation:/g)).toHaveLength(1)
    expect(css).toMatch(
      /@media \(prefers-reduced-motion: no-preference\) \{\s*\.coffee-bag__body \{\s*transition: height 400ms [^;]+;\s*\}\s*\}/,
    )
  })
})

describe('photoOutline shape', () => {
  const at = (...points: number[][]) => points.map(([x, y]) => ({ x, y }))

  it('accepts a bag and refuses points that collapse, cross or run backwards', () => {
    expect(outlineUsable(DEFAULT_OUTLINE)).toBe(true)
    expect(outlineUsable(DEFAULT_OUTLINE.map(() => ({ x: 0.5, y: 0.5 })))).toBe(false)
    expect(outlineUsable(at([0, 0], [0.2, 0.2], [0.4, 0.4], [0.6, 0.6], [0.8, 0.8], [1, 1]))).toBe(false)
    const [tl, tr, r, br, bl, l] = DEFAULT_OUTLINE
    expect(outlineUsable([tr, tl, r, br, bl, l])).toBe(false) // the top corners swapped
    expect(outlineUsable([tl, tr, r, bl, br, l])).toBe(false) // the bottom corners swapped
    expect(outlineUsable([...DEFAULT_OUTLINE].reverse())).toBe(false)
    expect(outlineUsable(placePoint(DEFAULT_OUTLINE, 1, tl))).toBe(false)
  })

  it('accepts a small bag in a large photo', () => {
    // 155 × 260 px of a 4032 × 3024 photo: a third of one percent.
    const [w, h] = [155 / 4032, 260 / 3024]
    const small = at([0.1, 0], [0.9, 0], [1, 0.3], [0.97, 1], [0.03, 1], [0, 0.3])
      .map((p) => ({ x: 0.5 + p.x * w, y: 0.4 + p.y * h }))
    expect(outlineUsable(small)).toBe(true)
    // 100 × 160 px of 12,000 × 9,000, down to a plain rectangle.
    const [fw, fh] = [100 / 12_000, 160 / 9000]
    const far = at([0, 0], [1, 0], [1, 0.3], [1, 1], [0, 1], [0, 0.3])
      .map((p) => ({ x: 0.5 + p.x * fw, y: 0.4 + p.y * fh }))
    expect(outlineUsable(far)).toBe(true)
    // 400 × 650 px of 10,000 × 12,000 with the side points only 6 px under the top corners.
    const [sw, sh] = [400 / 10_000, 650 / 12_000]
    const thin = at([0, 0], [1, 0], [1, 6 / 650], [1, 1], [0, 1], [0, 6 / 650])
      .map((p) => ({ x: 0.5 + p.x * sw, y: 0.4 + p.y * sh }))
    expect(outlineUsable(thin)).toBe(true)
  })

  it('refuses a part with no area, which would leave that part of the picture blank', () => {
    const [tl, tr, r, br, bl, l] = DEFAULT_OUTLINE
    const level = (p: typeof tl, y: number) => ({ x: p.x, y })
    expect(outlineUsable([tl, tr, level(r, tr.y), br, bl, level(l, tl.y)])).toBe(false) // flat upper part
    expect(outlineUsable([tl, tr, level(r, br.y), br, bl, level(l, bl.y)])).toBe(false) // flat lower part
    expect(outlineUsable([tl, tr, r, br, bl, { x: 0.5, y: tl.y }])).toBe(false) // a corner on a side
  })

  it('takes the marker that was pressed, whichever touch area lies on top', () => {
    const close = placePoint(DEFAULT_OUTLINE, 1, { x: 0.36, y: 0.08 })
    // 200 px wide: points 0 and 1 are 12 px apart, well inside one 44 px area.
    expect(nearestPoint(close, 61, 16, 200, 200, 1)).toBe(0)
    expect(nearestPoint(close, 71, 16, 200, 200, 0)).toBe(1)
    const stacked = placePoint(close, 1, close[0])
    expect(nearestPoint(stacked, 60, 16, 200, 200, 1)).toBe(1)
  })
})

describe('photoOutline straightening', () => {
  it('carries the six points onto the corners and sides of the bag', () => {
    const outline = [[0.2, 0.1], [0.8, 0.1], [0.9, 0.4], [0.9, 0.9], [0.1, 0.9], [0.1, 0.4]].map(([x, y]) => ({ x, y }))
    const patches = bagMesh(outline, 1000, 2000, 100, 240)
    const pairs = patches.flatMap(({ from, to }) => from.map((p, i) => [p, to[i]] as const))
    const landing = (x: number, y: number) =>
      pairs.find(([p]) => Math.abs(p.x - x) < 1e-6 && Math.abs(p.y - y) < 1e-6)?.[1]
    const split = ((800 - 200) / (1800 - 200)) * 240
    expect(landing(200, 200)).toEqual({ x: 0, y: 0 })
    expect(landing(800, 200)).toEqual({ x: 100, y: 0 })
    expect(landing(900, 800)).toEqual({ x: 100, y: split })
    expect(landing(900, 1800)).toEqual({ x: 100, y: 240 })
    expect(landing(100, 1800)).toEqual({ x: 0, y: 240 })
    expect(landing(100, 800)).toEqual({ x: 0, y: split })

    const { from, to } = patches[0]
    const [a, b, c, d, e, f] = affine(from, to)!
    from.forEach(({ x, y }, i) => {
      expect(a * x + c * y + e).toBeCloseTo(to[i].x)
      expect(b * x + d * y + f).toBeCloseTo(to[i].y)
    })
  })

  it('lets each triangle replace what it overlaps, so see-through pixels do not add up', () => {
    const calls: string[] = []
    const ctx = new Proxy({}, {
      get: (_, name: string) => () => void calls.push(name),
      set: (_, name: string, value) => (calls.push(`${name}=${value}`), true),
    }) as CanvasRenderingContext2D
    straighten(ctx, { naturalWidth: 1000, naturalHeight: 2000 } as HTMLImageElement, DEFAULT_OUTLINE, 100, 240)
    const draws = calls.join(' ').split('save ').slice(1)
    expect(draws.length).toBeGreaterThan(100)
    for (const draw of draws) {
      expect(draw).toMatch(/clip globalCompositeOperation=copy setTransform drawImage restore/)
    }
  })

  it('darkens the rolled strip to 65% of its light, without laying a tint over it', async () => {
    const rules = await cssRules('../../components/CoffeeBag.css')
    expect(declared(rules, '.coffee-bag__roll canvas')).toContain('filter: brightness(0.65)')
    expect(declared(rules, '.coffee-bag__roll::after')).not.toContain('background')
  })

  it('skips a triangle with no area instead of drawing nonsense', () => {
    const flat = { x: 1, y: 1 }
    expect(affine([flat, flat, flat], [flat, flat, flat])).toBeNull()
  })
})

describe('photoOutline keyboard', () => {
  it('moves one point with each arrow, further with Shift', () => {
    const start = DEFAULT_OUTLINE[0]
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'ArrowRight', false)![0]).toEqual({ x: start.x + STEP, y: start.y })
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'ArrowLeft', true)![0].x).toBeCloseTo(start.x - BIG_STEP)
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'ArrowUp', false)![0].y).toBeCloseTo(start.y - STEP)
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'ArrowDown', false)![0].y).toBeCloseTo(start.y + STEP)
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'ArrowDown', false)!.slice(1)).toEqual(DEFAULT_OUTLINE.slice(1))
    expect(moveByKey(DEFAULT_OUTLINE, 0, 'Tab', false)).toBeNull()
  })

  it('stops at the edge of the photo', () => {
    const corner = placePoint(DEFAULT_OUTLINE, 3, { x: 1.4, y: -0.2 })
    expect(corner[3]).toEqual({ x: 1, y: 0 })
    expect(moveByKey(corner, 3, 'ArrowRight', true)![3]).toEqual({ x: 1, y: 0 })
  })

  it('moves a point of the editor from the keyboard and saves the six points', async () => {
    const document = installFakeDom()
    const { createRoot } = await import('react-dom/client')
    const sent: unknown[] = []
    let answer = () => {}
    vi.stubGlobal('fetch', (_: unknown, init: RequestInit) => {
      const body = JSON.parse(String(init.body))
      sent.push(body)
      return new Promise((resolve) => {
        answer = () => resolve(new Response(JSON.stringify({ ...photo, ...body }), { headers: { 'Content-Type': 'application/json' } }))
      })
    })
    const notify = vi.fn()
    const close = vi.fn()
    const client = new QueryClient()
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host as unknown as Element)
    const photo = { id: 7, coffee_id: 1, outline: null, file_url: '/api/v1/photos/7/file' } as Photo
    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <ToastContext.Provider value={{ notify }}>
            <OutlineEditor photo={photo} coffeeName="Misty Valley" purchasedMg={340_000} family="berry" onClose={close} />
          </ToastContext.Provider>
        </QueryClientProvider>,
      )
    })
    const points = () => host.all('button').filter((b) => b.getAttribute('class') === 'outline-editor__point')
    expect(points().map((b) => b.getAttribute('aria-label')!.split(',')[0])).toEqual([
      'Top left corner', 'Top right corner', 'Right side', 'Bottom right corner', 'Bottom left corner', 'Left side',
    ])
    const preventDefault = vi.fn()
    await act(async () => props(points()[0]).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault }))
    expect(preventDefault).toHaveBeenCalled()
    expect(points()[0].getAttribute('aria-label')).toBe('Top left corner, 32.5% across, 8% down')

    const save = host.all('button').find((b) => b.textContent === 'Save the outline')!
    await act(async () => props(save).onClick())
    expect(sent).toEqual([{ outline: [{ x: 0.325, y: 0.08 }, ...DEFAULT_OUTLINE.slice(1)] }])
    // The save has no answer yet: nothing moves, so nothing is lost when it arrives.
    await act(async () => props(points()[0]).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault }))
    expect(points()[0].getAttribute('aria-label')).toBe('Top left corner, 32.5% across, 8% down')
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)))
    expect(points().map((b) => b.hasAttribute('disabled'))).toEqual(Array(6).fill(true))
    expect(notify).not.toHaveBeenCalled()

    await act(async () => answer())
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)))
    expect(sent).toHaveLength(1)
    expect(client.getQueryData(['photo', 7])).toMatchObject(sent[0] as object)
    expect(notify).toHaveBeenCalledWith('Outline saved')
    expect(close).toHaveBeenCalled()
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  it('does not close the editor that has taken its place when a late save answers', async () => {
    let answer = () => {}
    const { host, root } = await mount(photoDom())
    vi.stubGlobal('fetch', () => new Promise((resolve) => {
      answer = () => resolve(new Response(JSON.stringify({ id: 7, coffee_id: 1 }), { headers: { 'Content-Type': 'application/json' } }))
    }))
    const close = vi.fn()
    const notify = vi.fn()
    const client = new QueryClient()
    const show = (id: number) => act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify }}>
          <OutlineEditor key={id} photo={{ id, coffee_id: 1, outline: null, file_url: `/p/${id}` } as Photo}
            coffeeName="Misty Valley" purchasedMg={340_000} family="berry" onClose={close} />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await show(7)
    await act(async () => props(byText(host, 'button', 'Save the outline')!).onClick())
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)))
    await show(8)
    await act(async () => answer())
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)))
    expect(notify).toHaveBeenCalledWith('Outline removed. The drawn bag is back on the shelf.')
    expect(close).not.toHaveBeenCalled()
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  it('follows the stored outline until a point is moved, then keeps the move', async () => {
    const { host, root } = await mount(photoDom())
    const client = new QueryClient()
    const stored = (x: number) => placePoint(DEFAULT_OUTLINE, 0, { x, y: 0.1 })
    const show = (x: number) => act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify() {} }}>
          <OutlineEditor photo={{ id: 7, coffee_id: 1, outline: stored(x), file_url: '/p/7' } as Photo}
            coffeeName="Misty Valley" purchasedMg={340_000} family="berry" onClose={() => {}} />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    const point = () => byClass(host, 'button', 'outline-editor__point')[0]
    await show(0.1)
    await show(0.2)
    expect(point().getAttribute('aria-label')).toBe('Top left corner, 20% across, 10% down')
    await act(async () => props(point()).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault() {} }))
    await show(0.3)
    expect(point().getAttribute('aria-label')).toBe('Top left corner, 22.5% across, 10% down')
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  it('warns when the outlined bag has too few pixels to look sharp', async () => {
    const { host, root, fetch } = await editor(DEFAULT_OUTLINE)
    const loaded = (naturalWidth: number) => act(async () =>
      props(host.all('img')[0]).onLoad({ currentTarget: { naturalWidth } }))
    // The default outline spans 46% of the photo; a 340 g bag is 150 px wide on the coffee page.
    await loaded(337)
    expect(host.textContent).toContain('This bag is only 155 pixels wide in the photo')
    await loaded(3000)
    expect(host.textContent).not.toContain('pixels wide')
    await loaded(337)
    await act(async () => props(byText(host, 'button', 'Save the outline')!).onClick())
    expect(fetch).toHaveBeenCalled() // a warning, not a refusal
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  async function editor(outline: typeof DEFAULT_OUTLINE) {
    const document = photoDom()
    const fetch = vi.fn(() => new Promise(() => {}))
    vi.stubGlobal('fetch', fetch)
    const { host, root } = await mount(document)
    const photo = { id: 7, coffee_id: 1, outline, file_url: '/api/v1/photos/7/file' } as Photo
    await act(async () => root.render(
      <QueryClientProvider client={new QueryClient()}>
        <ToastContext.Provider value={{ notify() {} }}>
          <OutlineEditor photo={photo} coffeeName="Misty Valley" purchasedMg={340_000} family="berry" onClose={() => {}} />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    return { host, root, fetch, points: () => byClass(host, 'button', 'outline-editor__point') }
  }

  it.each([
    ['six coincident points', DEFAULT_OUTLINE.map(() => ({ x: 0.5, y: 0.5 }))],
    ['points on one line', DEFAULT_OUTLINE.map((_, i) => ({ x: i / 6, y: i / 6 }))],
    ['crossed points', [1, 0, 2, 3, 4, 5].map((i) => DEFAULT_OUTLINE[i])],
  ])('refuses to save %s and says why', async (_, outline) => {
    const { host, root, fetch } = await editor(outline)
    await act(async () => props(byText(host, 'button', 'Save the outline')!).onClick())
    expect(fetch).not.toHaveBeenCalled()
    expect(byClass(host, 'p', 'field__error')[0].textContent).toContain('These points don’t outline a bag')
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })

  it('takes the nearest point when a tap lands on a neighbour’s touch area', async () => {
    const close = placePoint(DEFAULT_OUTLINE, 1, { x: 0.36, y: 0.08 })
    const { host, root, points } = await editor(close)
    const focused = vi.fn()
    Object.assign(byClass(host, 'div', 'outline-editor__frame')[0], {
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 200 }),
      querySelectorAll: () => points().map((point, i) => Object.assign(point, { focus: () => focused(i) })),
    })
    let captured = false
    const target = { setPointerCapture: () => { captured = true }, hasPointerCapture: () => captured }
    const at = (clientX: number, clientY: number) => ({ clientX, clientY, pointerId: 1, currentTarget: target, preventDefault() {} })
    // The press lands on point 1's touch area, but on point 0's marker.
    await act(async () => props(points()[1]).onPointerDown(at(61, 16)))
    expect(focused).toHaveBeenLastCalledWith(0)
    await act(async () => props(points()[1]).onPointerMove(at(40, 40)))
    expect(points()[0].getAttribute('aria-label')).toBe('Top left corner, 20% across, 20% down')
    expect(points()[1].getAttribute('aria-label')).toBe('Top right corner, 36% across, 8% down')
    // A second finger lands while the first still holds its point: it takes nothing over.
    let other = false
    const second = { setPointerCapture: () => { other = true }, hasPointerCapture: () => other }
    await act(async () => props(points()[3]).onPointerDown({ ...at(146, 184), pointerId: 2, currentTarget: second }))
    await act(async () => props(points()[3]).onPointerMove({ ...at(180, 180), pointerId: 2, currentTarget: second }))
    await act(async () => props(points()[1]).onPointerMove(at(50, 50)))
    expect(points()[0].getAttribute('aria-label')).toBe('Top left corner, 25% across, 25% down')
    expect(points()[3].getAttribute('aria-label')).toBe('Bottom right corner, 73% across, 92% down')
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
  })
})

describe('photoOutline fallback', () => {
  const bagProps = { width: 106, fullHeight: 255, height: 130, family: 'berry', opened: true, number: '12' } as const

  /** Mounts a photo bag whose image either loads or fails, running the effect that loads it. */
  async function mounted(outline: typeof DEFAULT_OUTLINE, loads: boolean) {
    const { host, root } = await mount(photoDom(loads))
    await act(async () => root.render(<CoffeeBag {...bagProps} photo={{ src: '/photo', outline }} />))
    const classes = host.all('span').map((span) => span.getAttribute('class')).join(' ')
    await act(async () => root.unmount())
    vi.unstubAllGlobals()
    return classes
  }

  it('stands the photo on the shelf once it has loaded', async () => {
    expect(await mounted(DEFAULT_OUTLINE, true)).toContain('coffee-bag__body--photo')
  })

  it.each([
    ['the image fails', DEFAULT_OUTLINE, false],
    ['the outline has collapsed', DEFAULT_OUTLINE.map(() => ({ x: 0.5, y: 0.5 })), true],
  ])('keeps the drawn bag when %s', async (_, outline, loads) => {
    const classes = await mounted(outline, loads)
    expect(classes).toContain('coffee-bag__body--opened')
    expect(classes).not.toContain('coffee-bag__body--photo')
  })

  it('shows the drawn bag while a photo has not loaded', () => {
    const bag = { width: 106, fullHeight: 255, height: 130, family: 'berry', opened: true, number: '12' } as const
    const drawn = renderToStaticMarkup(<CoffeeBag {...bag} />)
    const loading = renderToStaticMarkup(<CoffeeBag {...bag} photo={{ src: '/x', outline: DEFAULT_OUTLINE }} />)
    expect(loading).toBe(drawn)
    expect(drawn).toContain('coffee-bag__number')
  })
})
