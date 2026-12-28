import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { OutlineFitter } from './OutlineEditor'
import { PhotoUploader } from './PhotoManager'
import { DEFAULT_OUTLINE } from './photoOutline'

class UploadRequest {
  static last: UploadRequest
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {}
  status = 0
  responseText = ''
  onload?: () => void
  onerror?: () => void
  onabort?: () => void
  constructor() { UploadRequest.last = this }
  open() {}
  setRequestHeader() {}
  send() {}
  abort() {}
}

const elements = (node: FakeElement) => node.childNodes.filter((child): child is FakeElement => child.nodeType === 1)

async function press(host: FakeElement, name: string) {
  await act(async () => props(byText(host, 'button', name)!).onClick())
  await settle()
}

afterEach(() => vi.unstubAllGlobals())

describe('photoChooserOutline', () => {
  it('places the chooser and upload work beside a large preview with page-scale hierarchy', async () => {
    vi.stubGlobal('XMLHttpRequest', UploadRequest)
    const { host, root } = await mount(photoDom())
    await act(async () => root.render(
      <QueryClientProvider client={new QueryClient()}>
        <ToastContext.Provider value={{ notify() {} }}>
          <PhotoUploader coffeeId={1} coffeeName="Neutral Test Coffee" bags={[]} family="none" another={false} onUploaded={() => {}} />
        </ToastContext.Provider>
      </QueryClientProvider>,
    ))
    await press(host, 'Add a photo of the bag')

    const panel = byClass(host, 'div', 'uploader')[0]
    const [preview, work] = elements(panel)
    expect(preview.getAttribute('class')).toBe('uploader__bag')
    expect(work.getAttribute('class')).toBe('uploader__main')
    expect(byText(work, 'h3', 'Add a photo of the bag')).toBeDefined()
    const drop = byClass(work, 'div', 'uploader__drop--empty')[0]
    const ghost = byClass(drop, 'span', 'uploader__ghost')[0]
    expect(ghost.getAttribute('aria-hidden')).toBe('true')

    const rules = await cssRules('../photos/photos.css')
    expect(declared(rules, '.uploader')).toContain('grid-template-columns: minmax(20rem, 36%) minmax(0, 1fr)')
    expect(declared(rules, '.uploader')).toContain('min-height: 30rem')
    expect(declared(rules, '.uploader__main h3')).toContain('font-size: var(--text-headline)')
    expect(declared(rules, '.uploader__ghost')).toContain('background: var(--color-hero)')
    expect(declared(rules, '.uploader__drop--empty .uploader__lead')).toContain('grid-column: 1')
    expect(declared(rules, '.uploader__ghost')).toContain('grid-column: 2')

    const file = new File([new Uint8Array(1024)], 'neutral-test-photo.jpg', { type: 'image/jpeg' })
    await act(async () => props(host.all('input')[0]).onChange({ target: { files: [file] } }))
    expect(byClass(host, 'span', 'uploader__ghost')).toHaveLength(0)
    await press(host, 'Fit the outline')
    await press(host, 'Use this bag')
    await act(async () => UploadRequest.last.upload.onprogress!({ lengthComputable: true, loaded: 62, total: 100 }))
    await settle()

    expect(byText(host, 'h3', 'Adding your photo')).toBeDefined()
    expect(byText(host, 'p', '62%')).toBeDefined()
    expect(declared(rules, '.uploader__percent')).toContain('font-size: var(--text-figure-lg)')
    expect(declared(rules, '.uploader__percent')).toContain('font-stretch: 80%')
    await act(async () => root.unmount())
  })

  it('puts the outline preview left on desktop and keeps the phone flow free of it', async () => {
    const { host, root } = await mount(photoDom())
    await act(async () => root.render(
      <OutlineFitter
        src="/neutral-test-photo.jpg"
        initial={DEFAULT_OUTLINE}
        coffeeName="Neutral Test Coffee"
        purchasedMg={340_000}
        family="none"
        saveLabel="Use this bag"
        cancelLabel="Choose another photo"
        onSave={() => {}}
        onCancel={() => {}}
      />,
    ))

    const section = byClass(host, 'section', 'outline-editor')[0]
    const [preview, main] = elements(section)
    expect(preview.getAttribute('class')).toBe('outline-editor__preview')
    expect(main.getAttribute('class')).toBe('outline-editor__main')
    expect(byClass(main, 'div', 'outline-editor__work')).toHaveLength(1)
    expect(byClass(main, 'figure', 'outline-editor__preview')).toHaveLength(0)

    const image = byClass(main, 'div', 'outline-editor__frame')[0].all('img')[0]
    // A 690px wide photo in a 390px view, padded 22px each side.
    const frame = byClass(main, 'div', 'outline-editor__frame')[0]
    const view = Object.assign(frame.parentNode!, { scrollWidth: 734, clientWidth: 390, scrollLeft: 0 })
    Object.assign(frame, { parentElement: view, offsetWidth: 690 })
    await act(async () => props(image).onLoad({ currentTarget: { naturalWidth: 100 } }))
    expect(view.scrollLeft).toBe(172)
    const flow = elements(main)
    expect(flow.map((element) => element.getAttribute('class'))).toEqual([
      null,
      null,
      'outline-editor__stage',
      'visually-hidden',
      'outline-editor__soft',
      'outline-editor__actions',
    ])
    expect(flow[0].nodeName).toBe('H3')
    expect(flow[1].nodeName).toBe('P')
    expect(flow[2].all('img')).toHaveLength(1)
    expect(flow[5].all('button').map((button) => button.textContent)).toEqual([
      'Use this bag',
      'Choose another photo',
      'Reset the outline',
    ])

    const rules = await cssRules('../photos/photos.css')
    expect(declared(rules, '.outline-editor')).toContain('grid-template-columns: minmax(20rem, 36%) minmax(0, 1fr)')
    expect(declared(rules, '.outline-editor__preview')).toContain('grid-column: 1')
    expect(declared(rules, '.outline-editor__main')).toContain('grid-column: 2')
    expect(declared(rules, '.outline-editor h3')).toContain('font-size: var(--text-headline)')

    const fs = await vi.importActual<{ readFileSync: (file: URL, encoding: 'utf8') => string }>('node:fs')
    const css = fs.readFileSync(new URL('./photos.css', import.meta.url), 'utf8')
    const phone = css.slice(css.lastIndexOf('@media (max-width: 640px)'))
    expect(phone).toMatch(/\.outline-editor__preview\s*\{\s*display: none;/)
    expect(phone).toMatch(/\.outline-editor__work\s*\{[^}]*margin-inline: calc\(-2 \* var\(--space-4\)\);\s*overflow-x: auto;/)
    expect(phone).toMatch(/\.outline-editor__frame img\s*\{\s*height: 28\.75rem;\s*max-width: none;/)
    expect(phone).toMatch(/\.outline-editor__main\s*\{[^}]*grid-column: 1;/)
    expect(phone).toMatch(/\.outline-editor__work > \.field__hint\s*\{\s*display: none;/)
    expect(phone).toMatch(/\.outline-editor__actions\s*\{[^}]*display: grid;/)
    await act(async () => root.unmount())
  })
})
