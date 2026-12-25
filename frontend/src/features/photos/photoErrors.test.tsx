import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, type ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../api/client'
import type { Photo } from '../../api/types'
import { AuthContext, type AuthContextValue } from '../../auth/auth-context'
import { AuthProvider } from '../../auth/AuthProvider'
import { RegisterCoffeePage } from '../library/RegisterCoffeePage'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { holdUpload, pendingUpload, takeUpload } from './pendingUpload'
import { DEFAULT_OUTLINE } from './photoOutline'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { PhotoManager, PhotoUploader } from './PhotoManager'
import { PhotoProblem } from './PhotoProblem'
import { probePhoto } from './probePhoto'
import { problemCopy, sniffType, uploadProblem, type ProblemContext, type ProblemKind } from './problemCopy'

const invalid = (code: string) => new ApiError(422, 'validation_error', 'Validation failed', [{ in: 'body', field: 'body', code, message: '' }])

/** One case per row of the table in the design brief, with what the server or browser reports. */
const ROWS: [string, ProblemKind, unknown[], ProblemContext, string, string[]][] = [
  ['HEIC or another type', 'format', [invalid('unsupported_format'), new ApiError(415, 'unsupported_media_type', '')],
    { file: { name: 'IMG_4021.HEIC', size: 1 } }, "BeanLog can't open HEIC yet", ['Choose another photo', 'Keep the drawn bag']],
  ['over 10 MB', 'size', [new ApiError(413, 'photo_too_large', '')], {}, 'This photo is over 10 MB', ['Choose another photo', 'Keep the drawn bag']],
  ['empty or cut short', 'damaged', [invalid('empty_upload'), invalid('invalid_image')], {}, 'This photo is damaged', ['Choose another photo', 'Keep the drawn bag']],
  ['over 20,000 px', 'dimensions', [invalid('dimensions_out_of_range')], {}, 'This photo is too wide', ['Choose another photo', 'Keep the drawn bag']],
  ['ending does not match', 'mismatch', [invalid('extension_mismatch'), invalid('content_type_mismatch')],
    { file: { name: 'bag-front.png', size: 1 }, actual: 'JPEG' }, 'The name says PNG, the photo is a JPEG', ['Choose another photo', 'Keep the drawn bag']],
  ['unsafe file name', 'name', [invalid('suspicious_filename')], {}, "This file name won't work", ['Choose another photo', 'Keep the drawn bag']],
  ['same photo again', 'duplicate', [new ApiError(409, 'photo_duplicate', '')], {}, 'You already added this photo', ['Put it on the shelf', 'Choose another photo']],
  ['ten photos', 'limit', [new ApiError(409, 'photo_limit_reached', '')], {}, 'This coffee has ten photos', ['Pick one to delete', 'Keep all ten']],
  ['outline crosses itself', 'crossed', [], {}, 'Two points have crossed', ['Reset the outline', 'Keep editing']],
  ['connection lost', 'network', [new ApiError(0, 'network_error', ''), new ApiError(504, 'http_504', ''), new ApiError(401, 'access_expired', '')],
    { percent: 62 }, 'The upload stopped at 62%', ['Try again', 'Choose another photo']],
  ['database busy', 'busy', [new ApiError(503, 'database_busy', ''), new ApiError(503, 'database_unavailable', '')], {}, 'BeanLog is busy', ['Try again', 'Keep the drawn bag']],
  ['server fault', 'server', [new ApiError(500, 'internal_error', '')], {}, 'BeanLog could not save the photo', ['Try again', 'Keep the drawn bag']],
  ['signed out', 'signedOut', [new ApiError(401, 'session_invalid', '')], {}, 'Sign in to finish', ['Sign in and upload', 'Keep the drawn bag']],
  ['coffee saved, photo failed', 'registerPartial', [], { coffeeName: 'Misty Valley', hasBag: true }, 'The coffee is saved, its photo is not', ['Try the photo again', 'Go to the shelf']],
  ['file gone from disk', 'fileMissing', [], {}, "This photo's file is missing", ['Add the photo again', 'Remove the entry']],
  ['removed in another tab', 'removed', [], {}, 'This photo was already deleted', ['Show the current photos', 'Add a new photo']],
  ['deleting', 'delete', [], {}, 'Delete this photo?', ['Delete photo', 'Keep photo']],
  ['delete failed', 'deleteFailed', [], {}, 'The photo was not deleted', ['Try deleting again', 'Keep photo']],
]

const escaped = (text: string) => renderToStaticMarkup(<>{text}</>)

describe('photoErrors table', () => {
  it('has all 18 situations', () => expect(new Set(ROWS.map((row) => row[1])).size).toBe(18))

  it.each(ROWS)('%s', (_, kind, errors, context, headline, buttons) => {
    for (const error of errors) expect(uploadProblem(error)).toBe(kind)
    const copy = problemCopy(kind, context)
    expect(copy.headline).toBe(headline)
    expect(copy.fix.length).toBeGreaterThan(20)
    expect([copy.primary, copy.secondary]).toEqual(buttons)
    const html = renderToStaticMarkup(<PhotoProblem kind={kind} context={context} />)
    for (const text of [headline, copy.fix, ...buttons]) expect(html).toContain(escaped(text))
  })

  it('uses the two texts the brief gives for the situations without a picture', () => {
    expect(problemCopy('server').fix).toBe('Something failed on the server. Try again. If it keeps failing, use the drawn bag for now, because the coffee itself is saved.')
    expect(problemCopy('removed').fix).toBe('It was removed in another tab or on another device, so there is no outline left to adjust.')
  })

  it('never blames the person for a server fault', () => {
    for (const kind of ['server', 'busy'] as const) expect(problemCopy(kind).fix).not.toMatch(/you (did|sent|chose)|your (file|name)\b|wrong/i)
    expect(problemCopy('deleteFailed', { answered: true }).fix).toContain('Something failed on the server')
  })

  it('reads the real type from the first bytes', async () => {
    expect(await sniffType(new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])]))).toBe('JPEG')
    expect(await sniffType(new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47])]))).toBe('PNG')
    expect(await sniffType(new Blob(['RIFF0000WEBP']))).toBe('WebP')
    expect(await sniffType(new Blob(['nothing']))).toBeNull()
  })

  it('gives the buttons and the sign-in fields the 44 px height', async () => {
    const rules = await cssRules('../photos/photos.css')
    for (const selector of ['.photo-problem .btn', '.photo-problem .input', '.photo-dialog .btn']) {
      expect(declared(rules, selector)).toContain('min-height: var(--tap)')
    }
  })
})

/** Answers each upload with the next of `answers`; 0 is a lost connection. */
let answers: [number, unknown][] = []
let sent = 0
class Xhr {
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {}
  status = 0
  responseText = ''
  onload?: () => void
  onerror?: () => void
  open() {}
  setRequestHeader() {}
  abort() {}
  send() {
    const [status, body] = answers[sent++]
    queueMicrotask(() => {
      this.upload.onprogress?.({ lengthComputable: true, loaded: 62, total: 100 })
      if (!status) return this.onerror!()
      this.status = status
      this.responseText = JSON.stringify(body)
      this.onload!()
    })
  }
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const stored = { id: 7, coffee_id: 1, original_filename: 'bag.jpg', is_primary: false, outline: null, file_url: '/p/7', kind: 'package' } as Photo
const jpeg = () => new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])], 'bag.jpg', { type: 'image/jpeg' })

afterEach(() => {
  vi.unstubAllGlobals()
  holdUpload(null)
  answers = []
  sent = 0
})

async function page(ui: (parts: { notify: () => void; uploaded: () => void }) => ReactNode) {
  const document = photoDom()
  const focus = vi.spyOn(Object.getPrototypeOf(document.createElement('h3')) as { focus(): void }, 'focus')
  vi.stubGlobal('XMLHttpRequest', Xhr)
  const notify = vi.fn()
  const uploaded = vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const { host, root } = await mount(document)
  const auth = { state: { account: { public_id: 'me' } } } as unknown as AuthContextValue
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <AuthContext.Provider value={auth}>
        <ToastContext.Provider value={{ notify }}>{ui({ notify, uploaded })}</ToastContext.Provider>
      </AuthContext.Provider>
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
  const focused = () => (focus.mock.contexts.at(-1) as FakeElement | undefined)?.textContent
  const headline = () => byClass(host, 'div', 'photo-problem')[0]?.all('h3')[0]?.textContent
  const done = async () => {
    await act(async () => root.unmount())
    focus.mockRestore()
  }
  return { host, press, choose, focused, headline, notify, uploaded, done }
}

const uploader = async () => {
  const view = await page(({ uploaded }) => (
    <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another onUploaded={uploaded} />
  ))
  await view.press('Add another photo')
  return view
}

describe('photoErrors in the uploader', () => {
  it('counts a duplicate after a lost response as success', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ items: [stored] })))
    answers = [[0, null], [409, { code: 'photo_duplicate', detail: 'Already' }]]
    const view = await uploader()
    await view.choose(jpeg())
    await view.press('Upload photo')
    expect(view.headline()).toBe('The upload stopped at 62%')
    expect(view.focused()).toBe('The upload stopped at 62%')
    expect(view.host.textContent).toContain('bag.jpg') // the choice stays
    expect(byClass(view.host.all('figure')[0], 'span', 'coffee-bag__body')).toHaveLength(1) // the drawn bag
    await view.press('Try again')
    expect(view.notify).toHaveBeenCalledWith('Photo added')
    expect(view.headline()).toBeUndefined()
    await view.done()
  })

  it('asks which photo is the duplicate rather than guessing by name', async () => {
    const older = { ...stored, id: 3, original_filename: 'bag.jpg' }
    const fetch = vi.fn(async (_: unknown, init?: RequestInit) =>
      json(init?.method === 'PATCH' ? older : { items: [older, { ...stored, id: 9 }] }))
    vi.stubGlobal('fetch', fetch)
    answers = [[409, { code: 'photo_duplicate', detail: 'Already' }]]
    const view = await uploader()
    await view.choose(jpeg())
    await view.press('Upload photo')
    await view.press('Put it on the shelf')
    const patches = () => fetch.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    expect(patches()).toHaveLength(0)
    const choice = view.host.all('button').find((b) => b.getAttribute('aria-label') === 'Put photo 1 on the shelf')!
    await act(async () => props(choice).onClick())
    await settle()
    expect(patches().map(([url]) => url)).toEqual(['/api/v1/photos/3'])
    await view.done()
  })

  it.each([
    ['the lookup fails', true],
    ['it could be either of two photos', false],
  ])('counts a retried upload as added and keeps its outline for the picked photo when %s', async (_, offline) => {
    let fail = offline
    const fetch = vi.fn(async (_: unknown, init?: RequestInit) => {
      if (fail) throw new TypeError('offline')
      return json(init?.method === 'PATCH' ? stored : { items: [stored, { ...stored, id: 9 }] })
    })
    vi.stubGlobal('fetch', fetch)
    answers = [[0, null], [409, { code: 'photo_duplicate', detail: 'Already' }]]
    const view = await page(({ uploaded }) => (
      <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another={false} onUploaded={uploaded} />
    ))
    await view.press('Add a photo of the bag')
    await view.choose(jpeg())
    await view.press('Fit the outline')
    await view.press('Use this bag')
    await view.press('Try again')
    expect(view.notify).toHaveBeenCalledWith('Photo added')
    expect(view.headline()).toBe('Photo added') // a success, not the duplicate problem
    expect(view.focused()).toBe('Photo added')
    expect(view.host.textContent).not.toContain('You already added this photo')
    expect(view.uploaded).not.toHaveBeenCalled()
    fail = false
    if (offline) await view.press('Choose the photo') // the lookup failed, so it is read now
    const choice = view.host.all('button').find((b) => b.getAttribute('aria-label') === 'Put photo 1 on the shelf')!
    await act(async () => props(choice).onClick())
    await settle()
    expect(view.uploaded).toHaveBeenCalledWith(stored, DEFAULT_OUTLINE)
    const writes = fetch.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    expect(writes.map(([, init]) => JSON.parse(String(init!.body)))).toEqual([{ is_primary: true }]) // no outline on a guess
    await view.done()
  })

  it('keeps the chosen file while room is made for an eleventh photo', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ items: [stored] })))
    answers = [[409, { code: 'photo_limit_reached', detail: 'Full' }], [201, stored]]
    const view = await uploader()
    const file = jpeg()
    await view.choose(file)
    await view.press('Upload photo')
    await view.press('Pick one to delete')
    expect(view.headline()).toBeUndefined()
    expect(view.host.textContent).toContain('bag.jpg')
    await view.press('Upload photo')
    expect(view.uploaded).toHaveBeenCalledWith(stored, null)
    await view.done()
  })

  it.each([
    ['ends the session', 401, 'Sign in to finish', true],
    ['cannot be reached', 500, 'The upload stopped at 62%', false],
  ])('when the refresh of an expired token %s', async (_, status, expected, held) => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {}, removeItem() {} })
    vi.stubGlobal('fetch', vi.fn(async () => json({}, status)))
    answers = [[401, { code: 'access_expired', detail: 'Expired' }]]
    const view = await uploader()
    await view.choose(jpeg())
    await view.press('Upload photo')
    expect(view.headline()).toBe(expected)
    expect(pendingUpload() !== null).toBe(held)
    await view.done()
  })

  it('shows a duplicate on a first attempt as one, and puts it on the shelf', async () => {
    const fetch = vi.fn(async (_: unknown, init?: RequestInit) => json(init?.method === 'PATCH' ? stored : { items: [stored] }))
    vi.stubGlobal('fetch', fetch)
    answers = [[409, { code: 'photo_duplicate', detail: 'Already' }]]
    const view = await uploader()
    await view.choose(jpeg())
    await view.press('Upload photo')
    expect(view.headline()).toBe('You already added this photo')
    expect(view.uploaded).not.toHaveBeenCalled()
    await view.press('Put it on the shelf')
    expect(JSON.parse(String(fetch.mock.calls.find(([, init]) => init?.method === 'PATCH')![1]!.body))).toEqual({ is_primary: true })
    await view.done()
  })

  it('names the real type of a mislabelled file', async () => {
    answers = [[422, { code: 'validation_error', errors: [{ code: 'extension_mismatch' }] }]]
    const view = await uploader()
    await view.choose(new File([new Uint8Array([0xff, 0xd8, 0xff])], 'bag.png', { type: 'image/png' }))
    await view.press('Upload photo')
    expect(view.headline()).toBe('The name says PNG, the photo is a JPEG')
    await view.done()
  })

  it.each([
    ['IMG_4021.HEIC', 'image/heic', 1, "BeanLog can't open HEIC yet"],
    ['huge.png', 'image/png', 11 * 1024 * 1024, 'This photo is over 10 MB'],
    ['empty.jpg', 'image/jpeg', 0, 'This photo is damaged'],
  ])('refuses %s before sending, with the drawn bag and the focus on the headline', async (name, type, size, expected) => {
    const view = await uploader()
    await view.choose(new File([new Uint8Array(size)], name, { type }))
    expect(view.headline()).toBe(expected)
    expect(view.focused()).toBe(expected)
    expect(view.host.textContent).toContain(`${name} was not added.`)
    expect(byClass(view.host.all('figure')[0], 'span', 'coffee-bag__body')).toHaveLength(1)
    expect(sent).toBe(0)
    await view.done()
  })

  it('holds the photo at a sign-out and sends it again once, for the same account only', async () => {
    answers = [[401, { code: 'session_invalid', detail: 'Ended' }]]
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {}, removeItem() {} })
    const view = await uploader()
    const file = jpeg()
    await view.choose(file)
    await view.press('Upload photo')
    expect(pendingUpload()).toMatchObject({ account: 'me', coffeeId: 1, file })
    await view.done()

    answers.push([201, stored])
    const again = await page(({ uploaded }) => (
      <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another onUploaded={uploaded} />
    ))
    await settle()
    expect(sent).toBe(2)
    expect(pendingUpload()).toBeNull()
    expect(again.uploaded).toHaveBeenCalledWith(stored, null)
    await again.done()

    holdUpload({ account: 'me', coffeeId: 1, file, outline: null, kind: 'package', bagId: '' })
    expect(takeUpload('someone-else', 1)).toBeNull()
    expect(pendingUpload()).toBeNull()
  })
})

describe('photoErrors on stored photos', () => {
  it('tells a removed photo from a missing file', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ code: 'not_found', detail: 'Photo not found' }, 404)))
    expect(await probePhoto(stored)).toBe('removed')
    vi.stubGlobal('fetch', vi.fn(async (url: string) => (url === '/p/7' ? json({}, 404) : json(stored))))
    expect(await probePhoto(stored)).toBe('fileMissing')
  })

  it('asks before deleting, then says a failed delete was not done and focuses that', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_: unknown, init?: RequestInit) => {
      if (init?.method === 'DELETE') throw new TypeError('offline')
      return json({ items: [{ ...stored, is_primary: true }] })
    }))
    const view = await page(() => <PhotoManager coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" />)
    await view.press('Delete')
    expect(view.host.all('h2')[0].textContent).toBe('Delete this photo?')
    expect(view.host.textContent).toContain('The drawn bag returns to your shelf.')
    await view.press('Delete photo')
    expect(view.host.all('h2')[0].textContent).toBe('The photo was not deleted')
    expect(view.focused()).toBe('The photo was not deleted')
    expect(view.host.textContent).toContain('so the photo is still on your shelf')
    expect(byText(view.host, 'button', 'Try deleting again')).toBeDefined()
    await view.done()
  })

  it('offers the current photos when the shelf photo was removed elsewhere', async () => {
    let gone = false
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/coffees/1/photos')) return json({ items: gone ? [] : [stored] })
      return json({ code: 'not_found', detail: 'Photo not found' }, 404)
    }))
    const view = await page(() => <PhotoManager coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" />)
    gone = true
    await act(async () => props(view.host.all('img')[0]).onError())
    await settle()
    expect(view.headline()).toBe('This photo was already deleted')
    await view.press('Show the current photos')
    expect(view.headline()).toBeUndefined()
    expect(view.host.textContent).toContain('No photos yet')
    await view.done()
  })
})

describe('photoErrors around the app', () => {
  async function show(ui: ReactNode) {
    const document = photoDom()
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {}, removeItem() {} })
    const { host, root } = await mount(document)
    await act(async () => root.render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ToastContext.Provider value={{ notify() {} }}>{ui}</ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await settle()
    return { host, root }
  }

  it('says the coffee is saved when only its photo failed, and tries the photo again', async () => {
    vi.stubGlobal('XMLHttpRequest', Xhr)
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ id: 7, name: 'Lot 74', warnings: [] }, 201)
      return json(url.includes('facets') ? { countries: [], processes: [], roast_levels: [], varieties: [] } : { items: [], total: 0 })
    }))
    answers = [[500, { code: 'internal_error' }], [201, stored]]
    const router = createMemoryRouter(
      [{ path: '/library/new', element: <RegisterCoffeePage /> }, { path: '/coffees/:id', element: <p>Saved page</p> }],
      { initialEntries: ['/library/new'] },
    )
    const { host, root } = await show(<RouterProvider router={router} />)
    const name = host.all('label').find((l) => l.textContent.startsWith('Coffee name'))!.parentNode!.all('input')[0]
    await act(async () => props(name).onChange({ target: { value: 'Lot 74' } }))
    const file = host.all('input').find((i) => (props(i) as { type?: string }).type === 'file')!
    await act(async () => props(file).onChange({ target: { files: [jpeg()], value: '' } }))
    await act(async () => props(host.all('form')[0]).onSubmit({ preventDefault() {} }))
    await settle()
    expect(byText(host, 'h2', 'The coffee is saved, its photo is not')).toBeDefined()
    expect(host.textContent).toContain('Lot 74 is saved with a drawn bag')
    await act(async () => props(byText(host, 'button', 'Try the photo again')!).onClick())
    await settle()
    expect(sent).toBe(2)
    expect(router.state.location.pathname).toBe('/coffees/7')
    await act(async () => root.unmount())
  })

  it('turns the sign-in screen into "Sign in to finish" while a photo waits', async () => {
    let signedIn = false
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/auth/login')) signedIn = true
      if (url.endsWith('/auth/config')) return json({})
      return signedIn ? json({ account: { public_id: 'me' } }) : json({ code: 'session_invalid' }, 401)
    }))
    holdUpload({ account: 'me', coffeeId: 1, file: jpeg(), outline: null, kind: 'package', bagId: '' })
    const { host, root } = await show(<AuthProvider><p>The app</p></AuthProvider>)
    Object.assign(window, { setInterval: () => 0, clearInterval() {} })
    expect(byText(host, 'h2', 'Sign in to finish')).toBeDefined()
    await act(async () => props(host.all('form')[0]).onSubmit({ preventDefault() {} }))
    await settle()
    expect(host.textContent).toContain('The app')
    expect(pendingUpload()).not.toBeNull() // for the coffee's uploader to take
    await act(async () => root.unmount())
  })
})
