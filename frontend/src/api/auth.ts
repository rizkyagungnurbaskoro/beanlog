import { request } from './client'

const AUTH = '/api/v1/auth'

export interface AuthState {
  account: { public_id: string; email: string; display_name: string | null }
  workspace: { public_id: string; name: string; role: 'owner' }
  session: { public_id: string; client: 'web' | 'mobile'; device_label?: string | null; current?: boolean }
}

export interface DeviceSession {
  public_id: string
  client: 'web' | 'mobile'
  device_label: string | null
  created_at: string
  last_seen_at: string
  expires_at: string
  current: boolean
}

export interface AuthConfig {
  registration: 'closed' | 'invite'
  password_min_length: number
}

export const auth = {
  config: () => request<AuthConfig>(`${AUTH}/config`),
  session: () => request<AuthState>(`${AUTH}/session`),
  login: (email: string, password: string) =>
    request<AuthState>(`${AUTH}/login`, { method: 'POST', body: { email, password, client: 'web', device_label: deviceLabel() } }),
  register: (email: string, password: string, invite_code: string, display_name?: string) =>
    request<AuthState['account']>(`${AUTH}/register`, {
      method: 'POST',
      body: { email, password, invite_code, display_name: display_name || undefined },
    }),
  redeemRecovery: (token: string, new_password: string) =>
    request<void>(`${AUTH}/recovery/redeem`, { method: 'POST', body: { token, new_password } }),
  logout: () => request<void>(`${AUTH}/logout`, { method: 'POST' }),
  logoutAll: () => request<void>(`${AUTH}/logout-all`, { method: 'POST' }),
  sessions: () => request<DeviceSession[]>(`${AUTH}/sessions`),
  revoke: (publicId: string) => request<void>(`${AUTH}/sessions/${encodeURIComponent(publicId)}`, { method: 'DELETE' }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>(`${AUTH}/password`, { method: 'POST', body: { current_password, new_password } }),
}

/** A coarse, non-identifying label ("Safari on macOS") so the owner can tell devices apart. */
export function deviceLabel(ua: string = typeof navigator === 'undefined' ? '' : navigator.userAgent): string {
  const browser = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'Browser'
  const os = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Mac OS X/.test(ua) ? 'macOS' : /Windows/.test(ua) ? 'Windows' : /Linux/.test(ua) ? 'Linux' : ''
  return os ? `${browser} on ${os}` : browser
}
