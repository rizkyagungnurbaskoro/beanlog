import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { auth, type AuthState } from '../api/auth'
import { ApiError } from '../api/client'
import { ErrorState } from '../components/States'
import { usePendingUpload } from '../features/photos/pendingUpload'
import { PhotoSignIn } from '../features/photos/PhotoSignIn'
import { AuthContext } from './auth-context'
import { announce, isLeaving, markRefreshed, onAuthNotice, setLeaving, startProactiveRefresh } from './session'
import { SignInPage } from './SignInPage'

const SESSION_KEY = ['auth', 'session'] as const
const isSession = (key: readonly unknown[]) => key[0] === SESSION_KEY[0] && key[1] === SESSION_KEY[1]

/** Gate for the whole app. Signed out → the sign-in screen; nothing workspace-owned is
 *  fetched or cached without a session. Every change of identity (sign in, sign out,
 *  another account in another tab) drops the entire query cache, so no record of one
 *  account can be shown to another. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const session = useQuery({
    queryKey: SESSION_KEY,
    queryFn: async (): Promise<AuthState | null> => {
      try {
        return await auth.session()
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null
        throw e
      }
    },
    staleTime: 60_000,
    retry: (count, e) => e instanceof ApiError && e.retryable && count < 2,
  })
  const account = session.data?.account.public_id ?? null
  const accountRef = useRef(account)
  const [expired, setExpired] = useState(false)
  useEffect(() => {
    accountRef.current = account
  }, [account])

  // Drop every cached record (and in-flight read) of the previous identity. The session
  // query itself stays registered, because this component observes it: it is overwritten.
  const forgetData = useCallback(() => {
    const others = { predicate: (q: { queryKey: readonly unknown[] }) => !isSession(q.queryKey) }
    void qc.cancelQueries(others)
    qc.removeQueries(others)
    qc.getMutationCache().clear()
  }, [qc])
  const reset = useCallback(
    (next: AuthState | null) => {
      forgetData()
      qc.setQueryData(SESSION_KEY, next)
    },
    [qc, forgetData],
  )

  useEffect(
    () =>
      onAuthNotice((notice, local) => {
        if (notice.type === 'signed-out') {
          if (accountRef.current !== null) {
            if (!isLeaving()) setExpired(true)
            reset(null)
          }
        } else if (!local && notice.account !== accountRef.current) {
          // another tab signed in (possibly as someone else): the cookie is shared, so follow it
          forgetData()
          void qc.invalidateQueries({ queryKey: SESSION_KEY })
        }
      }),
    [qc, reset, forgetData],
  )

  useEffect(() => (account ? startProactiveRefresh() : undefined), [account])

  const signOut = useCallback(async () => {
    setLeaving(true)
    try {
      await auth.logout()
    } finally {
      announce({ type: 'signed-out' })
      reset(null)
    }
  }, [reset])
  const signOutEverywhere = useCallback(async () => {
    setLeaving(true)
    try {
      await auth.logoutAll()
    } catch (e) {
      setLeaving(false)
      throw e
    }
    announce({ type: 'signed-out' })
    reset(null)
  }, [reset])
  const endSession = useCallback(() => {
    setLeaving(true)
    announce({ type: 'signed-out' })
    reset(null)
  }, [reset])

  const onSignedIn = useCallback(
    (state: AuthState) => {
      setLeaving(false)
      setExpired(false)
      markRefreshed()
      reset(state)
      announce({ type: 'signed-in', account: state.account.public_id })
    },
    [reset],
  )

  const value = useMemo(
    () => (session.data ? { state: session.data, signOut, signOutEverywhere, endSession } : null),
    [session.data, signOut, signOutEverywhere, endSession],
  )

  const waiting = usePendingUpload()

  if (session.isPending) return <div className="auth-loading" aria-busy="true" aria-label="Checking your session" />
  if (session.isError)
    return (
      <main className="auth-page">
        <ErrorState error={session.error} onRetry={() => void session.refetch()} title="Could not reach BeanLog" />
      </main>
    )
  if (!value && waiting) return <PhotoSignIn onSignedIn={onSignedIn} />
  if (!value) return <SignInPage onSignedIn={onSignedIn} notice={expired ? 'Your session ended, so you were signed out. Sign in again to continue.' : undefined} />
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
