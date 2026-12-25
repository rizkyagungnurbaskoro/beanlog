import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { uploadFile } from '../../api/client'
import type { Photo } from '../../api/types'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { byClass, byText, mount, photoDom, settle, type FakeCanvas } from './photoDom.testutil'
import { PhotoManager, PhotoUploader } from './PhotoManager'
import { DEFAULT_OUTLINE } from './photoOutline'
import { cachePhoto } from './useBagPicture'

class FakeXhr {
  static last: FakeXhr
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {}
  onabort?: () => void
  sent = false
  aborted = false
  constructor() { FakeXhr.last = this }
  open() {}
  setRequestHeader() {}
  send() { this.sent = true }
  abort() {
    this.aborted = true
    this.onabort?.()
  }
  status = 0
  responseText = ''
  onload?: () => void
  answer(status: number, body: unknown) {
    this.status = status
    this.responseText = JSON.stringify(body)
    this.onload!()
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('photoOutline upload', () => {
  const file = new Blob(['x'], { type: 'image/png' })

  it('can be stopped while it is being sent, and is not sent once stopped', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const stop = new AbortController()
    const upload = uploadFile('/photos', file, undefined, stop.signal)
    expect(FakeXhr.last.sent).toBe(true)
    stop.abort()
    await expect(upload).rejects.toMatchObject({ name: 'AbortError' })
    await expect(uploadFile('/photos', file, undefined, AbortSignal.abort())).rejects.toMatchObject({ name: 'AbortError' })
    expect(FakeXhr.last.sent).toBe(false)
  })

  it('stops at once while a lost session is being recovered, without sending again', async () => {
    let made = 0
    vi.stubGlobal('XMLHttpRequest', class extends FakeXhr {
      constructor() {
        super()
        made++
      }
    })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {}, removeItem() {} })
    let answerRefresh = () => {}
    const refresh = vi.fn(() => new Promise((resolve) => { // no answer until the test is over
      answerRefresh = () => resolve(new Response('{}', { status: 500 }))
    }))
    vi.stubGlobal('fetch', refresh)
    const stop = new AbortController()
    const upload = uploadFile('/api/v1/coffees/1/photos', file, undefined, stop.signal)
    FakeXhr.last.answer(401, { code: 'access_expired', detail: 'Expired' })
    await vi.waitFor(() => expect(refresh).toHaveBeenCalled())
    stop.abort()
    await expect(upload).rejects.toMatchObject({ name: 'AbortError' })
    expect(made).toBe(1)
    answerRefresh() // the session module shares one attempt: leave none pending
  })

  async function uploader(document: ReturnType<typeof photoDom>, another = false) {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const notify = vi.fn()
    const uploaded = vi.fn()
    const client = new QueryClient()
    const { host, root } = await mount(document)
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify }}>
          <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another={another} onUploaded={uploaded} />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    const button = (name: string) => byText(host, 'button', name)!
    const press = async (name: string) => {
      await act(async () => props(button(name)).onClick())
      await settle()
    }
    const choose = (photo: File) => act(async () => props(host.all('input')[0]).onChange({ target: { files: [photo] } }))
    const sending = async (share: number) => {
      await act(async () => FakeXhr.last.upload.onprogress!({ lengthComputable: true, loaded: share, total: 100 }))
      await settle()
    }
    const bagHeightNow = () => Number.parseInt(String(byClass(host, 'span', 'coffee-bag__body')[0].style.height), 10)
    return { host, root, client, notify, uploaded, button, press, choose, sending, bagHeightNow }
  }
  const photo = () => new File([new Uint8Array(5 * 1024 * 1024)], 'misty-valley.jpg', { type: 'image/jpeg' })

  it('fills the bag as the upload progresses and stops from the Stop upload control', async () => {
    const { host, root, notify, uploaded, button, press, choose, sending, bagHeightNow } = await uploader(photoDom())
    await press('Add a photo of the bag')
    expect(host.textContent).toContain('Drop a photo here')
    expect(host.textContent).toContain('The drawn bag stays until your photo is ready')
    expect(button('Keep the drawn bag')).toBeDefined()
    const full = bagHeightNow()

    await choose(photo())
    FakeXhr.last = undefined as unknown as FakeXhr
    await press('Fit the outline')
    expect(host.textContent).toContain('Fit the outline to your bag')
    expect(FakeXhr.last).toBeUndefined() // nothing is sent until the bag is chosen
    await press('Use this bag')
    expect(host.textContent).toContain('Adding your photo')
    const empty = bagHeightNow()
    await sending(62)
    expect(host.textContent).toContain('62%')
    expect(host.textContent).toContain('3.1 MB of 5.0 MB sent')
    // The lower 62% of the straightened bag, never scaled, against the full-height shape.
    expect(empty).toBe(0)
    expect(bagHeightNow()).toBe(Math.round(full * 0.62))
    const [rising] = host.all('figure')[0].all('canvas')
    expect(rising.style.height).toBe(`${full}px`)
    expect(host.all('figure')[0].all('img')).toHaveLength(0)
    expect(byClass(host, 'span', 'coffee-bag__ghost')).toHaveLength(1)

    await press('Stop the upload')
    expect(FakeXhr.last.aborted).toBe(true)
    expect(notify).toHaveBeenCalledWith('Upload stopped')
    expect(uploaded).not.toHaveBeenCalled()
    expect(host.textContent).toContain('misty-valley.jpg')
    expect(button('Upload photo')).toBeDefined()
    expect(button('Adjust the outline')).toBeDefined()
    await act(async () => root.unmount())
  })

  it('starts a retry from nothing, not from where the failed attempt stopped', async () => {
    const { host, root, press, choose, sending, bagHeightNow } = await uploader(photoDom(), true)
    await press('Add another photo')
    await choose(photo())
    await press('Upload photo')
    await sending(62)
    await act(async () => FakeXhr.last.answer(500, { code: 'internal', detail: 'Failed' }))
    await settle()
    await press('Try the upload again')
    expect(host.textContent).toContain('0%')
    expect(host.textContent).not.toContain('62%')
    expect(bagHeightNow()).toBe(0)
    await act(async () => root.unmount())
  })

  it('fills the preview from the outlined bag of a three-bag photo, then saves those points', async () => {
    const [imageWidth, imageHeight] = [3000, 1000]
    const fetch = vi.fn(async (_: unknown, init: RequestInit) => new Response(
      JSON.stringify({ id: 7, coffee_id: 1, ...JSON.parse(String(init.body)) }),
      { headers: { 'Content-Type': 'application/json' } },
    ))
    vi.stubGlobal('fetch', fetch)
    const { host, root, client, uploaded, press, choose, sending } = await uploader(photoDom(true, [imageWidth, imageHeight]))
    await press('Add a photo of the bag')
    await choose(photo())
    await press('Fit the outline')
    // Carry the outline from the middle of the photo to the right-hand bag, by keyboard.
    for (let index = 0; index < 6; index++) {
      for (let step = 0; step < 10; step++) {
        const point = byClass(host, 'button', 'outline-editor__point')[index]
        await act(async () => props(point).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault() {} }))
      }
    }
    await press('Use this bag')
    await sending(62)

    const [rising] = host.all('figure')[0].all('canvas') as FakeCanvas[]
    const picture = rising.calls.findLast(([name]) => name === 'drawImage')![1] as unknown as FakeCanvas
    // Where in the photo each corner of each drawn triangle came from.
    let clip: number[][] = []
    const sources: number[] = []
    for (const [name, ...args] of picture.calls) {
      if (name === 'beginPath') clip = []
      if (name === 'lineTo') clip.push(args as number[])
      if (name === 'setTransform') {
        const [a, b, c, d, e, f] = args as number[]
        for (const [x, y] of clip) sources.push((d * (x - e) - c * (y - f)) / (a * d - b * c))
      }
    }
    // Points at 52% to 98% across: the right-hand third, with a hair of seam overlap.
    expect(Math.min(...sources)).toBeGreaterThan(0.52 * imageWidth - 40)
    expect(Math.max(...sources)).toBeLessThan(0.98 * imageWidth + 40)
    expect(Math.max(...sources)).toBeGreaterThan(0.95 * imageWidth)

    await act(async () => FakeXhr.last.answer(201, { id: 7, coffee_id: 1, is_primary: true, outline: null }))
    await settle()
    const sent = JSON.parse(String(fetch.mock.calls[0][1].body)).outline
    expect(sent[0]).toEqual({ x: 0.55, y: 0.08 })
    expect(client.getQueryData(['photo', 7])).toMatchObject({ outline: sent })
    expect(uploaded).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }), null)
    await act(async () => root.unmount())
  })

  it('hands on the fitted points when the photo arrives and its outline does not', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500, headers: { 'Content-Type': 'application/json' } })))
    const { root, notify, uploaded, press, choose } = await uploader(photoDom())
    await press('Add a photo of the bag')
    await choose(photo())
    await press('Fit the outline')
    await press('Use this bag')
    await act(async () => FakeXhr.last.answer(201, { id: 7, coffee_id: 1, is_primary: true, outline: null }))
    await settle()
    expect(notify).toHaveBeenCalledWith('Photo added, but its outline was not saved. Save it again below.', 'error')
    expect(uploaded).toHaveBeenCalledWith(expect.objectContaining({ id: 7 }), DEFAULT_OUTLINE)
    await act(async () => root.unmount())
  })

  it('keeps the outline editor, its unsaved moves and a chosen file when a list refresh fails', async () => {
    let fail = false
    const stored = { id: 7, coffee_id: 1, outline: null, file_url: '/p/7', kind: 'package', is_primary: true }
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(fail ? {} : { items: [stored] }), {
      status: fail ? 500 : 200, headers: { 'Content-Type': 'application/json' },
    })))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { host, root } = await mount(photoDom())
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify() {} }}>
          <PhotoManager coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await settle()
    await act(async () => props(byText(host, 'button', 'Fit the outline')!).onClick())
    const point = () => byClass(host, 'button', 'outline-editor__point')[0]
    await act(async () => props(point()).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault() {} }))
    await act(async () => props(byText(host, 'button', 'Add another photo')!).onClick())
    await act(async () => props(host.all('input')[0]).onChange({ target: { files: [photo()] } }))

    fail = true
    await act(async () => client.refetchQueries({ queryKey: ['photos', 1] }))
    await settle()
    expect(host.textContent).toContain('Photos could not be refreshed')
    expect(point().getAttribute('aria-label')).toBe('Top left corner, 32.5% across, 8% down')
    expect(host.textContent).toContain('misty-valley.jpg')
    await act(async () => root.unmount())
  })

  it('writes a saved outline over reads already on their way, in both caches', async () => {
    const client = new QueryClient()
    const old = { id: 7, coffee_id: 1, outline: null } as Photo
    const saved = { ...old, outline: DEFAULT_OUTLINE }
    client.setQueryData(['photos', 1], { items: [old] })
    let late = () => {}
    const reading = client.fetchQuery({
      queryKey: ['photo', 7], queryFn: () => new Promise<Photo>((resolve) => { late = () => resolve(old) }),
    }).catch(() => {})
    await cachePhoto(client, saved)
    late()
    await reading
    expect(client.getQueryData(['photo', 7])).toEqual(saved)
    expect(client.getQueryData(['photos', 1])).toEqual({ items: [saved] })
  })

  it('fails at once while offline, so a stopped or failed upload never starts later', async () => {
    onlineManager.setOnline(false)
    try {
      const { root, press, choose } = await uploader(photoDom(), true)
      await press('Add another photo')
      await choose(photo())
      FakeXhr.last = undefined as unknown as FakeXhr
      await press('Upload photo')
      // Handed to the browser at once (which fails it offline), not held back by the query layer.
      expect(FakeXhr.last.sent).toBe(true)
      await press('Stop the upload')
      expect(FakeXhr.last.aborted).toBe(true)
      FakeXhr.last = undefined as unknown as FakeXhr
      await act(async () => onlineManager.setOnline(true))
      await settle()
      expect(FakeXhr.last).toBeUndefined()
      await act(async () => root.unmount())
    } finally {
      onlineManager.setOnline(true)
    }
  })

  it('shows an empty shape and zero bytes before anything is sent', async () => {
    const { host, root, press, choose, sending } = await uploader(photoDom(), true)
    await press('Add another photo')
    await choose(photo())
    await press('Upload photo')
    const bag = () => host.all('figure')[0]
    expect(host.textContent).toContain('0 KB of 5.0 MB sent')
    expect(byClass(bag(), 'span', 'coffee-bag__tie')).toHaveLength(0)
    expect(byClass(bag(), 'span', 'coffee-bag__number')).toHaveLength(0)
    await sending(50)
    expect(byClass(bag(), 'span', 'coffee-bag__tie')).toHaveLength(1)
    expect(byClass(bag(), 'span', 'coffee-bag__skin')).toHaveLength(1)
    await act(async () => root.unmount())
  })

  it('moves the keyboard focus to the chooser when it opens and after Stop', async () => {
    const document = photoDom()
    const focus = vi.spyOn(Object.getPrototypeOf(document.createElement('h3')) as { focus(): void }, 'focus')
    const focused = () => (focus.mock.contexts.at(-1) as FakeElement | undefined)?.textContent
    const { root, press, choose } = await uploader(document, true)
    await press('Add another photo')
    expect(focused()).toBe('Add another photo')
    await choose(photo())
    await press('Upload photo')
    focus.mockClear()
    await press('Stop the upload')
    expect(focused()).toBe('Add another photo')
    await act(async () => root.unmount())
    focus.mockRestore()
  })

  it('reports no progress for a request sent again after the session is recovered', async () => {
    let made = 0
    vi.stubGlobal('XMLHttpRequest', class extends FakeXhr {
      constructor() {
        super()
        made++
      }
    })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {}, removeItem() {} })
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { headers: { 'Content-Type': 'application/json' } })))
    const progress: number[] = []
    void uploadFile('/api/v1/coffees/1/photos', file, (share) => progress.push(share))
    FakeXhr.last.upload.onprogress!({ lengthComputable: true, loaded: 62, total: 100 })
    FakeXhr.last.answer(401, { code: 'access_expired', detail: 'Expired' })
    await vi.waitFor(() => expect(made).toBe(2))
    expect(progress).toEqual([0.62, 0])
  })

  it('opens the editor with the fitted points even when the list cannot catch up', async () => {
    let fail = false
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    vi.stubGlobal('fetch', vi.fn(async (_: unknown, init?: RequestInit) => new Response(
      JSON.stringify(fail || init?.method === 'PATCH' ? {} : { items: [] }),
      { status: fail || init?.method === 'PATCH' ? 500 : 200, headers: { 'Content-Type': 'application/json' } },
    )))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { host, root } = await mount(photoDom())
    await act(async () => root.render(
      <QueryClientProvider client={client}>
        <ToastContext.Provider value={{ notify() {} }}>
          <PhotoManager coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    const press = async (name: string) => {
      await act(async () => props(byText(host, 'button', name)!).onClick())
      await settle()
    }
    await settle()
    await press('Add a photo of the bag')
    await act(async () => props(host.all('input')[0]).onChange({ target: { files: [photo()] } }))
    await press('Fit the outline')
    await press('Use this bag')
    fail = true
    await act(async () => FakeXhr.last.answer(201, { id: 7, coffee_id: 1, is_primary: true, outline: null, file_url: '/p/7' }))
    await settle()
    expect(host.textContent).toContain('Photos could not be refreshed')
    expect(byClass(host, 'button', 'outline-editor__point')).toHaveLength(6)
    await act(async () => root.unmount())
  })

  it('gives the choose and upload buttons the 44 px height', async () => {
    const rules = await cssRules('../photos/photos.css')
    expect(declared(rules, '.uploader .btn')).toContain('min-height: var(--tap)')
    expect(declared(rules, '.uploader .select')).toContain('min-height: var(--tap)')
    expect(declared(rules, '.uploader__start .btn')).toContain('min-height: var(--tap)')
  })
})
