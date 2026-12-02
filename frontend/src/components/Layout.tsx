import type { ReactNode } from 'react'
import { Button } from './Button'

export function PageHeader({
  title,
  eyebrow,
  children,
  actions,
}: {
  title: ReactNode
  eyebrow?: ReactNode
  children?: ReactNode
  actions?: ReactNode
}) {
  return (
    <header className="page-header">
      <div className="page-header__text">
        {eyebrow && <p className="page-header__eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {children && <div className="page-header__lede">{children}</div>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </header>
  )
}

export function Pagination({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
}) {
  if (total <= limit && offset === 0) return null
  const from = total === 0 ? 0 : offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <nav className="pagination" aria-label="Pagination">
      <span className="num">
        {from}–{to} of {total}
      </span>
      <span className="pagination__buttons">
        <Button size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </Button>
        <Button size="sm" disabled={to >= total} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </span>
    </nav>
  )
}

type IconName = 'overview' | 'library' | 'inventory' | 'roasters' | 'wishlist' | 'search' | 'plus' | 'heart' | 'grid' | 'list' | 'close' | 'star' | 'lab' | 'journal' | 'explore' | 'intel'

const PATHS: Record<IconName, ReactNode> = {
  overview: <path d="M3 3h6v8H3zM11 3h6v4h-6zM11 9h6v8h-6zM3 13h6v4H3z" />,
  library: <path d="M3 3h4v14H3zM8.5 3h4v14h-4zM14 4l3.2-.8 2.6 13.6-3.2.8z" />,
  inventory: <path d="M5 6h10l-1 11H6zM7.5 6V4.5a2.5 2.5 0 0 1 5 0V6" />,
  roasters: <path d="M4 17V8l6-4 6 4v9zM8 17v-5h4v5" />,
  wishlist: <path d="M10 16.5 4.2 10.8a3.3 3.3 0 0 1 4.7-4.7L10 7.2l1.1-1.1a3.3 3.3 0 0 1 4.7 4.7z" />,
  search: <path d="M8.5 14a5.5 5.5 0 1 1 0-11 5.5 5.5 0 0 1 0 11zM12.5 12.5 17 17" />,
  plus: <path d="M10 4v12M4 10h12" />,
  heart: <path d="M10 16.5 4.2 10.8a3.3 3.3 0 0 1 4.7-4.7L10 7.2l1.1-1.1a3.3 3.3 0 0 1 4.7 4.7z" />,
  grid: <path d="M3 3h6v6H3zM11 3h6v6h-6zM3 11h6v6H3zM11 11h6v6h-6z" />,
  list: <path d="M3 5h14M3 10h14M3 15h14" />,
  close: <path d="M5 5l10 10M15 5 5 15" />,
  lab: <path d="M7.5 3h5M8.5 3v5L4 15.5A1 1 0 0 0 4.9 17h10.2a1 1 0 0 0 .9-1.5L11.5 8V3M6 12.5h8" />,
  journal: <path d="M5 3h9a1 1 0 0 1 1 1v13H6a1 1 0 0 1-1-1zM5 15.5A1.5 1.5 0 0 1 6.5 14H15M8 7h4" />,
  explore: <path d="M10 17.5s5-4.6 5-8.5a5 5 0 0 0-10 0c0 3.9 5 8.5 5 8.5zM10 10.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z" />,
  intel: <path d="M3 16.5h14M5 16.5v-5M9 16.5V7M13 16.5v-8M17 16.5V4" />,
  star: <path d="m10 3 2.1 4.4 4.9.6-3.6 3.3.9 4.8L10 13.8 5.7 16.1l.9-4.8L3 8l4.9-.6z" />,
}

export function Icon({ name, filled = false, size = 18 }: { name: IconName; filled?: boolean; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  )
}
