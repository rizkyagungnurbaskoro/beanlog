// Tests only. Vitest empties imported stylesheets, so layout rules are read from disk.
import { vi } from 'vitest'

export interface Rule {
  selectors: string[]
  body: string
}

/** The rules of a stylesheet next to the shelf, at-rule wrappers left out. */
export async function cssRules(path: string): Promise<Rule[]> {
  const fs = await vi.importActual<{ readFileSync: (file: string, encoding: 'utf8') => string }>('node:fs')
  const folder = decodeURIComponent(import.meta.url.replace(/^file:\/\//, '').replace(/[^/]*$/, ''))
  const css = fs.readFileSync(folder + path, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
  return [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selectors, body]) => ({
    selectors: selectors.split(/,\s*\n/).map((s) => s.trim()),
    body,
  }))
}

/** Everything declared for exactly this selector. */
export const declared = (rules: Rule[], selector: string) =>
  rules.filter((rule) => rule.selectors.includes(selector)).map((rule) => rule.body).join('')
