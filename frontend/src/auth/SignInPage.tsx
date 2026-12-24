import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode, type TextareaHTMLAttributes } from 'react'
import { auth, type AuthState } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { Button } from '../components/Button'
import { Field } from '../components/Field'
import { DEFAULT_MIN_LENGTH, PASSWORD_RULES, passwordProblem, takeLinkValue } from './passwordRules'
import './auth.css'

type Mode = 'sign-in' | 'register' | 'recover'

function message(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'rate_limited') return 'Too many attempts. Wait a few minutes before trying again.'
    if (error.kind === 'unauthorized') return 'That email and password do not match. Check them and try again.'
    if (error.code === 'invite_invalid') return 'This invite code is not valid. It may have expired, already been used, or been issued for a different email address. Use the address your invite was sent to, or ask for a new one.'
    if (error.code === 'account_unavailable') return 'An account cannot be created with this email. Use another address, or sign in if you already have one.'
  }
  return errorMessage(error)
}

function recoveryMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.kind === 'rate_limited') return 'Too many attempts. Wait a few minutes before trying again.'
    if (error.kind === 'unauthorized' || error.kind === 'forbidden' || error.kind === 'not_found' || error.status === 400 || error.status === 410)
      return 'This recovery code is not valid. It may have expired or already been used. Ask your operator for a new one.'
  }
  return errorMessage(error)
}

function Shell({ title, hideTitle, lede, children, foot }: { title: string; hideTitle?: boolean; lede?: string; children: ReactNode; foot?: ReactNode }) {
  return (
    <main className="auth-page auth-page--split" id="main">
      <div className="auth-bag">
        <span className="auth-bag__fold" aria-hidden="true" />
        <span className="auth-bag__tie" aria-hidden="true" />
        <span className="auth-bag__hole" aria-hidden="true" />
        <p className="auth-hero__wordmark">BeanLog</p>
        <p className="auth-bag__tagline">Your coffee, brew by brew</p>
        <div className="auth-label">
          <h1 className={hideTitle ? 'visually-hidden' : 'auth-label__title'}>{title}</h1>
          {lede && <p className="auth-label__lede">{lede}</p>}
          {children}
          {foot && <div className="auth-label__foot">{foot}</div>}
        </div>
      </div>
    </main>
  )
}

/** Invite and recovery codes are ~50 characters: a wrapping box shows all of one. */
type CodeInputProps = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'value' | 'onChange'> & {
  value: string
  onChange: (next: string) => void
}

function CodeInput({ value, onChange, ...fieldProps }: CodeInputProps) {
  return (
    <textarea
      {...fieldProps}
      className="textarea auth-code"
      rows={3}
      value={value}
      onChange={(e) => onChange(e.target.value.replace(/\s+/g, ''))}
      autoComplete="off"
      autoCapitalize="off"
      spellCheck={false}
      required
    />
  )
}

function LinkButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className="link" onClick={onClick}>
      {children}
    </button>
  )
}

/** Sign in, create an account with an invite code (closed beta: no open sign-up), or redeem
 *  an operator-issued recovery code. There is no recovery e-mail: the operator hands out the
 *  code (docs/identity-and-workspaces.md). `#invite=` / `#recovery=` links pre-fill the code. */
export function SignInPage({ onSignedIn, notice }: { onSignedIn: (state: AuthState) => void; notice?: string }) {
  const config = useQuery({ queryKey: ['auth', 'config'], queryFn: auth.config, staleTime: Infinity })
  const [invite, setInvite] = useState(() => takeLinkValue('invite'))
  const [recoveryCode, setRecoveryCode] = useState(() => takeLinkValue('recovery'))
  const [mode, setMode] = useState<Mode>(() => (recoveryCode ? 'recover' : invite ? 'register' : 'sign-in'))
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [name, setName] = useState('')
  const [local, setLocal] = useState<{ field: 'password' | 'confirm'; text: string } | null>(null)
  const [recovered, setRecovered] = useState(false)

  const minLength = config.data?.password_min_length ?? DEFAULT_MIN_LENGTH
  const invites = config.data?.registration === 'invite'

  const submit = useMutation({
    mutationFn: async () => {
      if (mode === 'recover') {
        await auth.redeemRecovery(recoveryCode.trim(), password)
        return null
      }
      if (mode === 'register') await auth.register(email, password, invite.trim(), name.trim())
      return auth.login(email, password)
    },
    onSuccess: (state) => {
      setPassword('')
      setConfirm('')
      if (state) onSignedIn(state)
      else {
        setRecovered(true)
        setMode('sign-in')
      }
    },
  })
  const fieldError = (field: string) => (submit.error instanceof ApiError ? submit.error.fieldMessage(field) : undefined)

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (submit.isPending) return
    setLocal(null)
    if (mode !== 'sign-in') {
      const problem = passwordProblem(password, minLength, mode === 'register' ? email : undefined)
      if (problem) return setLocal({ field: 'password', text: problem })
      if (password !== confirm) return setLocal({ field: 'confirm', text: 'The two passwords differ.' })
    }
    submit.mutate()
  }
  function switchMode(next: Mode) {
    submit.reset()
    setLocal(null)
    setPassword('')
    setConfirm('')
    setRecovered(false)
    setMode(next)
  }

  const newPassword = mode !== 'sign-in'
  const banner = submit.isError && !fieldError('password') && !fieldError('email') && !fieldError('new_password') && !fieldError('invite_code') && !fieldError('token')
  const titles: Record<Mode, string> = { 'sign-in': 'Sign in to your archive', register: 'Create your archive', recover: 'Set a new password' }
  const ledes: Record<Mode, string | undefined> = {
    'sign-in': undefined,
    register: 'Your archive starts empty and is private to your account.',
    recover: 'Enter the recovery code your operator gave you, then choose a new password. Every signed-in device will be signed out.',
  }
  const foot = (
    <>
      {mode === 'sign-in' && invites && <LinkButton onClick={() => switchMode('register')}>I have an invite code</LinkButton>}
      {mode === 'register' && <LinkButton onClick={() => switchMode('sign-in')}>I already have an account</LinkButton>}
      {mode === 'sign-in' && <LinkButton onClick={() => switchMode('recover')}>Use a recovery code</LinkButton>}
      {mode === 'recover' && <LinkButton onClick={() => switchMode('sign-in')}>Back to sign in</LinkButton>}
      {mode === 'sign-in' && <p>Forgot your password? BeanLog sends no e-mail. Ask the person who runs this BeanLog for a recovery link, then open it or paste its code here.</p>}
    </>
  )

  return (
    <Shell title={titles[mode]} hideTitle={mode === 'sign-in'} lede={ledes[mode]} foot={foot}>
      <form className="auth-form" onSubmit={onSubmit} noValidate>
        {notice && mode === 'sign-in' && !recovered && (
          <p className="form-banner form-banner--info" role="status">
            {notice}
          </p>
        )}
        {recovered && (
          <p className="form-banner form-banner--info" role="status">
            Password changed. Sign in with your new password.
          </p>
        )}
        {banner && (
          <p className="form-banner" role="alert">
            {mode === 'recover' ? recoveryMessage(submit.error) : message(submit.error)}
          </p>
        )}
        {mode === 'recover' && (
          <Field label="Recovery code" required error={fieldError('token')}>
            <CodeInput value={recoveryCode} onChange={setRecoveryCode} />
          </Field>
        )}
        {mode === 'register' && (
          <>
            <Field label="Invite code" required error={fieldError('invite_code')}>
              <CodeInput value={invite} onChange={setInvite} />
            </Field>
            <Field label="Name" hint="Shown only to you.">
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={100} />
            </Field>
          </>
        )}
        {mode !== 'recover' && (
          <Field label="Email" required error={fieldError('email')}>
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" inputMode="email" spellCheck={false} required />
          </Field>
        )}
        <Field
          label={mode === 'recover' ? 'New password' : 'Password'}
          required
          error={(local?.field === 'password' ? local.text : undefined) ?? fieldError('password') ?? fieldError('new_password')}
          hint={newPassword ? PASSWORD_RULES(minLength) : undefined}
        >
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={newPassword ? 'new-password' : 'current-password'}
            required
          />
        </Field>
        {newPassword && (
          <Field label="Repeat password" required error={local?.field === 'confirm' ? local.text : undefined}>
            <input className="input" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required />
          </Field>
        )}
        <Button type="submit" variant="primary" pending={submit.isPending} className="auth-form__submit">
          {mode === 'sign-in' ? 'Sign in' : mode === 'register' ? 'Create account' : 'Set password'}
        </Button>
      </form>
    </Shell>
  )
}
