import { describe, expect, it } from 'vitest'
import { appliedTheme, applyTheme, parseThemeChoice, readStoredTheme, storeTheme, THEME_STORAGE_KEY } from './theme'

function memoryStorage(initial?: string) {
  const items = new Map<string, string>()
  if (initial !== undefined) items.set(THEME_STORAGE_KEY, initial)
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
  }
}

function fakeRoot() {
  const attributes = new Map<string, string>()
  return {
    getAttribute: (name: string) => attributes.get(name) ?? null,
    setAttribute: (name: string, value: string) => void attributes.set(name, value),
    removeAttribute: (name: string) => void attributes.delete(name),
  }
}

const blocked = () => {
  throw new Error('SecurityError')
}

describe('theme choice', () => {
  it('accepts the three choices and falls back to system', () => {
    expect(parseThemeChoice('light')).toBe('light')
    expect(parseThemeChoice('dark')).toBe('dark')
    expect(parseThemeChoice('system')).toBe('system')
    for (const value of [null, undefined, '', 'Dark', 'sepia', 1]) expect(parseThemeChoice(value)).toBe('system')
  })

  it('defaults to system when nothing or an invalid value is stored', () => {
    expect(readStoredTheme(() => memoryStorage())).toBe('system')
    expect(readStoredTheme(() => memoryStorage('sepia'))).toBe('system')
  })

  it('remembers the stored choice', () => {
    const storage = memoryStorage()
    storeTheme('dark', () => storage)
    expect(readStoredTheme(() => storage)).toBe('dark')
    storeTheme('system', () => storage)
    expect(readStoredTheme(() => storage)).toBe('system')
  })

  it('survives storage that cannot be reached, read or written', () => {
    const failing = () => ({ getItem: blocked, setItem: blocked })
    expect(readStoredTheme(blocked)).toBe('system')
    expect(readStoredTheme(failing)).toBe('system')
    expect(() => storeTheme('dark', blocked)).not.toThrow()
    expect(() => storeTheme('dark', failing)).not.toThrow()
    // no window at all, as in this test environment
    expect(readStoredTheme()).toBe('system')
  })

  it('forces light and dark through data-theme and removes it for system', () => {
    const root = fakeRoot()
    applyTheme('dark', root)
    expect(root.getAttribute('data-theme')).toBe('dark')
    expect(appliedTheme(root)).toBe('dark')
    applyTheme('light', root)
    expect(root.getAttribute('data-theme')).toBe('light')
    applyTheme('system', root)
    expect(root.getAttribute('data-theme')).toBeNull()
    expect(appliedTheme(root)).toBe('system')
  })
})
