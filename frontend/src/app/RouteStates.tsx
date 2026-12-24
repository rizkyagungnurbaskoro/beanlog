import { isRouteErrorResponse, Link, useRouteError } from 'react-router'
import { PageHeader } from '../components/Layout'

export function NotFound() {
  return (
    <PageHeader eyebrow="Not found" title="This page does not exist" actions={<Link className="link" to="/">Go to the overview</Link>}>
      The address may be mistyped, or the record was removed.
    </PageHeader>
  )
}

export function RouteError() {
  const error = useRouteError()
  const message = isRouteErrorResponse(error) ? `${error.status} ${error.statusText}` : 'An unexpected error occurred.'
  return (
    <main style={{ padding: 32 }}>
      <PageHeader eyebrow="Route error" title="Something went wrong" actions={<Link className="link" to="/">Back to the overview</Link>}>
        {message}
      </PageHeader>
    </main>
  )
}
