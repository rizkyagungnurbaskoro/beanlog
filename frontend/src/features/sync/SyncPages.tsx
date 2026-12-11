import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Link, NavLink, useSearchParams } from 'react-router'
import { ApiError, errorMessage } from '../../api/client'
import { imports, observations, type ImportReport, type Observation, type StockConflict } from '../../api/sync'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate, formatDateTime, formatGrams, plural } from '../../lib/format'
import { OperationKey } from '../../lib/idempotency'
import { LabNav } from '../brewing/LabPage'
import '../brewing/brewing.css'
import './sync.css'

const PAGE = 25
const MAX_FILE_BYTES = 8 * 1024 * 1024

const CONFLICT_TEXT: Record<StockConflict, string> = {
  insufficient_stock: 'The bag did not have enough coffee left',
  bag_finished: 'The bag was already finished',
  bag_cancelled: 'The bag was cancelled',
}

const STATUS_TEXT: Record<Observation['stock_status'], string> = {
  historical: 'Historical · no stock',
  not_tracked: 'No bag · not tracked',
  pending: 'Needs a decision',
  resolved_deducted: 'Deducted after review',
  resolved_no_deduction: 'Kept without deduction',
}

function SyncNav() {
  return (
    <nav className="segmented sync-nav" aria-label="Mobile and import">
      <NavLink to="/lab/mobile">Mobile brews</NavLink>
      <NavLink to="/lab/imported">Imported history</NavLink>
      <NavLink to="/lab/import">Import</NavLink>
    </nav>
  )
}

function ratio(milli: number | null): string | null {
  return milli === null ? null : `1:${(milli / 1000).toFixed(1).replace(/\.0$/, '')}`
}

function Facts({ o }: { o: Observation }) {
  const parts = [
    o.dose_mg !== null ? `${formatGrams(o.dose_mg)} dose` : null,
    ratio(o.ratio_milli),
    o.water_mg !== null ? `${formatGrams(o.water_mg)} water` : null,
    o.brew_time_s !== null ? `${Math.floor(o.brew_time_s / 60)}:${String(o.brew_time_s % 60).padStart(2, '0')} brew time` : null,
    o.grind_clicks !== null ? `${o.grind_clicks} clicks${o.grinder_name ? ` on ${o.grinder_name}` : ' · grinder unknown'}` : o.grind_setting,
  ].filter(Boolean)
  return <p className="muted num sync-facts">{parts.join(' · ') || 'No parameters recorded'}</p>
}

function ObservationCard({ o, action }: { o: Observation; action?: ReactNode }) {
  return (
    <li className="panel sync-card" data-testid="observation">
      <div className="panel__body">
        <div className="sync-card__head">
          <div>
            <p className="label">{formatDateTime(o.brewed_at)}</p>
            <h3 className="sync-card__title">{o.coffee_name ?? 'Unknown coffee'}</h3>
            <p className="muted">
              {o.template_name ?? o.template_id ?? 'No recipe'}
              {o.template_known === false && <span className="sync-tag"> · recipe not in current registry</span>}
            </p>
          </div>
          <span className={`status ${o.stock_status === 'pending' ? 'status--resting' : 'status--neutral'}`}>
            {STATUS_TEXT[o.stock_status]}
          </span>
        </div>
        <Facts o={o} />
        {(o.rating_5 !== null || o.enjoyment !== null) && (
          <p className="num">
            {o.rating_5 !== null && <>Brew Bench rating {o.rating_5}/5</>}
            {o.rating_5 !== null && o.enjoyment !== null && ' · '}
            {o.enjoyment !== null && <>Enjoyment {o.enjoyment}/10</>}
          </p>
        )}
        {o.origin === 'import' && o.rating_5 === null && <p className="muted">Unrated in Brew Bench</p>}
        {o.tags.length > 0 && <p className="muted">{o.tags.join(' · ')}</p>}
        {o.note && <p className="prose sync-note">{o.note}</p>}
        {o.stock_conflict && o.stock_status === 'pending' && (
          <p className="form-banner form-banner--warn">{CONFLICT_TEXT[o.stock_conflict]}. Nothing was deducted; the brew is kept.</p>
        )}
        {o.resolution_reason && <p className="muted">Reason: {o.resolution_reason}</p>}
        {o.source && (
          <p className="muted sync-source">
            Imported from Brew Bench · source id <code>{o.source.source_id}</code> ·{' '}
            <Link className="link" to={`/lab/imported?batch=${o.source.batch_id}`}>batch</Link>
          </p>
        )}
        {o.resolved_brew_id && <p className="muted">Now a brew in your history.</p>}
        {action}
      </div>
    </li>
  )
}

function ResolveDialog({ o, onClose }: { o: Observation; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const key = useRef(new OperationKey())
  const options = useQuery({ queryKey: ['observation-bags', o.id], queryFn: () => observations.bagOptions(o.id) })
  const [mode, setMode] = useState<'deduct' | 'record_without_deduction'>('deduct')
  const [bag, setBag] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string>()
  const resolve = useMutation({
    mutationFn: () =>
      observations.resolve(
        o.id,
        mode === 'deduct' ? { action: 'deduct', bag_id: bag } : { action: 'record_without_deduction', reason: reason.trim() },
        key.current.current(),
      ),
    onSuccess: () => {
      key.current.complete()
      void qc.invalidateQueries({ queryKey: ['observations'] })
      void qc.invalidateQueries({ queryKey: ['brews'] })
      notify(mode === 'deduct' ? 'Deducted and added to your brew history' : 'Kept without deducting stock')
      onClose()
    },
    onError: (err) => {
      // A definite refusal (not a lost response) is a new decision next time.
      if (!(err instanceof ApiError && err.retryable)) key.current.abandon()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (mode === 'deduct' && !bag) return setError('Choose the bag this coffee came from.')
    if (mode === 'record_without_deduction' && !reason.trim()) return setError('Say why no stock should be deducted.')
    setError(undefined)
    resolve.mutate()
  }

  const close = () => {
    key.current.abandon()
    onClose()
  }

  return (
    <Dialog open title="Resolve stock conflict" onClose={() => !resolve.isPending && close()} busy={resolve.isPending}
      description={`${o.coffee_name ?? 'Coffee'} · ${o.dose_mg !== null ? formatGrams(o.dose_mg) : ''} · ${formatDateTime(o.brewed_at)}`}>
      <form onSubmit={submit} noValidate>
        {resolve.isError && <p className="form-banner" role="alert">{errorMessage(resolve.error)}</p>}
        {error && <p className="form-banner" role="alert">{error}</p>}
        <fieldset className="sync-choice">
          <legend className="field__label">What happened?</legend>
          <label className="check">
            <input type="radio" name="mode" checked={mode === 'deduct'} onChange={() => setMode('deduct')} />
            Deduct from a bag I choose
          </label>
          <label className="check">
            <input type="radio" name="mode" checked={mode === 'record_without_deduction'} onChange={() => setMode('record_without_deduction')} />
            Keep the brew without deducting stock
          </label>
        </fieldset>
        {mode === 'deduct' ? (
          options.isPending ? <LoadingRows rows={2} label="Loading bags" /> :
          options.isError ? <ErrorState error={options.error} onRetry={() => void options.refetch()} /> :
          options.data.length === 0 ? <p className="muted">This coffee has no bags. Register one in Inventory first, or keep the brew without deducting.</p> : (
            <Field label="Bag" required hint="Only bags of this coffee are listed. Bags that cannot cover the dose are disabled.">
              <select className="select" value={bag} onChange={(e) => setBag(e.target.value)}>
                <option value="">Choose a bag…</option>
                {options.data.map((b) => (
                  <option key={b.id} value={b.id} disabled={!b.can_cover}>
                    {formatGrams(b.remaining_mg)} left of {formatGrams(b.purchased_weight_mg)}
                    {b.roast_date ? ` · roasted ${formatDate(b.roast_date)}` : ''} · {b.status}
                  </option>
                ))}
              </select>
            </Field>
          )
        ) : (
          <Field label="Reason" required hint="For example: the bag was never logged, or a friend's coffee.">
            <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={close} disabled={resolve.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" pending={resolve.isPending}>Resolve</Button>
        </div>
      </form>
    </Dialog>
  )
}

export function MobileBrewsPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const pending = useQuery({ queryKey: ['observations', 'pending'], queryFn: () => observations.list({ status: 'pending', limit: 100 }) })
  const recent = useQuery({
    queryKey: ['observations', 'mobile', offset],
    queryFn: () => observations.list({ origin: 'mobile', limit: PAGE, offset }),
    placeholderData: keepPreviousData,
  })
  const [resolving, setResolving] = useState<Observation | null>(null)
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Mobile brews">
        Brews recorded on your phone that did not become an inventory deduction. Nothing here was discarded: decide what each one means.
      </PageHeader>
      <LabNav />
      <SyncNav />
      <section aria-labelledby="pending-h" className="sync-section">
        <h2 id="pending-h">Needs your decision</h2>
        {pending.isPending ? <LoadingRows rows={3} label="Loading conflicts" /> :
          pending.isError ? <ErrorState error={pending.error} onRetry={() => void pending.refetch()} /> :
          pending.data.total === 0 ? <EmptyState title="No stock conflicts">Every synced brew either deducted normally or has been resolved.</EmptyState> : (
            <ul className="sync-list">
              {pending.data.items.map((o) => (
                <ObservationCard key={o.id} o={o} action={<div><Button variant="primary" size="sm" onClick={() => setResolving(o)}>Resolve…</Button></div>} />
              ))}
            </ul>
          )}
      </section>
      <section aria-labelledby="recent-h" className="sync-section">
        <h2 id="recent-h">All mobile brews outside inventory</h2>
        {recent.isPending ? <LoadingRows rows={3} /> :
          recent.isError ? <ErrorState error={recent.error} onRetry={() => void recent.refetch()} /> :
          recent.data.total === 0 ? <EmptyState title="Nothing yet">Brews synced from the phone appear here only when they could not deduct stock.</EmptyState> : (
            <>
              <ul className="sync-list">{recent.data.items.map((o) => <ObservationCard key={o.id} o={o} />)}</ul>
              <Pagination total={recent.data.total} limit={PAGE} offset={offset}
                onChange={(next) => setParams((p) => { const n = new URLSearchParams(p); n.set('offset', String(next)); return n })} />
            </>
          )}
      </section>
      {resolving && <ResolveDialog o={resolving} onClose={() => setResolving(null)} />}
    </>
  )
}

export function ImportedHistoryPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const batch = params.get('batch') ?? undefined
  const list = useQuery({
    queryKey: ['observations', 'import', batch, offset],
    queryFn: () => observations.list({ origin: 'import', batch_id: batch, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
  })
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Imported history">
        Brews carried over from Brew Bench exactly as recorded. They are history: they never touched your inventory.
      </PageHeader>
      <LabNav />
      <SyncNav />
      {batch && (
        <p className="form-banner form-banner--info">
          Showing one import batch. <Link className="link" to="/lab/imported">Show all</Link>
        </p>
      )}
      {list.isPending ? <LoadingRows rows={5} label="Loading imported history" /> :
        list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> :
        list.data.total === 0 ? (
          <EmptyState title="No imported brews" action={<Link className="link" to="/lab/import">Import a Brew Bench export</Link>}>
            Your Brew Bench history appears here after an import.
          </EmptyState>
        ) : (
          <>
            <p className="muted num">{plural(list.data.total, 'imported brew')}</p>
            <ul className="sync-list">{list.data.items.map((o) => <ObservationCard key={o.id} o={o} />)}</ul>
            <Pagination total={list.data.total} limit={PAGE} offset={offset}
              onChange={(next) => setParams((p) => { const n = new URLSearchParams(p); n.set('offset', String(next)); return n })} />
          </>
        )}
    </>
  )
}

function ReportView({ report }: { report: ImportReport }) {
  const c = report.counts
  const rows: [string, number][] = [
    ['Coffees to create', c.coffees_created], ['Coffees matched', c.coffees_matched],
    ['Roasters to create', c.roasters_created], ['Roasters linked (your choice)', c.roasters_matched],
    ['Historical brews', c.observations_created], ['Favourite recipes', c.favorites_created],
    ['Already imported (unchanged)', c.unchanged], ['Changed since first import (kept as first imported)', c.changed_in_source],
    ['Deleted in Brew Bench (skipped)', c.skipped_deleted], ['Invalid (skipped)', c.skipped_invalid],
    ['Recipes not in the registry', c.unknown_templates], ['Unrated brews', c.unrated],
  ]
  return (
    <section className="panel" aria-labelledby="report-h" data-testid="import-report">
      <div className="panel__head"><h2 id="report-h">{report.dry_run ? 'Validation report' : 'Import result'}</h2></div>
      <div className="panel__body">
        <table className="table sync-report">
          <tbody>{rows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td className="num">{v}</td></tr>)}</tbody>
        </table>
        <p className="muted">No bags, stock, prices or remaining weights are created: Brew Bench never recorded them.</p>
        {report.errors.length > 0 && (
          <>
            <h3>Problems ({report.errors.length})</h3>
            <ul className="notes-list">{report.errors.map((e, i) => <li key={i}><strong>{e.record}</strong> {e.source_id && <code>{e.source_id}</code>} — {e.detail}</li>)}</ul>
          </>
        )}
        {report.warnings.length > 0 && (
          <>
            <h3>Notes ({report.warnings.length})</h3>
            <ul className="notes-list">{report.warnings.slice(0, 50).map((e, i) => <li key={i}>{e.record} <code>{e.source_id}</code> — {e.detail}</li>)}</ul>
          </>
        )}
      </div>
    </section>
  )
}

export function ImportPage() {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [payload, setPayload] = useState<unknown>(null)
  const [fileName, setFileName] = useState<string>()
  const [fileError, setFileError] = useState<string>()
  const [skipInvalid, setSkipInvalid] = useState(false)
  const batches = useQuery({ queryKey: ['import-batches'], queryFn: imports.batches })
  const validate = useMutation({ mutationFn: (exportJson: unknown) => imports.validate(exportJson, { skip_invalid: skipInvalid }) })
  const commit = useMutation({
    mutationFn: (exportJson: unknown) => imports.commit(exportJson, { skip_invalid: skipInvalid }),
    onSuccess: (r) => {
      void qc.invalidateQueries()
      notify(r.status === 'no_changes' ? 'Nothing new to import' : 'Import complete')
    },
  })

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    validate.reset()
    commit.reset()
    setPayload(null)
    setFileError(undefined)
    if (!file) return
    setFileName(file.name)
    if (file.size > MAX_FILE_BYTES) return setFileError('This file is larger than 8 MB.')
    try {
      const parsed: unknown = JSON.parse(await file.text())
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) throw new Error('not an object')
      setPayload(parsed)
      validate.mutate(parsed)
    } catch {
      setFileError('This is not a Brew Bench JSON export.')
    }
  }

  const report = commit.data ?? validate.data
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Import from Brew Bench">
        Bring your Brew Bench history in once. A dry run shows exactly what will happen before anything is written; importing the same file again adds nothing.
      </PageHeader>
      <LabNav />
      <SyncNav />
      <section className="panel sync-section" aria-labelledby="file-h">
        <div className="panel__head"><h2 id="file-h">Export file</h2></div>
        <div className="panel__body">
          <Field label="Brew Bench export (.json)" required error={fileError} hint={fileName ? `Selected: ${fileName}` : 'The JSON file exported from Brew Bench.'}>
            <input className="input" type="file" accept="application/json,.json" onChange={(e) => void pick(e)} />
          </Field>
          <label className="check">
            <input type="checkbox" checked={skipInvalid} onChange={(e) => { setSkipInvalid(e.target.checked); validate.reset(); commit.reset() }} />
            Skip invalid records instead of stopping
          </label>
          <div className="form-actions">
            <Button disabled={!payload} pending={validate.isPending} onClick={() => validate.mutate(payload)}>Validate again</Button>
            <Button variant="primary" disabled={!validate.data?.can_commit || commit.isSuccess} pending={commit.isPending} onClick={() => commit.mutate(payload)}>
              Import
            </Button>
          </div>
          {validate.isError && <p className="form-banner" role="alert">{errorMessage(validate.error)}</p>}
          {commit.isError && <p className="form-banner" role="alert">{errorMessage(commit.error)}</p>}
          {commit.data && (
            <p className="form-banner form-banner--info" role="status">
              {commit.data.status === 'no_changes' ? 'Everything in this file was already imported.' : 'Imported. '}
              {commit.data.batch_id && <Link className="link" to={`/lab/imported?batch=${commit.data.batch_id}`}>View imported brews</Link>}
            </p>
          )}
        </div>
      </section>
      {report && <ReportView report={report} />}
      <section className="sync-section" aria-labelledby="batches-h">
        <h2 id="batches-h">Previous imports</h2>
        {batches.isPending ? <LoadingRows rows={2} /> :
          batches.isError ? <ErrorState error={batches.error} onRetry={() => void batches.refetch()} /> :
          batches.data.items.length === 0 ? <p className="muted">None yet.</p> : (
            <ul className="lab-list">
              {batches.data.items.map((b) => (
                <li key={b.id}>
                  <Link className="link" to={`/lab/imported?batch=${b.id}`}>{formatDateTime(b.created_at)}</Link>
                  <span className="muted num">
                    {plural(b.records, 'record')} · {b.source_app ?? b.source_system}
                    {b.source_exported_at ? ` · exported ${formatDate(b.source_exported_at)}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
      </section>
    </>
  )
}
