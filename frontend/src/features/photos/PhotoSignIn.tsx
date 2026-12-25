import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { auth, type AuthState } from '../../api/auth'
import { ApiError, errorMessage } from '../../api/client'
import { Field } from '../../components/Field'
import { holdUpload } from './pendingUpload'
import { PhotoProblem } from './PhotoProblem'

/** The sign-in screen while a photo waits to be sent. */
export function PhotoSignIn({ onSignedIn }: { onSignedIn: (state: AuthState) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const signIn = useMutation({ mutationFn: () => auth.login(email, password), onSuccess: onSignedIn })
  const error = signIn.error instanceof ApiError && signIn.error.kind === 'unauthorized'
    ? 'That email and password do not match. Check them and try again.'
    : signIn.error && errorMessage(signIn.error)
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!signIn.isPending) signIn.mutate()
  }
  return (
    <main className="photo-signin" id="main">
      <form onSubmit={submit} noValidate>
        <PhotoProblem kind="signedOut" level="h2" pending={signIn.isPending} onSecondary={() => holdUpload(null)}>
          <div className="photo-signin__fields">
            <Field label="Email" required>
              <input className="input" type="email" autoComplete="username" spellCheck={false} value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Password" required>
              <input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
          </div>
          {error && <p className="field__error" role="alert">{error}</p>}
        </PhotoProblem>
      </form>
    </main>
  )
}
