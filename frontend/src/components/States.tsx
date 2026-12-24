import type { ReactNode } from 'react'
import { ApiError, errorMessage } from '../api/client'
import { Button } from './Button'

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <section className="empty">
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {action}
    </section>
  )
}

export function ErrorState({ error, onRetry, title }: { error: unknown; onRetry?: () => void; title?: string }) {
  const notFound = error instanceof ApiError && error.kind === 'not_found'
  return (
    <section className="error-state" role="alert">
      <h2>{title ?? (notFound ? 'Not found' : 'Could not load this')}</h2>
      <p>{notFound ? 'It may have been deleted, or the link is wrong.' : errorMessage(error)}</p>
      {onRetry && !notFound && (
        <Button size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </section>
  )
}

/** Saved data whose refresh failed. It stays on screen, so the retry is offered whatever went wrong. */
export function StaleNotice({ title, error, onRetry }: { title: string; error: unknown; onRetry: () => void }) {
  return (
    <div className="stale-notice" role="alert">
      <p>
        <strong>{title}.</strong>{' '}
        {error instanceof ApiError && error.kind === 'not_found'
          ? 'The server can’t find it any more. Try again, or reload the page.'
          : errorMessage(error)}
      </p>
      <Button onClick={onRetry}>Try again</Button>
    </div>
  )
}

export function Skeleton({ height = 16, width = '100%' }: { height?: number | string; width?: number | string }) {
  return <div className="skeleton" style={{ height, width }} aria-hidden="true" />
}

export function LoadingRows({ rows = 4, label = 'Loading' }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-live="polite" style={{ display: 'grid', gap: 12 }}>
      <span className="visually-hidden">{label}…</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} height={44} />
      ))}
    </div>
  )
}
