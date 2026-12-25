// Small typed HTTP layer. Requests go to same-origin `/api` (Vite proxies to
// FastAPI in development), so no CORS configuration is needed. Every request carries the
// CSRF header and the HttpOnly session cookies; an expired access token is refreshed once
// (shared across tabs) and the request retried.

import { announce, CSRF_HEADER, identityEpoch, refreshSession } from '../auth/session'

export interface FieldError {
  in: string
  field: string
  code: string
  message: string
}

export type ErrorKind =
  | 'network' | 'unauthorized' | 'forbidden' | 'not_found' | 'conflict' | 'validation' | 'busy' | 'too_large' | 'unsupported' | 'rate_limited' | 'server'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fieldErrors: FieldError[]
  readonly kind: ErrorKind

  constructor(status: number, code: string, detail: string, fieldErrors: FieldError[] = [], kind?: ErrorKind) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fieldErrors = fieldErrors
    this.kind = kind ?? kindOf(status)
  }

  /** Outcome unknown or nothing stored: safe to resend unchanged with the same idempotency key.
   *  'network' also covers gateway errors (502/504, body-less 5xx from the dev proxy). */
  get retryable(): boolean {
    return this.kind === 'busy' || this.kind === 'network'
  }

  fieldMessage(field: string): string | undefined {
    return this.fieldErrors.find((e) => e.field === field)?.message
  }
}

function kindOf(status: number): ErrorKind {
  if (status === 0 || status === 502 || status === 504) return 'network'
  if (status === 401) return 'unauthorized'
  if (status === 403) return 'forbidden'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 413) return 'too_large'
  if (status === 415) return 'unsupported'
  if (status === 422) return 'validation'
  if (status === 429) return 'rate_limited'
  if (status === 503) return 'busy'
  return 'server'
}

interface ErrorBody {
  detail?: unknown
  code?: unknown
  errors?: unknown
}

function parseError(status: number, body: unknown): ApiError {
  const b = (typeof body === 'object' && body !== null ? body : {}) as ErrorBody
  // 5xx text is for the operator's log, not for people: always show the plain message.
  const detail = typeof b.detail === 'string' && status < 500 ? b.detail : defaultMessage(status)
  const code = typeof b.code === 'string' ? b.code : `http_${status}`
  const errors = Array.isArray(b.errors) ? (b.errors as FieldError[]) : []
  // A 5xx without our JSON error body came from a proxy, not from BeanLog: the request may
  // or may not have been processed, so treat it like a lost response.
  const fromProxy = status >= 500 && typeof b.code !== 'string'
  return new ApiError(status, code, fromProxy ? NETWORK_MESSAGE : detail, errors, fromProxy && status !== 503 ? 'network' : undefined)
}

function defaultMessage(status: number): string {
  if (status === 503) return 'The database is busy. Try again in a moment.'
  if (status >= 500) return 'The server could not complete the request.'
  return `Request failed (${status}).`
}

export const NETWORK_MESSAGE = 'Could not reach BeanLog. Check your connection and try again.'

export type Query = Record<string, string | number | boolean | null | undefined>

export function withQuery(path: string, query?: Query): string {
  if (!query) return path
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue
    params.set(key, String(value))
  }
  const qs = params.toString()
  return qs ? `${path}?${qs}` : path
}

interface RequestOptions {
  method?: string
  body?: unknown
  headers?: Record<string, string>
  signal?: AbortSignal
}

function safeJson(text: string): unknown {
  if (!text) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

// These answer 401 for wrong credentials or a dead refresh token: never refresh-and-retry them.
const NO_RECOVERY = ['/api/v1/auth/login', '/api/v1/auth/refresh', '/api/v1/auth/logout', '/api/v1/auth/register', '/api/v1/auth/recovery']

/** After a 401: refresh and retry when the access token merely expired; otherwise the
 *  session is over (revoked, signed out elsewhere, disabled) and the app shows sign-in. */
async function recover(status: number, code: string, path: string, startedIn: number): Promise<boolean> {
  if (status !== 401 || NO_RECOVERY.some((p) => path.startsWith(p))) return false
  if (code === 'access_expired') return (await refreshSession()) && identityEpoch() === startedIn
  announce({ type: 'signed-out' })
  return false
}

export async function request<T>(path: string, options: RequestOptions = {}, retried = false): Promise<T> {
  const startedIn = identityEpoch()
  const headers: Record<string, string> = { Accept: 'application/json', ...CSRF_HEADER, ...options.headers }
  let body: BodyInit | undefined
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  let response: Response
  try {
    response = await fetch(path, { method: options.method ?? 'GET', headers, body, signal: options.signal, credentials: 'same-origin' })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', NETWORK_MESSAGE)
  }
  if (response.status === 204) return undefined as T
  const parsed = safeJson(await response.text())
  if (!response.ok) {
    const error = parseError(response.status, parsed)
    if (!retried && (await recover(error.status, error.code, path, startedIn))) return request<T>(path, options, true)
    throw error
  }
  return parsed as T
}

/** GET a file (an export). Same session handling as `request`; the body is returned as a Blob. */
export async function download(path: string, retried = false): Promise<{ blob: Blob; filename: string | null }> {
  const startedIn = identityEpoch()
  let response: Response
  try {
    response = await fetch(path, { headers: { ...CSRF_HEADER }, credentials: 'same-origin' })
  } catch {
    throw new ApiError(0, 'network_error', NETWORK_MESSAGE)
  }
  if (!response.ok) {
    const error = parseError(response.status, safeJson(await response.text()))
    if (!retried && (await recover(error.status, error.code, path, startedIn))) return download(path, true)
    throw error
  }
  const match = /filename="?([^";]+)"?/.exec(response.headers.get('Content-Disposition') ?? '')
  return { blob: await response.blob(), filename: match ? match[1] : null }
}

/** Raw-body upload through XHR so the UI can show real upload progress. */
export function uploadFile<T>(
  path: string,
  file: Blob,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
  retried = false,
): Promise<T> {
  const startedIn = identityEpoch()
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const stopped = () => new DOMException('The upload was stopped.', 'AbortError')
    if (signal?.aborted) return reject(stopped())
    // Rejects by itself too: while a session is being recovered the request has already
    // finished, so aborting it says nothing.
    signal?.addEventListener('abort', () => {
      reject(stopped())
      xhr.abort()
    }, { once: true })
    xhr.open('POST', path)
    xhr.setRequestHeader('Content-Type', file.type)
    xhr.setRequestHeader('Accept', 'application/json')
    xhr.setRequestHeader('X-BeanLog-CSRF', CSRF_HEADER['X-BeanLog-CSRF'])
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total)
    }
    xhr.onerror = () => reject(new ApiError(0, 'network_error', NETWORK_MESSAGE))
    xhr.onload = () => {
      const parsed = safeJson(xhr.responseText)
      if (xhr.status >= 200 && xhr.status < 300) return resolve(parsed as T)
      const error = parseError(xhr.status, parsed)
      // an upload rejected for an expired token stored nothing: safe to send again once
      if (retried) return reject(error)
      void recover(error.status, error.code, path, startedIn).then((ok) => {
        // A refresh that ended the session is a sign-out, not the expired token the upload met.
        const ended = error.code === 'access_expired' && identityEpoch() !== startedIn
        if (!ok) return reject(ended ? new ApiError(401, 'session_ended', error.message) : error)
        onProgress?.(0) // the replacement request has sent nothing yet
        uploadFile<T>(path, file, onProgress, signal, true).then(resolve, reject)
      })
    }
    xhr.send(file)
  })
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'validation' && error.fieldErrors.length > 0 && error.message === 'Validation failed') {
      return 'Some fields need attention.'
    }
    return error.message
  }
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}
