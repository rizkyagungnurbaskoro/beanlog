import { download, request, uploadFile } from './client'

// Data export and account deletion (closed beta). Shapes follow the backend contract
// agreed for the beta: GET /api/v1/account/export, DELETE /api/v1/account {password}.
export const account = {
  export: (format: 'json' | 'zip' = 'json') => download(format === 'zip' ? '/api/v1/account/export?format=zip' : '/api/v1/account/export'),
  remove: (password: string) => request<void>('/api/v1/account', { method: 'DELETE', body: { password } }),
}

/** Sent with feedback so the operator knows which build reported it. */
export const APP_VERSION = '0.1.0-beta'

export type FeedbackKind = 'bug' | 'idea' | 'other'

export interface FeedbackInput {
  kind: FeedbackKind
  message: string
  app: 'web'
  app_version: string
  platform: string
}

export const feedback = {
  submit: (input: FeedbackInput) => request<{ id: string }>('/api/v1/feedback', { method: 'POST', body: input }),
  attachScreenshot: (id: string, file: Blob) => uploadFile<void>(`/api/v1/feedback/${id}/screenshot`, file),
}

/** A coarse platform string that satisfies the server's pattern (letters, digits, space . + _ ( ) / -). */
export function platformLabel(ua: string = typeof navigator === 'undefined' ? '' : navigator.userAgent): string {
  const browser = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'Browser'
  const os = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Mac OS X/.test(ua) ? 'macOS' : /Windows/.test(ua) ? 'Windows' : /Linux/.test(ua) ? 'Linux' : ''
  return os ? `${browser} on ${os}` : browser
}
