// Tests only: the fake DOM, plus an Image that loads or fails and a canvas that records nothing.
import { act } from 'react'
import { vi } from 'vitest'
import { installFakeDom, type FakeDocument, type FakeElement } from '../inventory/fakeDom.testutil'

/** Everything a canvas was asked to do, in order; a property set is recorded as `set <name>`. */
export type Drawn = [name: string, ...args: unknown[]]
export type FakeCanvas = FakeElement & { calls: Drawn[] }

function recorder() {
  const calls: Drawn[] = []
  const ctx = new Proxy({}, {
    get: (_, name: string) => (...args: unknown[]) => void calls.push([name, ...args]),
    set: (_, name: string, value) => (calls.push([`set ${name}`, value]), true),
  })
  return { calls, getContext: () => ctx }
}

export function photoDom(loads = true, [naturalWidth, naturalHeight] = [1000, 2000]): FakeDocument {
  const document = installFakeDom()
  const create = document.createElement.bind(document)
  document.createElement = (tag: string) => Object.assign(create(tag), tag === 'canvas' ? recorder() : {})
  vi.stubGlobal('Image', class {
    onload?: () => void
    onerror?: () => void
    naturalWidth = loads ? naturalWidth : 0
    naturalHeight = loads ? naturalHeight : 0
    source = ''
    set src(value: string) {
      this.source = value
      queueMicrotask(() => (loads ? this.onload : this.onerror)?.())
    }
    getAttribute() { return this.source }
  })
  return document
}

export async function mount(document: FakeDocument) {
  const { createRoot } = await import('react-dom/client')
  const host = document.createElement('div')
  document.body.appendChild(host)
  return { host, root: createRoot(host as unknown as Element) }
}

/** Lets queries and mutations, which report on a timer, reach the screen. */
export const settle = () => act(async () => new Promise((resolve) => setTimeout(resolve, 10)))

export const byClass = (host: FakeElement, tag: string, name: string) =>
  host.all(tag).filter((el) => el.getAttribute('class')?.split(' ').includes(name))

export const byText = (host: FakeElement, tag: string, text: string) => host.all(tag).find((el) => el.textContent === text)
