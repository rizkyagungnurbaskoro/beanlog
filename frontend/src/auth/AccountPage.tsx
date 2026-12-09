import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { auth } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { Button } from '../components/Button'
import { Field } from '../components/Field'
import { PageHeader } from '../components/Layout'
import { ErrorState, LoadingRows } from '../components/States'
import { useToast } from '../components/toast-context'
import { formatShortDateTime } from '../lib/format'
import { useAuth } from './auth-context'
import './auth.css'

function Devices() {
  const qc = useQueryClient()
  const { notify } = useToast()
  const sessions = useQuery({ queryKey: ['auth', 'sessions'], queryFn: auth.sessions })
  const revoke = useMutation({
    mutationFn: auth.revoke,
    onSuccess: () => {
      notify('Device signed out.')
      void qc.invalidateQueries({ queryKey: ['auth', 'sessions'] })
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  if (sessions.isPending) return <LoadingRows rows={2} label="Loading devices" />
  if (sessions.isError) return <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />
  return (
    <ul className="device-list">
      {sessions.data.map((s) => (
        <li key={s.public_id} className="device-list__item">
          <div>
            <p className="device-list__name">
              {s.device_label || (s.client === 'mobile' ? 'Mobile app' : 'Browser')}
              {s.current && <span className="device-list__current"> · This device</span>}
            </p>
            <p className="muted device-list__meta">
              Signed in {formatShortDateTime(s.created_at)} · last active {formatShortDateTime(s.last_seen_at)}
            </p>
          </div>
          {!s.current && (
            <Button size="sm" pending={revoke.isPending && revoke.variables === s.public_id} onClick={() => revoke.mutate(s.public_id)}>
              Sign out
            </Button>
          )}
        </li>
      ))}
    </ul>
  )
}

function ChangePassword() {
  const { notify } = useToast()
  const qc = useQueryClient()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const change = useMutation({
    mutationFn: () => auth.changePassword(current, next),
    onSuccess: () => {
      setCurrent('')
      setNext('')
      notify('Password changed. Your other devices were signed out.')
      void qc.invalidateQueries({ queryKey: ['auth', 'sessions'] })
    },
  })
  const fieldError = (f: string) => (change.error instanceof ApiError ? change.error.fieldMessage(f) : undefined)
  function onSubmit(e: FormEvent) {
    e.preventDefault()
    change.mutate()
  }
  return (
    <form className="auth-form account-password" onSubmit={onSubmit} noValidate>
      {change.isError && !fieldError('current_password') && !fieldError('new_password') && (
        <p className="form-banner" role="alert">{errorMessage(change.error)}</p>
      )}
      <Field label="Current password" required error={fieldError('current_password')}>
        <input className="input" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required />
      </Field>
      <Field label="New password" required error={fieldError('new_password')} hint="At least 12 characters. Other devices will be signed out.">
        <input className="input" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={12} required />
      </Field>
      <div>
        <Button type="submit" pending={change.isPending}>Change password</Button>
      </div>
    </form>
  )
}

export function AccountPage() {
  const { state, signOut, signOutEverywhere } = useAuth()
  const [busy, setBusy] = useState<'one' | 'all' | null>(null)
  const { notify } = useToast()
  async function run(kind: 'one' | 'all') {
    setBusy(kind)
    try {
      await (kind === 'one' ? signOut() : signOutEverywhere())
    } catch (e) {
      notify(errorMessage(e), 'error')
      setBusy(null)
    }
  }
  return (
    <>
      <PageHeader eyebrow="Account" title={state.account.display_name || state.account.email}>
        {state.account.email} · {state.workspace.name}
      </PageHeader>
      <div className="stack">
        <section className="record-block" aria-labelledby="ac-devices">
          <div className="record-block__head"><h2 id="ac-devices">Signed-in devices</h2></div>
          <Devices />
        </section>
        <section className="record-block" aria-labelledby="ac-password">
          <div className="record-block__head"><h2 id="ac-password">Password</h2></div>
          <ChangePassword />
        </section>
        <section className="record-block" aria-labelledby="ac-signout">
          <div className="record-block__head"><h2 id="ac-signout">Sign out</h2></div>
          <div className="filters__toggles">
            <Button variant="primary" pending={busy === 'one'} onClick={() => void run('one')}>Sign out</Button>
            <Button variant="danger" pending={busy === 'all'} onClick={() => void run('all')}>Sign out of all devices</Button>
          </div>
        </section>
      </div>
    </>
  )
}
