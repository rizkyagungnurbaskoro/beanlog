// Mirrors the server policy (backend/app/identity/passwords.py) so people see the rules
// before submitting. The server stays the authority: it also blocks common passwords.

export const DEFAULT_MIN_LENGTH = 12

export const PASSWORD_RULES = (minLength: number) =>
  `At least ${minLength} characters, no other rules. A passphrase of a few unrelated words works well. Very common passwords and your own email are refused.`

export function passwordProblem(password: string, minLength: number, email?: string): string | null {
  const pw = password.normalize('NFC')
  if (pw.length < minLength) return `Use at least ${minLength} characters (now ${pw.length}).`
  if (!pw.trim()) return 'The password cannot be blank.'
  if (email && pw.toLowerCase() === email.trim().toLowerCase()) return 'The password cannot be your email.'
  return null
}

/** Read and remove a one-time value (`invite` or `recovery`) from the address, so a shared
 *  screenshot or a browser history entry does not keep it. Accepts `#invite=...` (preferred:
 *  never sent to a server) and `?invite=...`. */
export function takeLinkValue(name: 'invite' | 'recovery'): string {
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const query = new URLSearchParams(window.location.search)
  const value = (hash.get(name) ?? query.get(name) ?? '').trim()
  if (hash.has(name) || query.has(name)) {
    hash.delete(name)
    query.delete(name)
    const search = query.toString()
    const frag = hash.toString()
    window.history.replaceState(null, '', `${window.location.pathname}${search ? `?${search}` : ''}${frag ? `#${frag}` : ''}`)
  }
  return value
}
