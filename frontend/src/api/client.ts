// Small typed HTTP layer. Requests go to same-origin `/api` (Vite proxies to
// FastAPI in development), so no CORS configuration is needed.

export interface FieldError {
  in: string
  field: string
  code: string
  message: string
}

export type ErrorKind = 'network' | 'not_found' | 'conflict' | 'validation' | 'busy' | 'too_large' | 'unsupported' | 'server'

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
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 413) return 'too_large'
  if (status === 415) return 'unsupported'
  if (status === 422) return 'validation'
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
  const detail = typeof b.detail === 'string' ? b.detail : defaultMessage(status)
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

export const NETWORK_MESSAGE = 'Could not reach the BeanLog server. Check that the backend is running.'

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

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers }
  let body: BodyInit | undefined
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  let response: Response
  try {
    response = await fetch(path, { method: options.method ?? 'GET', headers, body, signal: options.signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', NETWORK_MESSAGE)
  }
  if (response.status === 204) return undefined as T
  const parsed = safeJson(await response.text())
  if (!response.ok) throw parseError(response.status, parsed)
  return parsed as T
}

/** Raw-body upload through XHR so the UI can show real upload progress. */
export function uploadFile<T>(path: string, file: Blob, onProgress?: (fraction: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', path)
    xhr.setRequestHeader('Content-Type', file.type)
    xhr.setRequestHeader('Accept', 'application/json')
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total)
    }
    xhr.onerror = () => reject(new ApiError(0, 'network_error', NETWORK_MESSAGE))
    xhr.onload = () => {
      const parsed = safeJson(xhr.responseText)
      if (xhr.status >= 200 && xhr.status < 300) resolve(parsed as T)
      else reject(parseError(xhr.status, parsed))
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
