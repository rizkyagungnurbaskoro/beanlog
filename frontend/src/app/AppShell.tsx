import { useCallback, useState, type FormEvent } from 'react'
import { flushSync } from 'react-dom'
import { Link, NavLink, Outlet, ScrollRestoration, useLocation, useMatches, useNavigate, useSearchParams } from 'react-router'
import { ButtonLink } from '../components/Button'
import { Icon } from '../components/Layout'
import { useAuth } from '../auth/auth-context'
import { COFFEE_PAGES, SECTIONS, sectionFor } from './sections'
import { appliedTheme, applyTheme, storeTheme, type ThemeChoice } from './theme'
import { ThemeToggle } from './ThemeToggle'
import './shell.css'

const PREVIEW = import.meta.env.VITE_BEANLOG_PREVIEW === '1'

/** The pattern of the matched route, such as `/bags/:bagId` (see routes.tsx). */
function useRoutePath(): string {
  const handle = useMatches().at(-1)?.handle as { path?: string } | undefined
  return handle?.path ?? '*'
}

function SearchForm({ id, onClose }: { id: string; onClose: () => void }) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const current = useRoutePath() === '/search' ? (params.get('q') ?? '') : ''
  const [value, setValue] = useState(current)
  const [lastCurrent, setLastCurrent] = useState(current)
  if (current !== lastCurrent) {
    setLastCurrent(current)
    setValue(current)
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    const q = value.trim()
    if (q) navigate(`/search?q=${encodeURIComponent(q)}`)
  }
  return (
    <form role="search" className="shell-search" onSubmit={submit}>
      <label htmlFor={id} className="visually-hidden">
        Search coffees and roasters
      </label>
      <Icon name="search" size={16} />
      <input
        id={id}
        className="shell-search__input"
        type="search"
        placeholder="Search coffees, roasters, notes"
        value={value}
        maxLength={100}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Escape') return
          // A search field would also clear itself; the draft is kept.
          e.preventDefault()
          onClose()
        }}
      />
    </form>
  )
}

function AccountLink() {
  const { state } = useAuth()
  const label = state.account.display_name || state.account.email
  return (
    <NavLink to="/account" className="account-link" aria-label={`Account: ${label}`}>
      <span className="account-link__initial" aria-hidden="true">{label.slice(0, 1).toUpperCase()}</span>
    </NavLink>
  )
}

function SectionNav({ className }: { className: string }) {
  const routePath = useRoutePath()
  const current = sectionFor(routePath)
  return (
    <nav className={className} aria-label="Sections">
      {SECTIONS.map((section) => (
        <Link
          key={section.to}
          to={section.to}
          className="section-link"
          aria-current={section === current ? (routePath === section.to ? 'page' : 'true') : undefined}
        >
          {section.label}
        </Link>
      ))}
    </nav>
  )
}

export function AppShell() {
  const { pathname, key } = useLocation()
  const routePath = useRoutePath()
  const [theme, setTheme] = useState(() => appliedTheme(document.documentElement))
  function chooseTheme(choice: ThemeChoice) {
    applyTheme(choice, document.documentElement)
    storeTheme(choice)
    setTheme(choice)
  }
  // Search opens under the header. Each new page starts closed, except the results
  // page, which has no field of its own. The button can close it anywhere, and a
  // results entry closed that way stays closed when Back or Forward returns to it.
  const onResults = routePath === '/search'
  const [searchOpen, setSearchOpen] = useState(onResults)
  const [searchPath, setSearchPath] = useState(pathname)
  const [closedEntries, setClosedEntries] = useState<ReadonlySet<string>>(() => new Set())
  if (searchPath !== pathname) {
    setSearchPath(pathname)
    setSearchOpen(onResults && !closedEntries.has(key))
  }
  function showSearch(open: boolean) {
    setSearchOpen(open)
    if (!onResults) return
    const next = new Set(closedEntries)
    if (open) next.delete(key)
    else next.add(key)
    setClosedEntries(next)
  }
  function toggleSearch() {
    // The field must be shown before it can take focus.
    flushSync(() => showSearch(!searchOpen))
    if (!searchOpen) document.getElementById('shell-search')?.focus()
  }
  function closeSearch() {
    showSearch(false)
    document.getElementById('search-toggle')?.focus()
  }
  // The phone header is sticky, so anchors such as "Skip to content" must stop below it.
  // Its height changes when search opens or the controls wrap (see shell.css).
  // A ref callback, not an effect: on a fresh load of /inventory#main the height
  // must be set before ScrollRestoration, further down the tree, scrolls there.
  const measureHeader = useCallback((header: HTMLElement) => {
    const measure = () => document.documentElement.style.setProperty('--header-height', `${header.offsetHeight}px`)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(header)
    return () => observer.disconnect()
  }, [])
  // These two have no header links of their own, so the shell still offers them.
  const coffeePages = routePath === '/roasters' || routePath === '/wishlist'
  return (
    <div className="shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="site-header" ref={measureHeader}>
        <div className="site-header__row">
          <Link to="/" className="wordmark" aria-label="BeanLog, shelf">
            BeanLog
          </Link>
          <SectionNav className="site-header__nav" />
          <div className="site-header__tools">
            <button
              type="button"
              id="search-toggle"
              className="header-button"
              aria-label="Search"
              aria-expanded={searchOpen}
              aria-controls="search-panel"
              onClick={toggleSearch}
            >
              <Icon name="search" />
            </button>
            {/* Next to its button for the tab order, and always mounted so a draft survives closing. */}
            <div id="search-panel" className="site-header__search" hidden={!searchOpen}>
              <SearchForm id="shell-search" onClose={closeSearch} />
            </div>
            <ThemeToggle value={theme} onChange={chooseTheme} />
            <AccountLink />
            <ButtonLink to="/library/new" className="header-add" aria-label="Add coffee">
              <Icon name="plus" size={16} />
              <span className="header-add__label">Add coffee</span>
            </ButtonLink>
          </div>
        </div>
      </header>

      <main id="main" className="main" tabIndex={-1}>
        {PREVIEW && (
          <p className="preview-strip">
            Preview environment. All records are fictional demonstration data in an isolated database.
          </p>
        )}
        {coffeePages && (
          <nav className="sub-nav section-pages" aria-label={COFFEE_PAGES.label}>
            {COFFEE_PAGES.links.map((link) => (
              <Link key={link.to} to={link.to} aria-current={link.to === routePath ? 'page' : undefined}>
                {link.label}
              </Link>
            ))}
          </nav>
        )}
        <Outlet />
      </main>

      <SectionNav className="tabbar" />
      <ScrollRestoration />
    </div>
  )
}
