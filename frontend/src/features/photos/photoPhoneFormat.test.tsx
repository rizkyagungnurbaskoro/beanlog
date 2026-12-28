import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastContext } from '../../components/toast-context'
import { props, type FakeElement } from '../inventory/fakeDom.testutil'
import { byClass, byText, mount, photoDom, settle } from './photoDom.testutil'
import { PhotoUploader } from './PhotoManager'

afterEach(() => vi.unstubAllGlobals())

async function phoneUploader() {
  const document = photoDom()
  Object.assign(window, {
    matchMedia: (query: string) => ({ matches: query === '(max-width: 640px)', addEventListener() {}, removeEventListener() {} }),
  })
  const { host, root } = await mount(document)
  await act(async () => root.render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastContext.Provider value={{ notify() {} }}>
        <PhotoUploader coffeeId={1} coffeeName="Misty Valley" bags={[]} family="berry" another={false} onUploaded={() => {}} />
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
  const drop = async (file: File) => {
    const target = byClass(host, 'div', 'uploader__drop--empty')[0]
    expect(target).toBeDefined()
    await act(async () => props(target!).onDrop({ preventDefault() {}, dataTransfer: { files: [file] } }))
    await settle()
  }
  const done = async () => act(async () => root.unmount())
  return { host, press, drop, done }
}

describe('photoPhoneFormat', () => {
  it('uses regular actions for a dropped GIF and keeps camera-first actions for HEIC', async () => {
    const view = await phoneUploader()
    await view.press('Add a photo of the bag')
    const gifInput = view.host.all('input')[0] as FakeElement & { click?: () => void }
    const gifClick = vi.fn()
    gifInput.click = gifClick

    await view.drop(new File([new Uint8Array([1])], 'bag.gif', { type: 'image/gif' }))
    expect(view.host.textContent).toContain("BeanLog can't open GIF yet")
    expect(view.host.all('button').map((button) => button.textContent)).toEqual(['Choose another photo', 'Keep the drawn bag'])
    await view.press('Choose another photo')
    expect(gifClick).toHaveBeenCalledTimes(1)
    expect(gifInput.hasAttribute('capture')).toBe(false)
    await view.press('Keep the drawn bag')
    expect(byText(view.host, 'button', 'Add a photo of the bag')).toBeDefined()

    await view.press('Add a photo of the bag')
    const heicInput = view.host.all('input')[0] as FakeElement & { click?: () => void }
    const heicClick = vi.fn()
    heicInput.click = heicClick
    await view.drop(new File([new Uint8Array([1])], 'IMG_4021.HEIC', { type: 'image/heic' }))
    expect(view.host.textContent).toContain("BeanLog can't open HEIC yet")
    expect(view.host.all('button').map((button) => button.textContent)).toEqual([
      'Take a new photo', 'Choose another photo', 'Keep the drawn bag',
    ])
    await view.press('Take a new photo')
    expect(heicClick).toHaveBeenCalledTimes(1)
    expect(heicInput.getAttribute('capture')).toBe('environment')
    await view.done()
  })
})
