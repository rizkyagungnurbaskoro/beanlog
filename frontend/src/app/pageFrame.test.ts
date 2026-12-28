/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')
const tokens = read('../styles/tokens.css')
const base = read('../styles/base.css')
const components = read('../styles/components.css')
const shell = read('./shell.css')
const coffees = read('../features/library/coffees.css')
const shelf = read('../features/shelf/shelf.css')
const coffeePage = read('../features/library/coffee-page.css')
const saveBrew = read('../features/brewing/saveBrew.css')

function token(name: string) {
  const match = tokens.match(new RegExp(`--${name}:\\s*([^;]+);`))
  if (!match) throw new Error(`Missing token --${name}`)
  return match[1].trim()
}

function rule(css: string, selector: string, occurrence = 0) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const matches = [...css.matchAll(new RegExp(`(?:^|\\n)[\\t ]*${escaped}\\s*\\{([^}]*)\\}`, 'g'))]
  const match = matches[occurrence]
  if (!match) throw new Error(`Missing rule ${selector} at occurrence ${occurrence}`)
  return match[1]
}

function declaration(css: string, selector: string, property: string, occurrence = 0) {
  const match = rule(css, selector, occurrence).match(new RegExp(`(?:^|;)\\s*${property}:\\s*([^;]+);`))
  if (!match) throw new Error(`Missing ${property} in ${selector}`)
  return match[1].trim()
}

function remPx(value: string) {
  const match = value.match(/^([\d.]+)rem$/)
  if (!match) throw new Error(`Expected a rem value, received ${value}`)
  return Number(match[1]) * 16
}

describe('pageFrame', () => {
  it('uses the handoff body and small text sizes and leading', () => {
    expect(remPx(token('text-base'))).toBe(16)
    expect(token('leading-body')).toBe('1.5')
    expect(declaration(base, 'body', 'font-size')).toBe('var(--text-base)')
    expect(declaration(base, 'body', 'line-height')).toBe('var(--leading-body)')

    expect(remPx(token('text-sm'))).toBe(15)
    expect(token('leading-normal')).toBe('1.45')
    expect(declaration(shelf, '.shelf__caption', 'font-size')).toBe('var(--text-sm)')
    expect(declaration(shelf, '.shelf__caption', 'line-height')).toBe('var(--leading-normal)')
  })

  it('uses 54px page headlines on desktop and 34px on phone', () => {
    expect(remPx(token('text-headline'))).toBe(54)
    expect(remPx(token('text-headline-phone'))).toBe(34)

    for (const css of [shell, coffees]) {
      const selector = css === shell ? '.page-header h1' : '.coffees__head h1'
      expect(declaration(css, selector, 'font-size')).toBe('var(--text-headline)')
      expect(declaration(css, selector, 'font-size', 1)).toBe('var(--text-headline-phone)')
    }
  })

  it('centres the header and main frame with equal gutters at 1440px', () => {
    const viewport = 1440
    const frame = Number.parseInt(token('content-max'), 10)
    expect(frame).toBe(1180)

    for (const selector of ['.site-header__row', '.main']) {
      expect(declaration(shell, selector, 'max-width')).toBe('var(--content-max)')
      expect(declaration(shell, selector, 'margin-inline')).toBe('auto')
    }

    const left = (viewport - frame) / 2
    const right = viewport - frame - left
    expect(left).toBe(130)
    expect(right).toBe(left)
  })

  it('uses handoff section titles and 42px medium stock figures', () => {
    expect(remPx(token('text-title'))).toBe(34)
    expect(remPx(token('text-title-phone'))).toBe(26)
    expect(remPx(token('text-figure-md'))).toBe(42)
    expect(declaration(shelf, '.next-brew h2', 'font-size')).toBe('var(--text-title)')
    expect(declaration(shelf, '.next-brew h2', 'font-size', 1)).toBe('var(--text-title-phone)')
    expect(declaration(coffeePage, '.coffee-bag-panel__grams', 'font-size')).toBe('var(--text-figure-md)')
    expect(declaration(saveBrew, '.save-bag__figures', 'font-size')).toBe('var(--text-figure-md)')
  })

  it('keeps hints and errors one pixel below the new small text', () => {
    for (const selector of ['.field__hint', '.field__error']) {
      expect(remPx(declaration(components, selector, 'font-size'))).toBe(14)
      expect(declaration(components, selector, 'line-height')).toBe('var(--leading-normal)')
    }
  })
})
