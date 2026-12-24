/**
 * Device-only theme choice. "system" leaves <html> without data-theme, so the
 * colour scheme follows prefers-color-scheme; "light" and "dark" force it
 * (see styles/tokens.css). Storage may be blocked, so every access is guarded.
 */
export const THEME_CHOICES = ['system', 'light', 'dark'] as const
export type ThemeChoice = (typeof THEME_CHOICES)[number]

export const THEME_STORAGE_KEY = 'beanlog.theme'

type ThemeStorage = Pick<Storage, 'getItem' | 'setItem'>
type ThemeRoot = Pick<Element, 'getAttribute' | 'setAttribute' | 'removeAttribute'>

// A getter, because merely reading window.localStorage can throw.
const deviceStorage = (): ThemeStorage => window.localStorage

export function parseThemeChoice(value: unknown): ThemeChoice {
  return THEME_CHOICES.find((choice) => choice === value) ?? 'system'
}

export function readStoredTheme(storage: () => ThemeStorage = deviceStorage): ThemeChoice {
  try {
    return parseThemeChoice(storage().getItem(THEME_STORAGE_KEY))
  } catch {
    return 'system'
  }
}

export function storeTheme(choice: ThemeChoice, storage: () => ThemeStorage = deviceStorage): void {
  try {
    storage().setItem(THEME_STORAGE_KEY, choice)
  } catch {
    // Blocked or full storage: the choice still applies until the page is reloaded.
  }
}

export function applyTheme(choice: ThemeChoice, root: ThemeRoot): void {
  if (choice === 'system') root.removeAttribute('data-theme')
  else root.setAttribute('data-theme', choice)
}

/** The choice in effect now, which outlives a failed write to storage. */
export function appliedTheme(root: ThemeRoot): ThemeChoice {
  return parseThemeChoice(root.getAttribute('data-theme'))
}
