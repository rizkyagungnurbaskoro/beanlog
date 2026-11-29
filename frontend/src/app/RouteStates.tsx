import { isRouteErrorResponse, Link, useRouteError } from 'react-router'
import { EmptyState } from '../components/States'

export function NotFound() {
  return (
    <EmptyState title="This page does not exist" action={<Link className="link" to="/">Go to the overview</Link>}>
      The address may be mistyped, or the record was removed.
    </EmptyState>
  )
}

export function RouteError() {
  const error = useRouteError()
  const message = isRouteErrorResponse(error) ? `${error.status} ${error.statusText}` : 'An unexpected error occurred.'
  return (
    <main style={{ padding: 32 }}>
      <EmptyState title="Something went wrong" action={<Link className="link" to="/">Back to the overview</Link>}>
        {message}
      </EmptyState>
    </main>
  )
}
