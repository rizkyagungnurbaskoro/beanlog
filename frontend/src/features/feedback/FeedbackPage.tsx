import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { APP_VERSION, feedback, platformLabel, type FeedbackKind } from '../../api/account'
import { ApiError, errorMessage } from '../../api/client'
import { Button } from '../../components/Button'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { photoFileProblem } from '../photos/photoRules'

const KINDS: { value: FeedbackKind; label: string }[] = [
  { value: 'bug', label: 'Something is broken' },
  { value: 'idea', label: 'An idea or request' },
  { value: 'other', label: 'Something else' },
]
const MAX = 4000

export function FeedbackPage() {
  const [kind, setKind] = useState<FeedbackKind>('bug')
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [fileProblem, setFileProblem] = useState<string | null>(null)
  const [fileKey, setFileKey] = useState(0)
  const [sent, setSent] = useState<{ screenshotFailed: boolean } | null>(null)

  const send = useMutation({
    mutationFn: async () => {
      const { id } = await feedback.submit({ kind, message: text.trim(), app: 'web', app_version: APP_VERSION, platform: platformLabel() })
      if (!file) return false
      try {
        await feedback.attachScreenshot(id, file)
        return false
      } catch {
        return true // the text arrived; only the picture did not
      }
    },
    onSuccess: (screenshotFailed) => {
      setSent({ screenshotFailed })
      setText('')
      setFile(null)
      setFileKey((k) => k + 1)
    },
  })
  const limited = send.error instanceof ApiError && send.error.kind === 'rate_limited'
  const fieldError = (f: string) => (send.error instanceof ApiError ? send.error.fieldMessage(f) : undefined)

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (send.isPending || !text.trim()) return
    setSent(null)
    send.mutate()
  }

  if (sent)
    return (
      <>
        <PageHeader eyebrow="Account" title="Thank you" />
        <div className="stack">
          <p>Your feedback was sent to the person running this beta.</p>
          {sent.screenshotFailed && (
            <p className="form-banner form-banner--warn" role="status">
              The screenshot could not be attached, but your message arrived. You can send another note with the picture.
            </p>
          )}
          <p className="filters__toggles">
            <Button onClick={() => setSent(null)}>Send more feedback</Button>
            <Link className="link" to="/">Back to the overview</Link>
          </p>
        </div>
      </>
    )

  return (
    <>
      <PageHeader eyebrow="Account" title="Send feedback">
        Tell us what went wrong or what would help. Do not include passwords. Your account is attached so the operator can reply.
      </PageHeader>
      <form className="auth-form account-password" onSubmit={onSubmit} noValidate>
        {send.isError && !fieldError('message') && (
          <p className="form-banner" role="alert">
            {limited ? 'You have sent a lot of feedback today. Try again tomorrow.' : errorMessage(send.error)}
          </p>
        )}
        <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="field__label">What kind of feedback?</legend>
          {KINDS.map((k) => (
            <label key={k.value} style={{ display: 'flex', gap: 8, alignItems: 'center', minHeight: 32 }}>
              <input type="radio" name="kind" style={{ accentColor: 'var(--color-accent)' }} checked={kind === k.value} onChange={() => setKind(k.value)} />
              {k.label}
            </label>
          ))}
        </fieldset>
        <Field label="Message" required error={fieldError('message')} hint={`${text.length} of ${MAX} characters`}>
          <textarea className="textarea" rows={6} value={text} maxLength={MAX} onChange={(e) => setText(e.target.value)} required />
        </Field>
        <Field label="Screenshot" hint="JPEG, PNG or WebP up to 10 MB. Location and camera data are removed. Make sure it shows nothing private." error={fileProblem ?? undefined}>
          <input
            key={fileKey}
            className="input"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null
              const problem = f ? photoFileProblem(f) : null
              setFileProblem(problem)
              setFile(problem ? null : f)
            }}
          />
        </Field>
        <div>
          <Button type="submit" variant="primary" pending={send.isPending} disabled={!text.trim()}>
            Send feedback
          </Button>
        </div>
      </form>
    </>
  )
}
