import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { account } from '../api/account'
import { auth } from '../api/auth'
import { ApiError, errorMessage } from '../api/client'
import { Button } from '../components/Button'
import { Dialog } from '../components/Dialog'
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
      <Field label="New password" required error={fieldError('new_password')} hint="At least 12 characters, no other rules. Other devices will be signed out.">
        <input className="input" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={12} required />
      </Field>
      <div>
        <Button type="submit" pending={change.isPending}>Change password</Button>
      </div>
    </form>
  )
}

const CONFIRM_PHRASE = 'delete my account'

function MyData() {
  const { notify } = useToast()
  const exportData = useMutation({
    mutationFn: (format: 'json' | 'zip') => account.export(format),
    onSuccess: ({ blob, filename }, format) => {
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename ?? `beanlog-export-${new Date().toISOString().slice(0, 10)}.${format}`
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
      notify('Your export was downloaded.')
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  return (
    <div className="stack">
      <p className="muted">Download everything in your archive (coffees, bags, brews, tastings and the rest) as a file you keep. Treat the file as private.</p>
      <div className="filters__toggles">
        <Button pending={exportData.isPending && exportData.variables === 'json'} disabled={exportData.isPending} onClick={() => exportData.mutate('json')}>
          Download my data (JSON)
        </Button>
        <Button pending={exportData.isPending && exportData.variables === 'zip'} disabled={exportData.isPending} onClick={() => exportData.mutate('zip')}>
          Download with photos (ZIP)
        </Button>
      </div>
    </div>
  )
}

function DeleteAccount() {
  const { endSession } = useAuth()
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  const [phrase, setPhrase] = useState('')
  const remove = useMutation({
    mutationFn: () => account.remove(password),
    onSuccess: () => endSession(),
  })
  const fieldError = (f: string) => (remove.error instanceof ApiError ? remove.error.fieldMessage(f) : undefined)
  const wrongPassword = remove.error instanceof ApiError && (remove.error.kind === 'unauthorized' || remove.error.kind === 'forbidden')
  const ready = phrase.trim().toLowerCase() === CONFIRM_PHRASE && password.length > 0
  function close() {
    setOpen(false)
    setPassword('')
    setPhrase('')
    remove.reset()
  }
  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (ready && !remove.isPending) remove.mutate()
  }
  return (
    <div className="stack">
      <p className="muted">
        Deleting your account permanently removes your archive, photos and devices. It cannot be undone. Download your data first. Backups the operator already made keep older copies until they are rotated out.
      </p>
      <div>
        <Button variant="danger" onClick={() => setOpen(true)}>Delete my account…</Button>
      </div>
      <Dialog open={open} title="Delete your account?" description="This permanently deletes everything in your archive." onClose={close} busy={remove.isPending}>
        <form className="auth-form" onSubmit={onSubmit} noValidate>
          {remove.isError && !fieldError('password') && !wrongPassword && (
            <p className="form-banner" role="alert">{errorMessage(remove.error)}</p>
          )}
          <Field label="Your password" required error={fieldError('password') ?? (wrongPassword ? 'That password is not correct.' : undefined)}>
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </Field>
          <Field label={`Type "${CONFIRM_PHRASE}" to confirm`} required>
            <input className="input" value={phrase} onChange={(e) => setPhrase(e.target.value)} autoComplete="off" spellCheck={false} required />
          </Field>
          <div className="dialog__actions">
            <Button onClick={close} disabled={remove.isPending}>Cancel</Button>
            <Button type="submit" variant="danger-solid" disabled={!ready} pending={remove.isPending}>Delete account</Button>
          </div>
        </form>
      </Dialog>
    </div>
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
        <section className="record-block" aria-labelledby="ac-data">
          <div className="record-block__head"><h2 id="ac-data">Your data</h2></div>
          <MyData />
        </section>
        <section className="record-block" aria-labelledby="ac-feedback">
          <div className="record-block__head"><h2 id="ac-feedback">Feedback</h2></div>
          <p className="muted">Found a problem or have an idea? Tell the person running this beta.</p>
          <p><Link className="link" to="/feedback">Send feedback</Link></p>
        </section>
        <section className="record-block" aria-labelledby="ac-signout">
          <div className="record-block__head"><h2 id="ac-signout">Sign out</h2></div>
          <div className="filters__toggles">
            <Button variant="primary" pending={busy === 'one'} onClick={() => void run('one')}>Sign out</Button>
            <Button variant="danger" pending={busy === 'all'} onClick={() => void run('all')}>Sign out of all devices</Button>
          </div>
        </section>
        <section className="record-block" aria-labelledby="ac-delete">
          <div className="record-block__head"><h2 id="ac-delete">Delete account</h2></div>
          <DeleteAccount />
        </section>
      </div>
    </>
  )
}
