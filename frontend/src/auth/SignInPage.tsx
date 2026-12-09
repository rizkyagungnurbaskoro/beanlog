import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { auth, type AuthState } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { Button } from '../components/Button'
import { Field } from '../components/Field'
import './auth.css'

type Mode = 'sign-in' | 'register'

function message(error: unknown): string {
  if (error instanceof ApiError && error.kind === 'rate_limited') {
    return 'Too many attempts. Wait a few minutes before trying again.'
  }
  return errorMessage(error)
}

/** Sign in, or (only when the operator enabled invites) create an account with an invite
 *  code. There is no open sign-up and no password-recovery e-mail: a forgotten password
 *  is reset by the operator (docs/identity-and-workspaces.md). */
export function SignInPage({ onSignedIn }: { onSignedIn: (state: AuthState) => void }) {
  const config = useQuery({ queryKey: ['auth', 'config'], queryFn: auth.config, staleTime: Infinity })
  const [mode, setMode] = useState<Mode>('sign-in')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [invite, setInvite] = useState('')
  const [name, setName] = useState('')

  const submit = useMutation({
    mutationFn: async () => {
      if (mode === 'register') await auth.register(email, password, invite.trim(), name.trim())
      return auth.login(email, password)
    },
    onSuccess: (state) => {
      setPassword('')
      onSignedIn(state)
    },
  })
  const fieldError = (field: string) => (submit.error instanceof ApiError ? submit.error.fieldMessage(field) : undefined)
  const invites = config.data?.registration === 'invite'
  const minLength = config.data?.password_min_length ?? 12

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (!submit.isPending) submit.mutate()
  }
  function switchMode(next: Mode) {
    submit.reset()
    setMode(next)
  }

  return (
    <main className="auth-page" id="main">
      <div className="auth-card">
        <p className="wordmark" aria-hidden="true">
          <span className="wordmark__name">BeanLog</span>
          <span className="wordmark__sub">Coffee archive</span>
        </p>
        <h1 className="auth-card__title">{mode === 'sign-in' ? 'Sign in to your archive' : 'Create your archive'}</h1>
        {mode === 'register' && (
          <p className="auth-card__lede">Your archive starts empty and is private to your account.</p>
        )}
        <form className="auth-form" onSubmit={onSubmit} noValidate>
          {submit.isError && !fieldError('password') && !fieldError('email') && (
            <p className="form-banner" role="alert">
              {message(submit.error)}
            </p>
          )}
          {mode === 'register' && (
            <>
              <Field label="Invite code" required error={fieldError('invite_code')}>
                <input className="input" value={invite} onChange={(e) => setInvite(e.target.value)} autoComplete="off" spellCheck={false} required />
              </Field>
              <Field label="Name" hint="Shown only to you.">
                <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={100} />
              </Field>
            </>
          )}
          <Field label="Email" required error={fieldError('email')}>
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" inputMode="email" spellCheck={false} required />
          </Field>
          <Field
            label="Password"
            required
            error={fieldError('password')}
            hint={mode === 'register' ? `At least ${minLength} characters. A passphrase of a few words works well.` : undefined}
          >
            <input
              className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              minLength={mode === 'register' ? minLength : undefined}
              required
            />
          </Field>
          <Button type="submit" variant="primary" pending={submit.isPending} className="auth-form__submit">
            {mode === 'sign-in' ? 'Sign in' : 'Create account'}
          </Button>
        </form>
        <div className="auth-card__foot">
          {invites &&
            (mode === 'sign-in' ? (
              <button type="button" className="link" onClick={() => switchMode('register')}>
                I have an invite code
              </button>
            ) : (
              <button type="button" className="link" onClick={() => switchMode('sign-in')}>
                I already have an account
              </button>
            ))}
          {mode === 'sign-in' && <p>Forgot your password? Ask the person who runs this BeanLog to reset it.</p>}
        </div>
      </div>
    </main>
  )
}
