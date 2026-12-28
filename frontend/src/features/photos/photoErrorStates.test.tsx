import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Photo } from '../../api/types'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { DEFAULT_OUTLINE } from './photoOutline'
import { PhotoUploader } from './PhotoManager'
import { holdUpload } from './pendingUpload'
import type { ProblemKind } from './problemCopy'

const jpegBytes = () => new Uint8Array([0xff, 0xd8, 0xff, 0xe0])
const jpeg = (name = 'bag-front.jpg') => new File([jpegBytes()], name, { type: 'image/jpeg' })
const invalid = (code: string): [number, unknown] => [422, { code: 'validation_error', detail: 'Validation failed', errors: [{ code }] }]
const CASES: {
  kind: ProblemKind
  file: File
  answer?: [number, unknown]
  imageSize?: [number, number]
  headline: string
  fix: string
  note?: string
  buttons: string[]
  pictureText?: string
}[] = [
  {
    kind: 'format', file: new File([new Uint8Array([1])], 'IMG_4021.HEIC', { type: 'image/heic' }),
    headline: "BeanLog can't open HEIC yet",
    fix: 'Save the photo as JPEG and choose it again; on an iPhone, Settings, Camera, Formats, Most Compatible makes new photos JPEG.',
    note: 'IMG_4021.HEIC was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'], pictureText: 'HEIC',
  },
  {
    kind: 'size', file: new File([new Uint8Array(14.2 * 1024 * 1024)], 'bag-front.png', { type: 'image/png' }),
    headline: 'This photo is over 10 MB',
    fix: 'It is 14.2 MB, so export a smaller copy, or take a screenshot of it and use that.',
    note: 'bag-front.png was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'], pictureText: '14.2 MB',
  },
  {
    kind: 'damaged', file: new File([], 'bag-front.jpg', { type: 'image/jpeg' }),
    headline: 'This photo is damaged',
    fix: 'The file is empty or cut short, so open it on this device to finish downloading it, then choose it again.',
    note: 'bag-front.jpg was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'],
  },
  {
    kind: 'dimensions', file: jpeg('shelf-panorama.jpg'), answer: invalid('dimensions_out_of_range'), imageSize: [26400, 1000],
    headline: 'This photo is too wide',
    fix: 'Crop or resize it to 20,000 pixels or less on each side, then choose it again.',
    note: 'shelf-panorama.jpg was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'], pictureText: '26,400 px',
  },
  {
    kind: 'mismatch', file: new File([jpegBytes()], 'bag-front.png', { type: 'image/png' }), answer: invalid('extension_mismatch'),
    headline: 'The name says PNG, the photo is a JPEG',
    fix: 'Rename the file so it ends in .jpg, or export it again, then choose it once more.',
    note: 'bag-front.png was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'], pictureText: '.png',
  },
  {
    kind: 'name', file: jpeg('bag\\front.jpg'), answer: invalid('suspicious_filename'),
    headline: "This file name won't work",
    fix: 'Rename it with only letters, numbers and dashes, then choose it again.',
    note: 'bag\\front.jpg was not added.', buttons: ['Choose another photo', 'Keep the drawn bag'], pictureText: 'bag\\front.jpg',
  },
  {
    kind: 'duplicate', file: jpeg(), answer: [409, { code: 'photo_duplicate', detail: 'Already added' }],
    headline: 'You already added this photo',
    fix: 'It is saved with this coffee, so put that one on the shelf or choose a different photo.',
    buttons: ['Put it on the shelf', 'Choose another photo'],
  },
  {
    kind: 'limit', file: jpeg(), answer: [409, { code: 'photo_limit_reached', detail: 'Full' }],
    headline: 'This coffee has ten photos',
    fix: "Delete one you don't need, then add the new one.",
    note: 'bag-front.jpg was not added.', buttons: ['Pick one to delete', 'Keep all ten'],
  },
  {
    kind: 'network', file: jpeg(), answer: [0, null],
    headline: 'The upload stopped at 62%',
    fix: 'BeanLog lost the connection, so check it and try again; your photo is still here.',
    note: 'The photo is not saved yet.', buttons: ['Try again', 'Choose another photo'],
  },
  {
    kind: 'busy', file: jpeg(), answer: [503, { code: 'database_busy', detail: 'Busy' }],
    headline: 'BeanLog is busy',
    fix: 'Wait a few seconds, then try again; your photo is kept.',
    note: 'The photo is not saved yet.', buttons: ['Try again', 'Keep the drawn bag'],
  },
]

let answers: [number, unknown][] = []
let requestBodies: unknown[] = []
let sent = 0
const stored = {
  id: 7,
  coffee_id: 1,
  original_filename: 'bag.png',
  is_primary: false,
  outline: null,
  file_url: '/p/7',
  kind: 'package',
} as Photo

class Xhr {
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {}
  status = 0
  responseText = ''
  onload?: () => void
  onerror?: () => void
  open() {}
  setRequestHeader() {}
  abort() {}
  send(requestBody?: unknown) {
    requestBodies.push(requestBody)
    const [status, body] = answers[sent++]
    queueMicrotask(() => {
      this.upload.onprogress?.({ lengthComputable: true, loaded: 62, total: 100 })
      if (!status) return this.onerror?.()
      this.status = status
      this.responseText = JSON.stringify(body)
      this.onload?.()
    })
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  holdUpload(null)
  answers = []
  requestBodies = []
  sent = 0
})

async function uploader({ phone = false, another = true, imageSize = [1000, 2000] }: {
  phone?: boolean
  another?: boolean
  imageSize?: [number, number]
} = {}) {
  const document = photoDom(true, imageSize)
  Object.assign(window, {
    matchMedia: () => ({ matches: phone, addEventListener() {}, removeEventListener() {} }),
  })
  const notify = vi.fn()
  const uploaded = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const { host, root } = await mount(document)
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <ToastContext.Provider value={{ notify }}>
        <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another={another} onUploaded={uploaded} />
      </ToastContext.Provider>
    </QueryClientProvider>,
  ))
  await settle()
  const press = async (name: string) => {
    const button = byText(host, 'button', name)
    expect(button, name).toBeDefined()
    await act(async () => props(button!).onClick())
    await settle()
  }
  const choose = (file: File) => act(async () => props(host.all('input')[0]).onChange({ target: { files: [file], value: '' } }))
  const done = async () => act(async () => root.unmount())
  return { host, press, choose, done, uploaded }
}

describe('photoErrorStates pictures', () => {
  it.each(CASES)('$kind has its own uploader picture beside the unchanged remedy', async (testCase) => {
    const { kind, file, answer, imageSize, headline, fix, note, buttons, pictureText } = testCase
    answers = answer ? [answer] : []
    vi.stubGlobal('XMLHttpRequest', Xhr)
    const view = await uploader({ imageSize, phone: kind === 'network' })
    await view.press('Add another photo')
    await view.choose(file)
    if (answer) await view.press('Upload photo')

    const figure = view.host.all('figure')[0]
    const picture = byClass(figure, 'span', `photo-problem-picture--${kind}`)[0]
    expect(figure.getAttribute('data-photo-problem')).toBe(kind)
    expect(picture, 'the production uploader picture').toBeDefined()
    expect(picture.getAttribute('data-photo-picture')).toBe(kind)
    if (pictureText) expect(picture.textContent).toContain(pictureText)
    const panel = byClass(view.host, 'div', 'photo-problem')[0]
    expect(panel.textContent).toContain(headline)
    expect(panel.textContent).toContain(fix)
    if (note) expect(panel.textContent).toContain(note)
    expect(panel.all('button').map((button) => button.textContent)).toEqual(buttons)
    expect(byClass(view.host, 'img', 'uploader__preview')).toHaveLength(0)
    expect(sent).toBe(answer ? 1 : 0)

    if (kind === 'damaged') expect(byClass(picture, 'span', 'photo-problem-picture__damaged-ghost')).toHaveLength(1)
    if (kind === 'limit') expect(picture.all('img')).toHaveLength(10)
    if (kind === 'network' || kind === 'busy') expect(byClass(picture, 'img', 'photo-problem-picture__raw-photo')).toHaveLength(1)
    if (kind === 'duplicate') {
      expect(byClass(picture, 'img', 'photo-problem-picture__raw-photo')).toHaveLength(1)
      const ghost = byClass(picture, 'span', 'coffee-bag__ghost')[0]
      const body = byClass(picture, 'span', 'coffee-bag__body')[0]
      expect(Number.parseFloat(String(ghost.style.left))).toBeGreaterThan(0)
      expect(Number.parseFloat(String(body.style.width))).toBeLessThan(Number.parseFloat(String(picture.style.width)))
    }
    await view.done()
  })
})

describe('photoErrorStates retained upload and phone actions', () => {
  it('keeps the partial photo, held file and fitted outline after an interrupted upload', async () => {
    answers = [[0, null], [201, stored]]
    const retainedOutline = [{ x: 0.325, y: 0.08 }, ...DEFAULT_OUTLINE.slice(1)]
    vi.stubGlobal('XMLHttpRequest', Xhr)
    const fetch = vi.fn(async (_: unknown, init?: RequestInit) => new Response(
      JSON.stringify(init?.method === 'PATCH' ? { ...stored, outline: retainedOutline } : stored),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    ))
    vi.stubGlobal('fetch', fetch)
    const view = await uploader({ another: false, phone: true })
    await view.press('Add a photo of the bag')
    const file = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'bag.png', { type: 'image/png' })
    await view.choose(file)
    await view.press('Fit the outline')
    const handle = byClass(view.host, 'button', 'outline-editor__point')[0]
    await act(async () => props(handle).onKeyDown({ key: 'ArrowRight', shiftKey: true, preventDefault() {} }))
    await view.press('Use this bag')

    expect(view.host.textContent).toContain('The upload stopped at 62%')
    expect(view.host.textContent).toContain('bag.png')
    const figure = view.host.all('figure')[0]
    expect(figure.getAttribute('data-photo-problem')).toBe('network')
    expect(byClass(figure, 'span', 'coffee-bag__ghost')).toHaveLength(1)
    expect(byClass(view.host, 'img', 'uploader__preview')).toHaveLength(0)
    const canvas = figure.all('canvas')[0]
    expect(canvas).toBeDefined()
    const fullHeight = Number.parseFloat(String(canvas.style.height))
    const body = byClass(figure, 'span', 'coffee-bag__body')[0]
    expect(Number.parseFloat(String(body.style.height))).toBe(Math.round(fullHeight * 0.62))

    await view.press('Try again')
    expect(sent).toBe(2)
    expect(requestBodies).toHaveLength(2)
    expect(requestBodies[0]).toBe(file)
    expect(requestBodies[1]).toBe(file)
    const patch = fetch.mock.calls.find(([, init]) => init?.method === 'PATCH')
    expect(patch).toBeDefined()
    expect(JSON.parse(String(patch![1]!.body)).outline).toEqual(retainedOutline)
    // The outline is proved by the PATCH above; the upload callback keeps its original photo result.
    expect(view.uploaded).toHaveBeenCalledWith(stored, null)
    await view.done()
  })

  it('offers camera-first HEIC actions on a phone and resets capture after a selection', async () => {
    const view = await uploader({ phone: true, another: false })
    await view.press('Add a photo of the bag')
    const file = new File([new Uint8Array([1])], 'IMG_4021.HEIC', { type: 'image/heic' })
    await view.choose(file)
    expect(view.host.textContent).toContain("BeanLog can't open HEIC yet")
    expect(view.host.textContent).toContain('Save the photo as JPEG and choose it again; on an iPhone, Settings, Camera, Formats, Most Compatible makes new photos JPEG.')
    expect(view.host.all('figure')[0].getAttribute('data-photo-problem')).toBe('format')
    expect(view.host.all('button').map((button) => button.textContent).filter((text) =>
      ['Take a new photo', 'Choose another photo', 'Keep the drawn bag'].includes(text),
    )).toEqual(['Take a new photo', 'Choose another photo', 'Keep the drawn bag'])

    const input = view.host.all('input')[0] as FakeElement & { click?: () => void }
    const click = vi.fn()
    input.click = click
    await act(async () => props(byText(view.host, 'button', 'Take a new photo')!).onClick())
    expect(input.getAttribute('capture')).toBe('environment')
    expect(click).toHaveBeenCalledTimes(1)
    await view.choose(jpeg('camera-photo.jpg'))
    expect(input.hasAttribute('capture')).toBe(false)
    await view.choose(file)
    await act(async () => props(byText(view.host, 'button', 'Choose another photo')!).onClick())
    expect(input.hasAttribute('capture')).toBe(false)
    await view.press('Keep the drawn bag')
    expect(byText(view.host, 'button', 'Add a photo of the bag')).toBeDefined()
    await view.done()
  })
})
