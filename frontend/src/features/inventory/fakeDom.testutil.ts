/**
 * Just enough DOM for React to mount a page in Node, so a test can navigate and type
 * without a DOM library. Events are not dispatched: call the React prop (see `props`).
 */
export class FakeNode {
  childNodes: FakeNode[] = []
  parentNode: FakeNode | null = null
  nodeValue: string | null = null
  readonly nodeType: number
  readonly nodeName: string
  ownerDocument: FakeDocument
  constructor(nodeType: number, nodeName: string, ownerDocument?: FakeDocument) {
    this.nodeType = nodeType
    this.nodeName = nodeName
    this.ownerDocument = ownerDocument ?? (this as unknown as FakeDocument)
  }
  get firstChild() { return this.childNodes[0] ?? null }
  get lastChild(): FakeNode | null { return this.childNodes.at(-1) ?? null }
  get nextSibling(): FakeNode | null {
    return this.parentNode?.childNodes[this.parentNode.childNodes.indexOf(this) + 1] ?? null
  }
  get isConnected(): boolean { return this.nodeType === 9 || (this.parentNode?.isConnected ?? false) }
  appendChild(child: FakeNode) { return this.insertBefore(child, null) }
  insertBefore(child: FakeNode, before: FakeNode | null) {
    child.parentNode?.removeChild(child)
    child.parentNode = this
    this.childNodes.splice(before ? this.childNodes.indexOf(before) : this.childNodes.length, 0, child)
    return child
  }
  removeChild(child: FakeNode) {
    this.childNodes.splice(this.childNodes.indexOf(child), 1)
    child.parentNode = null
    return child
  }
  contains(node: FakeNode | null): boolean {
    return node === this || this.childNodes.some((c) => c.contains(node))
  }
  get textContent(): string {
    return this.nodeType === 3 ? (this.nodeValue ?? '') : this.childNodes.map((c) => c.textContent).join('')
  }
  set textContent(text: string) {
    this.childNodes = []
    if (text) this.appendChild(this.ownerDocument.createTextNode(text))
  }
  /** Every element below this one with the tag. */
  all(tag: string): FakeElement[] {
    return this.childNodes.flatMap((c) => [...(c.nodeName === tag.toUpperCase() ? [c as FakeElement] : []), ...c.all(tag)])
  }
  addEventListener() {}
  removeEventListener() {}
}

export class FakeElement extends FakeNode {
  readonly namespaceURI = 'http://www.w3.org/1999/xhtml'
  readonly style: Record<string, unknown> = { setProperty() {} }
  readonly attributes = new Map<string, string>()
  value = ''
  open = false
  constructor(tag: string, document: FakeDocument) {
    super(1, tag.toUpperCase(), document)
  }
  get tagName() { return this.nodeName }
  get options() { return this.all('option') }
  setAttribute(name: string, value: string) { this.attributes.set(name, String(value)) }
  getAttribute(name: string) { return this.attributes.get(name) ?? null }
  hasAttribute(name: string) { return this.attributes.has(name) }
  removeAttribute(name: string) { this.attributes.delete(name) }
  showModal() { this.open = true }
  close() { this.open = false }
  focus() {}
  closest() { return null }
}

export class FakeDocument extends FakeNode {
  readonly documentElement: FakeElement
  readonly body: FakeElement
  defaultView: unknown = null
  constructor() {
    super(9, '#document')
    this.documentElement = this.createElement('html')
    this.body = this.createElement('body')
    this.appendChild(this.documentElement).appendChild(this.body)
  }
  get activeElement() { return this.body }
  createElement(tag: string) { return new FakeElement(tag, this) }
  createElementNS(_: string, tag: string) { return this.createElement(tag) }
  createTextNode(text: string) {
    const node = new FakeNode(3, '#text', this)
    node.nodeValue = text
    return node
  }
  createComment(text: string) {
    const node = new FakeNode(8, '#comment', this)
    node.nodeValue = text
    return node
  }
}

/** The props React last gave an element, for calling its handlers. */
export function props(element: FakeElement): Record<string, (...args: unknown[]) => void> {
  const key = Object.keys(element).find((k) => k.startsWith('__reactProps'))!
  return (element as unknown as Record<string, Record<string, (...args: unknown[]) => void>>)[key]
}

/** Must run before react-dom is imported, which looks for a DOM once. */
export function installFakeDom(): FakeDocument {
  const document = new FakeDocument()
  const window = { document, HTMLElement: FakeElement, HTMLIFrameElement: class {}, addEventListener() {}, removeEventListener() {} }
  document.defaultView = window
  Object.assign(globalThis, { window, document, HTMLElement: FakeElement, IS_REACT_ACT_ENVIRONMENT: true })
  return document
}
