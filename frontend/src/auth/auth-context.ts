import { createContext, useContext } from 'react'
import type { AuthState } from '../api/auth'

export interface AuthContextValue {
  state: AuthState
  signOut: () => Promise<void>
  signOutEverywhere: () => Promise<void>
  /** The server already ended the session (account deleted): forget it locally without calling the API. */
  endSession: () => void
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth outside AuthProvider')
  return value
}
