import { useEffect, useState, type FormEvent } from 'react'
import { NavLink, Outlet, ScrollRestoration, useLocation, useNavigate, useSearchParams } from 'react-router'
import { ButtonLink } from '../components/Button'
import { Icon } from '../components/Layout'
import { useAuth } from '../auth/auth-context'
import { appliedTheme, applyTheme, storeTheme, type ThemeChoice } from './theme'
import { ThemeToggle } from './ThemeToggle'
import './shell.css'

const NAV = [
  { to: '/', label: 'Overview', short: 'Home', icon: 'overview', end: true },
  { to: '/library', label: 'Library', short: 'Library', icon: 'library', end: false },
  { to: '/inventory', label: 'Inventory', short: 'Stock', icon: 'inventory', end: false },
  { to: '/lab', label: 'Brewing Lab', short: 'Lab', icon: 'lab', end: false },
  { to: '/journal', label: 'Sensory Journal', short: 'Journal', icon: 'journal', end: false },
  { to: '/explore', label: 'Exploration', short: 'Explore', icon: 'explore', end: false },
  { to: '/intelligence', label: 'Intelligence', short: 'Insights', icon: 'intel', end: false },
  { to: '/roasters', label: 'Roasters', short: 'Roasters', icon: 'roasters', end: false },
  { to: '/wishlist', label: 'Wishlist', short: 'Wishlist', icon: 'wishlist', end: false },
] as const

const PREVIEW = import.meta.env.VITE_BEANLOG_PREVIEW === '1'

function SearchForm({ id }: { id: string }) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const location = useLocation()
  const current = location.pathname === '/search' ? (params.get('q') ?? '') : ''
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
      />
    </form>
  )
}

function AccountLink({ compact = false }: { compact?: boolean }) {
  const { state } = useAuth()
  const label = state.account.display_name || state.account.email
  return (
    <NavLink to="/account" className={compact ? 'account-link account-link--compact' : 'account-link'} aria-label={`Account: ${label}`}>
      <span className="account-link__initial" aria-hidden="true">{label.slice(0, 1).toUpperCase()}</span>
      {!compact && <span className="account-link__name">{label}</span>}
    </NavLink>
  )
}

export function AppShell() {
  const { pathname } = useLocation()
  const [theme, setTheme] = useState(() => appliedTheme(document.documentElement))
  function chooseTheme(choice: ThemeChoice) {
    applyTheme(choice, document.documentElement)
    storeTheme(choice)
    setTheme(choice)
  }
  // The mobile tab bar scrolls sideways: keep the current section in view.
  useEffect(() => {
    document.querySelector('.tabbar__link.active')?.scrollIntoView({ inline: 'center', block: 'nearest' })
  }, [pathname])
  return (
    <div className="shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <aside className="rail" aria-label="Primary">
        <NavLink to="/" className="wordmark" aria-label="BeanLog, overview">
          <span className="wordmark__name">BeanLog</span>
          <span className="wordmark__sub">Coffee archive</span>
        </NavLink>
        <SearchForm id="rail-search" />
        <ButtonLink to="/library/new" variant="secondary" className="rail__add">
          <Icon name="plus" size={16} /> Add coffee
        </ButtonLink>
        <nav className="rail__nav" aria-label="Sections">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className="rail__link">
              <Icon name={item.icon} size={17} />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <AccountLink />
        <ThemeToggle value={theme} onChange={chooseTheme} className="theme-toggle--rail" />
        {PREVIEW && (
          <p className="rail__preview">
            Preview environment. All records are fictional demonstration data in an isolated database.
          </p>
        )}
      </aside>

      <header className="topbar">
        <NavLink to="/" className="wordmark wordmark--compact" aria-label="BeanLog, overview">
          <span className="wordmark__name">BeanLog</span>
        </NavLink>
        <SearchForm id="top-search" />
        <ButtonLink to="/library/new" variant="secondary" size="sm" aria-label="Add coffee">
          <Icon name="plus" size={16} />
          <span className="topbar__add-label">Add</span>
        </ButtonLink>
        <AccountLink compact />
      </header>

      <main id="main" className="main" tabIndex={-1}>
        {PREVIEW && <p className="preview-strip">Preview · demonstration data</p>}
        <Outlet />
        <ThemeToggle value={theme} onChange={chooseTheme} className="theme-toggle--page" />
      </main>

      <nav className="tabbar" aria-label="Sections">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className="tabbar__link">
            <Icon name={item.icon} size={20} />
            <span aria-hidden="true">{item.short}</span>
            <span className="visually-hidden">{item.label}</span>
          </NavLink>
        ))}
      </nav>
      <ScrollRestoration />
    </div>
  )
}
