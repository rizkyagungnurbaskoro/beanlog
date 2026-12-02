import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { roasters } from '../../api/endpoints'
import { visitPhotoUrl, visits, type Visit, type VisitDetail, type VisitInput, type VisitKind } from '../../api/sensory'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate, todayISO } from '../../lib/format'
import { fieldError } from '../../lib/hooks'
import { Notes, OriginTag, SensoryNav } from './parts'
import { CONTEXT_LABELS, entryName, invalidateSensory, VISIT_KIND_LABELS } from './sensoryFormat'

const PAGE = 24
const MAX_PHOTOS = 10
const KIND_CONTEXT: Record<VisitKind, string> = { roastery: 'roastery', cafe: 'cafe', festival: 'event', cupping_event: 'event', other: 'other' }

// --- list ------------------------------------------------------------------------

export function VisitsPage() {
  const [params, setParams] = useSearchParams()
  const get = (k: string) => params.get(k) ?? ''
  const offset = Math.max(0, Number(get('offset')) || 0)
  const query = {
    q: get('q') || undefined, kind: (get('kind') || undefined) as VisitKind | undefined,
    favorite: get('fav') === '1' || undefined, status: (get('status') || 'active') as 'active' | 'archived' | 'all',
    limit: PAGE, offset,
  }
  const list = useQuery({ queryKey: ['visits', query], queryFn: () => visits.list(query) })
  const [q, setQ] = useState(get('q'))
  const update = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    if (!('offset' in patch)) next.delete('offset')
    setParams(next)
  }
  const filtered = ['q', 'kind', 'fav', 'status'].some((k) => params.get(k))
  return (
    <>
      <PageHeader eyebrow="Exploration" title="Places you have tasted" actions={<ButtonLink to="/explore/new" variant="primary">Record a visit</ButtonLink>}>
        Roasteries, cafés, festivals and cupping events — what you tasted there, what you brought home, and whether you would go back.
      </PageHeader>
      <SensoryNav />
      <form className="sx-filters" role="search" aria-label="Filter visits" onSubmit={(e) => { e.preventDefault(); update({ q: q.trim() }) }}>
        <div className="sx-filters__row">
          <Field label="Search" className="field--wide"><input className="input" type="search" value={q} maxLength={200} placeholder="Venue, city, notes" onChange={(e) => setQ(e.target.value)} /></Field>
          <Field label="Kind">
            <select className="select" value={get('kind')} onChange={(e) => update({ kind: e.target.value })}>
              <option value="">Any kind</option>
              {(Object.keys(VISIT_KIND_LABELS) as VisitKind[]).map((k) => <option key={k} value={k}>{VISIT_KIND_LABELS[k]}</option>)}
            </select>
          </Field>
          <Field label="Show">
            <select className="select" value={get('status') || 'active'} onChange={(e) => update({ status: e.target.value === 'active' ? '' : e.target.value })}>
              <option value="active">Current</option><option value="archived">Archived</option><option value="all">All</option>
            </select>
          </Field>
        </div>
        <div className="sx-filters__row">
          <label className="check"><input type="checkbox" checked={get('fav') === '1'} onChange={(e) => update({ fav: e.target.checked ? '1' : '' })} /> Favourites only</label>
          <Button type="submit" size="sm">Search</Button>
          {filtered && <Button size="sm" variant="quiet" onClick={() => { setQ(''); setParams(new URLSearchParams()) }}>Clear filters</Button>}
        </div>
      </form>
      {list.isPending ? <LoadingRows rows={4} label="Loading visits" /> : list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : list.data.items.length === 0 ? (
        filtered ? <EmptyState title="No visits match">Try clearing a filter.</EmptyState> : (
          <EmptyState title="No visits yet" action={<ButtonLink to="/explore/new" variant="primary">Record your first visit</ButtonLink>}>
            Keep a note of the roasteries and cafés you visit and the coffees you taste there.
          </EmptyState>
        )
      ) : (
        <>
          <ul className="visit-grid">{list.data.items.map((v) => <li key={v.id}><VisitCard v={v} /></li>)}</ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: String(o) })} />
        </>
      )}
    </>
  )
}

function VisitCard({ v }: { v: Visit }) {
  return (
    <Link to={`/explore/${v.id}`} className="visit-card">
      <div className="visit-card__media">
        {v.cover_photo_id ? <img src={visitPhotoUrl(v.cover_photo_id)} alt="" loading="lazy" /> : <span aria-hidden="true">{v.venue_name.slice(0, 1)}</span>}
      </div>
      <h2>{v.venue_name}{v.is_favorite && <span className="muted" aria-label=", favourite"> ♥</span>}</h2>
      <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
        {VISIT_KIND_LABELS[v.kind]} · {formatDate(v.visited_on)}{(v.city || v.country) && ` · ${[v.city, v.country].filter(Boolean).join(', ')}`}
      </p>
      <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
        {v.tasting_count} {v.tasting_count === 1 ? 'tasting' : 'tastings'}{v.enjoyment !== null && ` · ${v.enjoyment}/10`}{v.would_return !== null && (v.would_return ? ' · would return' : ' · would not return')}{v.is_archived && ' · archived'}
      </p>
    </Link>
  )
}

// --- form ------------------------------------------------------------------------

export function VisitFormPage() {
  const { visitId } = useParams()
  const id = visitId ? Number(visitId) : null
  const valid = id === null || (Number.isInteger(id) && id > 0)
  const existing = useQuery({ queryKey: ['visit', id], queryFn: () => visits.get(id!), enabled: id !== null && valid })
  if (!valid) return <EmptyState title="This visit does not exist" action={<ButtonLink to="/explore">All visits</ButtonLink>} />
  if (id !== null) {
    if (existing.isPending) return <LoadingRows rows={6} label="Loading visit" />
    if (existing.isError) return <ErrorState error={existing.error} onRetry={() => void existing.refetch()} />
    return <VisitForm key={existing.data.updated_at} v={existing.data} />
  }
  return <VisitForm />
}

function VisitForm({ v }: { v?: VisitDetail }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const roasterList = useQuery({ queryKey: ['roasters', 'options'], queryFn: () => roasters.list({ limit: 200 }) })
  const [f, setF] = useState({
    venue: v?.venue_name ?? '', kind: v?.kind ?? ('cafe' as VisitKind), roasterId: v?.roaster ? String(v.roaster.id) : '',
    date: v?.visited_on ?? todayISO(), city: v?.city ?? '', country: v?.country ?? '', address: v?.address ?? '',
    website: v?.website ?? '', notes: v?.notes ?? '', enjoyment: v?.enjoyment != null ? String(v.enjoyment) : '',
    ret: v?.would_return == null ? '' : v.would_return ? 'yes' : 'no', fav: v?.is_favorite ?? false,
  })
  const set = (p: Partial<typeof f>) => setF((prev) => ({ ...prev, ...p }))
  const [problem, setProblem] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: () => {
      const body: VisitInput = {
        venue_name: f.venue.trim(), kind: f.kind, roaster_id: f.roasterId ? Number(f.roasterId) : null, visited_on: f.date,
        city: f.city.trim() || null, country: f.country.trim() || null, address: f.address.trim() || null,
        website: f.website.trim() || null, notes: f.notes.trim() || null, enjoyment: f.enjoyment ? Number(f.enjoyment) : null,
        would_return: f.ret === '' ? null : f.ret === 'yes', is_favorite: f.fav,
      }
      return v ? visits.update(v.id, body) : visits.create(body)
    },
    onSuccess: (r) => { invalidateSensory(qc); notify(v ? 'Visit updated' : 'Visit recorded'); navigate(`/explore/${r.id}`) },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    const p = !f.venue.trim() ? 'Name the place you visited.' : !f.date ? 'Choose the date of the visit.' : null
    setProblem(p)
    if (!p) save.mutate()
  }
  return (
    <>
      <PageHeader eyebrow="Exploration" title={v ? `Edit ${v.venue_name}` : 'Record a visit'}>Only the place and the date are needed.</PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        {(problem || save.isError) && <p className="form-banner" role="alert">{problem ?? errorMessage(save.error)}</p>}
        <section className="form-section">
          <div className="form-grid">
            <Field label="Place" required error={fieldError(save.error, 'venue_name')}><input className="input" value={f.venue} maxLength={120} onChange={(e) => set({ venue: e.target.value })} /></Field>
            <Field label="Kind" required>
              <select className="select" value={f.kind} onChange={(e) => set({ kind: e.target.value as VisitKind })}>
                {(Object.keys(VISIT_KIND_LABELS) as VisitKind[]).map((k) => <option key={k} value={k}>{VISIT_KIND_LABELS[k]}</option>)}
              </select>
            </Field>
            <Field label="Date" required error={fieldError(save.error, 'visited_on')}><input className="input" type="date" value={f.date} max={todayISO()} onChange={(e) => set({ date: e.target.value })} /></Field>
            <Field label="Roaster in your catalogue" hint="Only if the place is a roaster you track.">
              <select className="select" value={f.roasterId} onChange={(e) => set({ roasterId: e.target.value })}>
                <option value="">None</option>
                {roasterList.data?.items.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </Field>
            <Field label="City"><input className="input" value={f.city} maxLength={120} onChange={(e) => set({ city: e.target.value })} /></Field>
            <Field label="Country"><input className="input" value={f.country} maxLength={120} onChange={(e) => set({ country: e.target.value })} /></Field>
          </div>
          <Field label="Address"><input className="input" value={f.address} maxLength={5000} onChange={(e) => set({ address: e.target.value })} /></Field>
          <Field label="Website" error={fieldError(save.error, 'website')}><input className="input" type="url" value={f.website} maxLength={500} placeholder="https://" onChange={(e) => set({ website: e.target.value })} /></Field>
          <Field label="Notes"><textarea className="textarea" rows={4} maxLength={5000} value={f.notes} onChange={(e) => set({ notes: e.target.value })} /></Field>
          <div className="form-grid">
            <Field label="Enjoyment of the visit" unit="/ 10">
              <select className="select" value={f.enjoyment} onChange={(e) => set({ enjoyment: e.target.value })}>
                <option value="">Not rated</option>{[10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </Field>
            <Field label="Would you go back?">
              <select className="select" value={f.ret} onChange={(e) => set({ ret: e.target.value })}><option value="">Not decided</option><option value="yes">Yes</option><option value="no">No</option></select>
            </Field>
          </div>
          <label className="check"><input type="checkbox" checked={f.fav} onChange={(e) => set({ fav: e.target.checked })} /> Favourite place</label>
        </section>
        <div className="form-actions">
          <Button type="submit" variant="primary" pending={save.isPending}>{v ? 'Save changes' : 'Record visit'}</Button>
          <ButtonLink variant="quiet" to={v ? `/explore/${v.id}` : '/explore'}>Cancel</ButtonLink>
        </div>
      </form>
    </>
  )
}

// --- detail ------------------------------------------------------------------------

export function VisitPage() {
  const id = Number(useParams().visitId)
  const valid = Number.isInteger(id) && id > 0
  const v = useQuery({ queryKey: ['visit', id], queryFn: () => visits.get(id), enabled: valid })
  if (!valid) return <EmptyState title="This visit does not exist" action={<ButtonLink to="/explore">All visits</ButtonLink>} />
  if (v.isPending) return <LoadingRows rows={6} label="Loading visit" />
  if (v.isError) return <ErrorState error={v.error} onRetry={() => void v.refetch()} />
  return <VisitView v={v.data} />
}

function VisitView({ v }: { v: VisitDetail }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const [confirm, setConfirm] = useState(false)
  const archive = useMutation({
    mutationFn: () => (v.is_archived ? visits.restore(v.id) : visits.archive(v.id)),
    onSuccess: (r) => { invalidateSensory(qc); notify(r.is_archived ? 'Visit archived' : 'Visit restored') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({ mutationFn: () => visits.remove(v.id), onSuccess: () => { invalidateSensory(qc); notify('Visit deleted'); navigate('/explore') } })
  const hasRecords = v.tastings.length > 0 || v.cupping.length > 0
  const purchased = v.tastings.filter((t) => t.purchased)
  return (
    <>
      <PageHeader
        eyebrow={<>{VISIT_KIND_LABELS[v.kind]} · {formatDate(v.visited_on)}{v.is_favorite && ' · favourite'}{v.is_archived && ' · archived'}</>}
        title={v.venue_name}
        actions={<ButtonLink variant="primary" to={`/journal/new?visit=${v.id}&context=${KIND_CONTEXT[v.kind]}&date=${v.visited_on}`}>Add a tasting</ButtonLink>}
      >
        {[v.city, v.country].filter(Boolean).join(', ')}
        {v.roaster && <> · roaster <Link className="link" to={`/roasters/${v.roaster.id}`}>{v.roaster.name}</Link></>}
        {v.website && <> · <a className="link" href={v.website} target="_blank" rel="noreferrer noopener">website</a></>}
      </PageHeader>
      <SensoryNav />
      <div className="sx-detail" style={{ maxWidth: 'none' }}>
        <dl className="sx-facts">
          <dt>Enjoyment</dt><dd>{v.enjoyment !== null ? `${v.enjoyment} / 10` : 'not rated'}</dd>
          <dt>Go back?</dt><dd>{v.would_return === null ? 'not decided' : v.would_return ? 'yes' : 'no'}</dd>
          {v.address && <><dt>Address</dt><dd>{v.address}</dd></>}
        </dl>
        {v.notes && <p className="sx-prose">{v.notes}</p>}

        <section aria-labelledby="vt-h">
          <h2 id="vt-h" className="label" style={{ marginBottom: 8 }}>Coffees tasted here</h2>
          {v.tastings.length === 0 ? <p className="muted">None recorded yet.</p> : (
            <ul className="sx-entries">
              {v.tastings.map((t) => (
                <li key={t.id} className="sx-entry">
                  <div className="sx-entry__date">{CONTEXT_LABELS[t.context]}</div>
                  <div>
                    <h3 className="sx-entry__title"><Link to={`/journal/tastings/${t.id}`}>{entryName(t)}</Link></h3>
                    <p className="sx-entry__meta"><OriginTag origin={t.cupping ? 'cupping' : 'visit'} />{t.method && ` ${t.method}`}{t.purchased && ' · bought a bag'}</p>
                    {t.observed_notes.length > 0 && <div className="sx-entry__notes"><Notes notes={t.observed_notes} label="Observed notes" /></div>}
                  </div>
                  <div className="sx-entry__score">{t.enjoyment !== null ? <><strong className="num">{t.enjoyment}</strong> / 10</> : 'not rated'}</div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {purchased.length > 0 && (
          <section aria-labelledby="vp-h">
            <h2 id="vp-h" className="label" style={{ marginBottom: 8 }}>Brought home</h2>
            <p className="muted" style={{ fontSize: 'var(--text-sm)', marginBottom: 8 }}>Bags are tracked in your inventory, not here. Register the bag on the coffee to count it.</p>
            <ul className="stack" style={{ gap: 4 }}>
              {purchased.map((t) => (
                <li key={t.id}>{t.coffee ? <><Link className="link" to={`/coffees/${t.coffee.id}`}>{t.coffee.name}</Link> — register or view its bags there</> : <>{entryName(t)} — <Link className="link" to={`/journal/tastings/${t.id}/edit`}>link it to a catalogue coffee</Link> to register the bag</>}</li>
              ))}
            </ul>
          </section>
        )}

        {v.cupping.length > 0 && (
          <section aria-labelledby="vc-h">
            <h2 id="vc-h" className="label" style={{ marginBottom: 8 }}>Cupping here</h2>
            <ul className="stack" style={{ gap: 4 }}>{v.cupping.map((c) => <li key={c.id}><Link className="link" to={`/journal/cupping/${c.id}`}>{c.title}</Link> <span className="muted">· {c.sample_count} samples</span></li>)}</ul>
          </section>
        )}
        <div><ButtonLink size="sm" to={`/journal/cupping/new?visit=${v.id}`}>Start a cupping session here</ButtonLink></div>

        <VisitPhotos v={v} />

        <div className="sx-actions">
          <ButtonLink size="sm" to={`/explore/${v.id}/edit`}>Edit visit</ButtonLink>
          <Button size="sm" pending={archive.isPending} onClick={() => archive.mutate()}>{v.is_archived ? 'Restore' : 'Archive'}</Button>
          <Button size="sm" variant="danger" onClick={() => setConfirm(true)}>Delete</Button>
        </div>
      </div>
      <Dialog open={confirm} title={hasRecords ? 'This visit has records' : `Delete ${v.venue_name}?`}
        description={hasRecords ? 'Tastings or cupping sessions belong to this visit, so it is kept as history. Archive it to hide it from the list.' : 'The visit and its photos are removed permanently.'}
        onClose={() => setConfirm(false)} busy={remove.isPending}>
        {remove.isError && <p className="form-banner">{errorMessage(remove.error)}</p>}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={() => setConfirm(false)}>Cancel</Button>
          {hasRecords ? <Button variant="primary" pending={archive.isPending} onClick={() => { archive.mutate(); setConfirm(false) }} disabled={v.is_archived}>Archive instead</Button>
            : <Button variant="danger-solid" pending={remove.isPending} onClick={() => remove.mutate()}>Delete</Button>}
        </div>
      </Dialog>
    </>
  )
}

function VisitPhotos({ v }: { v: VisitDetail }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const input = useRef<HTMLInputElement>(null)
  const [progress, setProgress] = useState<number | null>(null)
  const upload = useMutation({
    mutationFn: (file: File) => visits.upload(v.id, file, null, setProgress),
    onSuccess: () => { invalidateSensory(qc); notify('Photo added') },
    onError: (e) => notify(errorMessage(e), 'error'),
    onSettled: () => setProgress(null),
  })
  const remove = useMutation({ mutationFn: (id: number) => visits.removePhoto(id), onSuccess: () => { invalidateSensory(qc); notify('Photo removed') }, onError: (e) => notify(errorMessage(e), 'error') })
  const full = v.photos.length >= MAX_PHOTOS
  return (
    <section aria-labelledby="vph-h">
      <h2 id="vph-h" className="label" style={{ marginBottom: 8 }}>Photos <span className="muted num">{v.photos.length}/{MAX_PHOTOS}</span></h2>
      {v.photos.length > 0 && (
        <ul className="visit-photos">
          {v.photos.map((p) => (
            <li key={p.id}>
              <figure>
                <img src={visitPhotoUrl(p.id)} alt={p.caption ?? `Photo from ${v.venue_name}`} loading="lazy" width={p.width} height={p.height} />
                <figcaption><span>{p.caption ?? ''}</span><button type="button" className="link" onClick={() => remove.mutate(p.id)}>Remove<span className="visually-hidden"> photo</span></button></figcaption>
              </figure>
            </li>
          ))}
        </ul>
      )}
      <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) upload.mutate(file) }} />
      <div style={{ marginTop: 8 }}>
        <Button size="sm" disabled={full} pending={upload.isPending} onClick={() => input.current?.click()}>
          {upload.isPending && progress !== null ? `Uploading ${Math.round(progress * 100)} %` : 'Add photo'}
        </Button>
        <span className="muted" style={{ fontSize: 'var(--text-sm)', marginLeft: 8 }}>{full ? 'Limit reached.' : 'JPEG, PNG or WebP, up to 10 MB.'}</span>
      </div>
    </section>
  )
}
