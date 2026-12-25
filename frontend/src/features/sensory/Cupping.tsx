import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { coffees } from '../../api/endpoints'
import { INTENSITIES, cupping, tastings, visits, type Cupping, type CuppingInput, type Tasting } from '../../api/sensory'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate, formatGrams, mgToGramsInput, parseGramsToMg } from '../../lib/format'
import { fieldError } from '../../lib/hooks'
import { StagesEditor } from './Journal'
import { AssessmentFields, CoffeeIdentity, DescriptorInput, Notes, SensoryNav } from './parts'
import { lettered, shownLabel, wasTasted } from './cups'
import { type Assessment, DIMENSION_LABELS, entryName, invalidateSensory, SCALE_NOTE, sessionSaved } from './sensoryFormat'

const PAGE = 25

function localInput(iso: string): string {
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// --- list ------------------------------------------------------------------------

export function CuppingListPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset')) || 0)
  const archived = params.get('archived') === '1'
  const list = useQuery({ queryKey: ['cuppings', { offset, archived }], queryFn: () => cupping.list({ limit: PAGE, offset, include_archived: archived }) })
  return (
    <>
      <PageHeader eyebrow="Sensory Journal" title="Cupping sessions" actions={<ButtonLink to="/journal/cupping/new" variant="primary">New session</ButtonLink>}>
        Taste several coffees side by side under the same preparation. A personal tool — not a certified cupping protocol.
      </PageHeader>
      <SensoryNav />
      <label className="check" style={{ marginBottom: 16 }}><input type="checkbox" checked={archived} onChange={(e) => setParams(e.target.checked ? { archived: '1' } : {})} /> Include archived</label>
      {list.isPending ? <LoadingRows rows={4} label="Loading sessions" /> : list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : list.data.items.length === 0 ? (
        <EmptyState title="No cupping sessions yet" action={<ButtonLink to="/journal/cupping/new" variant="primary">Set up a session</ButtonLink>}>
          Line up two or more coffees, taste them together, then note which you preferred and why.
        </EmptyState>
      ) : (
        <>
          <ul className="sx-entries">
            {list.data.items.map((s) => {
              const d = new Date(s.held_at)
              return (
                <li key={s.id} className={`sx-entry${s.is_archived ? ' is-archived' : ''}`}>
                  <div className="sx-entry__date"><strong className="num">{d.getDate()}</strong>{d.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}</div>
                  <div>
                    <h2 className="sx-entry__title"><Link to={`/journal/cupping/${s.id}`}>{s.title}</Link></h2>
                    <p className="sx-entry__meta">
                      {s.status === 'draft' ? 'In preparation' : 'Completed'}{s.blind && ' · blind'}{s.location && ` · ${s.location}`}{s.visit && ` · ${s.visit.name}`}{s.is_archived && ' · archived'}
                    </p>
                  </div>
                  <div className="sx-entry__score"><strong className="num">{s.sample_count}</strong> {s.sample_count === 1 ? 'sample' : 'samples'}</div>
                </li>
              )
            })}
          </ul>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => setParams({ ...(archived ? { archived: '1' } : {}), offset: String(o) })} />
        </>
      )}
    </>
  )
}

// --- create / edit session ---------------------------------------------------------

function SessionFields({ s, set, errors }: { s: Draft; set: (p: Partial<Draft>) => void; errors: unknown }) {
  const visitList = useQuery({ queryKey: ['visits', 'options'], queryFn: () => visits.list({ limit: 100 }) })
  return (
    <>
      <div className="form-grid">
        <Field label="Title" required error={fieldError(errors, 'title')}>
          <input className="input" value={s.title} maxLength={120} placeholder="e.g. Three Kenyans" onChange={(e) => set({ title: e.target.value })} />
        </Field>
        <Field label="When" required>
          <input className="input" type="datetime-local" value={s.held} onChange={(e) => set({ held: e.target.value })} />
        </Field>
        <Field label="Where">
          <input className="input" value={s.location} maxLength={120} onChange={(e) => set({ location: e.target.value })} />
        </Field>
        <Field label="During a visit">
          <select className="select" value={s.visitId} onChange={(e) => set({ visitId: e.target.value })}>
            <option value="">No visit</option>
            {visitList.data?.items.map((v) => <option key={v.id} value={v.id}>{v.venue_name} · {formatDate(v.visited_on)}</option>)}
          </select>
        </Field>
      </div>
      <Field label="Purpose" hint="What are you trying to learn?">
        <input className="input" value={s.purpose} maxLength={5000} onChange={(e) => set({ purpose: e.target.value })} />
      </Field>
      <h3 className="label">Preparation, the same for every sample</h3>
      <div className="form-grid">
        <Field label="Dose per cup" unit="g" error={s.dose && parseGramsToMg(s.dose) === null ? 'Enter grams, e.g. 11 or 12.5' : fieldError(errors, 'dose_mg')}>
          <input className="input" inputMode="decimal" value={s.dose} onChange={(e) => set({ dose: e.target.value })} />
        </Field>
        <Field label="Water per cup" unit="g" error={s.water && parseGramsToMg(s.water) === null ? 'Enter grams, e.g. 200' : fieldError(errors, 'water_mg')}>
          <input className="input" inputMode="decimal" value={s.water} onChange={(e) => set({ water: e.target.value })} />
        </Field>
        <Field label="Water temperature" unit="°C" error={s.temp && !/^\d{1,3}$/.test(s.temp) ? 'Whole degrees from 0 to 100.' : fieldError(errors, 'water_temp_c')}>
          <input className="input" inputMode="numeric" value={s.temp} onChange={(e) => set({ temp: e.target.value })} />
        </Field>
        <Field label="Grind">
          <input className="input" value={s.grind} maxLength={120} onChange={(e) => set({ grind: e.target.value })} />
        </Field>
      </div>
      <Field label="Preparation notes">
        <textarea className="textarea" rows={2} maxLength={5000} value={s.prepNotes} onChange={(e) => set({ prepNotes: e.target.value })} />
      </Field>
      <Field label="Session notes">
        <textarea className="textarea" rows={2} maxLength={5000} value={s.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
    </>
  )
}

interface Draft { title: string; held: string; location: string; visitId: string; purpose: string; dose: string; water: string; temp: string; grind: string; prepNotes: string; notes: string; blind: boolean }

function draftFrom(c?: Cupping, visitId?: string | null): Draft {
  return {
    title: c?.title ?? '', held: localInput(c?.held_at ?? new Date().toISOString()), location: c?.location ?? '',
    visitId: c?.visit ? String(c.visit.id) : visitId ?? '', purpose: c?.purpose ?? '',
    dose: c?.dose_mg ? mgToGramsInput(c.dose_mg) : '', water: c?.water_mg ? mgToGramsInput(c.water_mg) : '',
    temp: c?.water_temp_c != null ? String(c.water_temp_c) : '', grind: c?.grind_setting ?? '', prepNotes: c?.prep_notes ?? '',
    notes: c?.notes ?? '', blind: c?.blind ?? false,
  }
}

function toInput(d: Draft): CuppingInput | string {
  if (!d.title.trim()) return 'Give the session a title.'
  if (!d.held) return 'Choose when the session took place.'
  const dose = d.dose ? parseGramsToMg(d.dose) : null
  const water = d.water ? parseGramsToMg(d.water) : null
  if ((d.dose && dose === null) || (d.water && water === null)) return 'Check the dose and water amounts.'
  const temp = d.temp ? Number(d.temp) : null
  if (temp !== null && !(Number.isInteger(temp) && temp >= 0 && temp <= 100)) return 'Water temperature must be whole degrees from 0 to 100.'
  return {
    title: d.title.trim(), held_at: new Date(d.held).toISOString(), location: d.location.trim() || null,
    visit_id: d.visitId ? Number(d.visitId) : null, purpose: d.purpose.trim() || null, notes: d.notes.trim() || null,
    dose_mg: dose, water_mg: water, water_temp_c: temp, grind_setting: d.grind.trim() || null, prep_notes: d.prepNotes.trim() || null,
  }
}

export function NewCuppingPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const [d, setD] = useState<Draft>(() => draftFrom(undefined, params.get('visit')))
  const [problem, setProblem] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: (body: CuppingInput) => cupping.create({ ...body, blind: d.blind }),
    onSuccess: (c) => { invalidateSensory(qc); notify('Session created — now add the samples'); navigate(`/journal/cupping/${c.id}`) },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    const body = toInput(d)
    setProblem(typeof body === 'string' ? body : null)
    if (typeof body !== 'string') create.mutate(body)
  }
  return (
    <>
      <PageHeader eyebrow="Cupping" title="New cupping session">Set the table once; then add samples. Nothing here touches your inventory.</PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        {(problem || create.isError) && <p className="form-banner" role="alert">{problem ?? errorMessage(create.error)}</p>}
        <section className="form-section">
          <SessionFields s={d} set={(p) => setD((prev) => ({ ...prev, ...p }))} errors={create.error} />
          <label className="check"><input type="checkbox" checked={d.blind} onChange={(e) => setD((p) => ({ ...p, blind: e.target.checked }))} /> Blind tasting — hide which coffee each sample is until I reveal it</label>
          <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>Blind mode is a personal aid: it hides names and roaster notes on screen, it is not a secure protocol.</p>
        </section>
        <div className="form-actions">
          <Button type="submit" variant="primary" pending={create.isPending}>Create session</Button>
          <ButtonLink variant="quiet" to="/journal/cupping">Cancel</ButtonLink>
        </div>
      </form>
    </>
  )
}

// --- session page ------------------------------------------------------------------

export function CuppingPage() {
  const id = Number(useParams().sessionId)
  const valid = Number.isInteger(id) && id > 0
  const s = useQuery({ queryKey: ['cupping', id], queryFn: () => cupping.get(id), enabled: valid })
  if (!valid) return <EmptyState title="This cupping session does not exist" action={<ButtonLink to="/journal/cupping">All sessions</ButtonLink>} />
  if (s.isPending) return <LoadingRows rows={8} label="Loading session" />
  if (s.isError) return <ErrorState error={s.error} onRetry={() => void s.refetch()} />
  return <Session c={s.data} />
}

function Session({ c }: { c: Cupping }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const [dialog, setDialog] = useState<'edit' | 'complete' | 'delete' | 'reveal' | null>(null)
  const [view, setView] = useState<'assess' | 'compare'>(c.status === 'completed' ? 'compare' : 'assess')
  const done = (msg: string) => () => { invalidateSensory(qc); notify(msg) }
  const archive = useMutation({ mutationFn: () => (c.is_archived ? cupping.restore(c.id) : cupping.archive(c.id)), onSuccess: done(c.is_archived ? 'Session restored' : 'Session archived'), onError: (e) => notify(errorMessage(e), 'error') })
  const reveal = useMutation({ mutationFn: () => cupping.reveal(c.id), onSuccess: () => { done('Samples revealed — your assessments are unchanged')(); setDialog(null) } })
  const remove = useMutation({ mutationFn: () => cupping.remove(c.id), onSuccess: () => { done('Session deleted')(); navigate('/journal/cupping') } })
  const draft = c.status === 'draft'
  return (
    <>
      <PageHeader
        eyebrow={<>Cupping · {draft ? 'in preparation' : `completed ${formatDate(c.completed_at)}`}{c.blind && (c.identity_hidden ? ' · blind' : ' · blind, revealed')}</>}
        title={c.title}
        actions={draft ? <Button variant="primary" onClick={() => setDialog('complete')} disabled={c.sample_count === 0}>Complete session</Button> : undefined}
      >
        {formatDate(c.held_at)}{c.location && ` · ${c.location}`}{c.visit && <> · <Link className="link" to={`/explore/${c.visit.id}`}>{c.visit.name}</Link></>}
        {c.ratio && <> · {formatGrams(c.dose_mg!)} to {formatGrams(c.water_mg!)} ({c.ratio})</>}{c.water_temp_c !== null && ` · ${c.water_temp_c} °C`}{c.grind_setting && ` · grind ${c.grind_setting}`}
      </PageHeader>
      <SensoryNav />
      <div className="sx-detail" style={{ maxWidth: 'none' }}>
        {c.purpose && <p className="sx-prose">{c.purpose}</p>}
        {c.blind && c.identity_hidden && (
          <div className="sx-hint cup-blind">
            <span>Blind: names and roaster notes are hidden. Reveal when you have finished assessing — your scores stay as they are.</span>
            <Button size="sm" onClick={() => setDialog('reveal')}>Reveal samples</Button>
          </div>
        )}
        {!draft && c.conclusion && <section aria-label="Conclusion"><h2 className="label" style={{ marginBottom: 6 }}>Conclusion</h2><p className="sx-prose">{c.conclusion}</p></section>}
        <div><div className="segmented" role="group" aria-label="View">
          <button type="button" aria-pressed={view === 'assess'} onClick={() => setView('assess')}>Samples</button>
          <button type="button" aria-pressed={view === 'compare'} onClick={() => setView('compare')}>Side by side</button>
        </div></div>
        {view === 'assess' ? (
          <div className="cup-samples">
            {c.samples.length === 0 && <p className="muted">No samples yet. Add the coffees on the table below.</p>}
            {c.samples.map((t) => <SampleCard key={`${t.id}-${t.updated_at}`} t={t} c={c} />)}
            {draft ? <AddSample c={c} /> : <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>The session is completed: its samples are fixed, but you can still refine each assessment.</p>}
          </div>
        ) : <CompareTable c={c} />}
        <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>Cupping never deducts coffee from your inventory.</p>
        <div className="sx-actions">
          <Button size="sm" onClick={() => setDialog('edit')}>Edit session details</Button>
          {!draft && <Button size="sm" pending={archive.isPending} onClick={() => archive.mutate()}>{c.is_archived ? 'Restore' : 'Archive'}</Button>}
          {draft && <Button size="sm" variant="danger" onClick={() => setDialog('delete')}>Delete session</Button>}
        </div>
      </div>
      <EditSession c={c} open={dialog === 'edit'} onClose={() => setDialog(null)} />
      <CompleteDialog c={c} open={dialog === 'complete'} onClose={() => setDialog(null)} />
      <Dialog open={dialog === 'reveal'} title="Reveal the samples?" description="Names, roasters and roaster notes become visible. Your assessments do not change. This cannot be undone." onClose={() => setDialog(null)} busy={reveal.isPending}>
        {reveal.isError && <p className="form-banner">{errorMessage(reveal.error)}</p>}
        <div className="dialog__actions"><Button variant="quiet" onClick={() => setDialog(null)}>Not yet</Button><Button variant="primary" pending={reveal.isPending} onClick={() => reveal.mutate()}>Reveal</Button></div>
      </Dialog>
      <Dialog open={dialog === 'delete'} title="Delete this session?" description="The session and its samples are removed permanently." onClose={() => setDialog(null)} busy={remove.isPending}>
        {remove.isError && <p className="form-banner">{errorMessage(remove.error)}</p>}
        <div className="dialog__actions"><Button variant="quiet" onClick={() => setDialog(null)}>Cancel</Button><Button variant="danger-solid" pending={remove.isPending} onClick={() => remove.mutate()}>Delete</Button></div>
      </Dialog>
    </>
  )
}

function EditSession({ c, open, onClose }: { c: Cupping; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [d, setD] = useState<Draft>(() => draftFrom(c))
  const [problem, setProblem] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (body: CuppingInput) => cupping.update(c.id, c.status === 'draft' ? { ...body, blind: d.blind } : body),
    onSuccess: (updated) => { void sessionSaved(qc, updated); notify('Session updated'); onClose() },
  })
  return (
    <Dialog open={open} title="Session details" onClose={onClose} busy={save.isPending} size="wide">
      <form className="stack" style={{ gap: 16 }} noValidate onSubmit={(e) => { e.preventDefault(); const b = toInput(d); setProblem(typeof b === 'string' ? b : null); if (typeof b !== 'string') save.mutate(b) }}>
        {(problem || save.isError) && <p className="form-banner" role="alert">{problem ?? errorMessage(save.error)}</p>}
        <SessionFields s={d} set={(p) => setD((prev) => ({ ...prev, ...p }))} errors={save.error} />
        {c.status === 'draft' && !c.revealed_at && <label className="check"><input type="checkbox" checked={d.blind} onChange={(e) => setD((p) => ({ ...p, blind: e.target.checked }))} /> Blind tasting</label>}
        <div className="dialog__actions"><Button variant="quiet" onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" pending={save.isPending}>Save</Button></div>
      </form>
    </Dialog>
  )
}

function CompleteDialog({ c, open, onClose }: { c: Cupping; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [conclusion, setConclusion] = useState(c.conclusion ?? '')
  const [preferred, setPreferred] = useState(c.preferred_sample_id ? String(c.preferred_sample_id) : '')
  const complete = useMutation({
    mutationFn: () => cupping.complete(c.id, { conclusion: conclusion.trim() || null, preferred_sample_id: preferred ? Number(preferred) : null }),
    onSuccess: () => { invalidateSensory(qc); notify('Session completed'); onClose() },
  })
  const unassessed = c.samples.filter((t) => !wasTasted(t)).length
  return (
    <Dialog open={open} title="Complete the session" description="After this, samples can no longer be added or removed. You can still refine each assessment." onClose={onClose} busy={complete.isPending}>
      <form className="stack" style={{ gap: 16 }} onSubmit={(e) => { e.preventDefault(); complete.mutate() }}>
        {unassessed > 0 && <p className="sx-hint">{unassessed} of {c.sample_count} samples have no assessment yet. That is allowed.</p>}
        <Field label="Preferred sample">
          <select className="select" value={preferred} onChange={(e) => setPreferred(e.target.value)}>
            <option value="">No preference</option>
            {lettered(c.samples).map((t) => <option key={t.id} value={t.id}>{shownLabel(t)}{!t.identity_hidden && (t.coffee?.name ?? t.coffee_label) ? ` — ${t.coffee?.name ?? t.coffee_label}` : ''}</option>)}
          </select>
        </Field>
        <Field label="Conclusion" hint="What did you learn?">
          <textarea className="textarea" rows={4} maxLength={5000} value={conclusion} onChange={(e) => setConclusion(e.target.value)} />
        </Field>
        {complete.isError && <p className="form-banner">{errorMessage(complete.error)}</p>}
        <div className="dialog__actions"><Button variant="quiet" onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" pending={complete.isPending}>Complete</Button></div>
      </form>
    </Dialog>
  )
}

function AddSample({ c }: { c: Cupping }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [label, setLabel] = useState('')
  const [coffeeId, setCoffeeId] = useState<number | null>(null)
  const [coffeeLabel, setCoffeeLabel] = useState('')
  const [roasterLabel, setRoasterLabel] = useState('')
  const add = useMutation({
    mutationFn: () => cupping.addSample(c.id, {
      ...(label.trim() ? { sample_label: label.trim() } : {}), coffee_id: coffeeId,
      coffee_label: coffeeLabel.trim() || null, roaster_label: roasterLabel.trim() || null,
    }),
    onSuccess: () => { invalidateSensory(qc); notify('Sample added'); setLabel(''); setCoffeeId(null); setCoffeeLabel(''); setRoasterLabel('') },
  })
  return (
    <form className="panel" aria-labelledby="add-sample-h" onSubmit={(e) => { e.preventDefault(); add.mutate() }}>
      <div className="panel__head"><h2 id="add-sample-h">Add a sample</h2><span className="muted">No bag needed</span></div>
      <div className="panel__body stack" style={{ gap: 16 }}>
        {add.isError && <p className="form-banner" role="alert">{errorMessage(add.error)}</p>}
        <Field label="Sample label" hint="Leave empty for the next letter (A, B, C…)" error={fieldError(add.error, 'sample_label')}>
          <input className="input" value={label} maxLength={120} onChange={(e) => setLabel(e.target.value)} />
        </Field>
        <CoffeeIdentity coffeeId={coffeeId} coffeeLabel={coffeeLabel} roasterLabel={roasterLabel}
          onChange={(p) => { if ('coffeeId' in p) setCoffeeId(p.coffeeId ?? null); if (p.coffeeLabel !== undefined) setCoffeeLabel(p.coffeeLabel); if (p.roasterLabel !== undefined) setRoasterLabel(p.roasterLabel) }} />
        {c.blind && <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>Blind session: once added, this identity is hidden until you reveal.</p>}
        <div><Button type="submit" pending={add.isPending}>Add sample</Button></div>
      </div>
    </form>
  )
}

function assessmentOf(t: Tasting): Assessment {
  return Object.fromEntries([...INTENSITIES, 'balance', 'enjoyment'].map((k) => [k, t[k as keyof Assessment]])) as Assessment
}

function SampleCard({ t, c }: { t: Tasting; c: Cupping }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [open, setOpen] = useState(false)
  const [v, setV] = useState<Assessment>(() => assessmentOf(t))
  const [notes, setNotes] = useState(t.observed_notes)
  const [stages, setStages] = useState(t.stages)
  const [comment, setComment] = useState(t.notes ?? '')
  const [explore, setExplore] = useState(t.would_buy === true)
  const save = useMutation({
    mutationFn: () => {
      if (stages.some((s) => !s.label.trim())) throw new Error('Give every stage a name or remove it.')
      return tastings.update(t.id, { ...v, observed_notes: notes, stages, notes: comment.trim() || null, would_buy: explore ? true : t.would_buy === true ? null : t.would_buy })
    },
    onSuccess: () => { invalidateSensory(qc); notify(`Sample ${label} saved`) },
  })
  const removeSample = useMutation({ mutationFn: () => tastings.remove(t.id), onSuccess: () => { invalidateSensory(qc); notify(`Sample ${label} removed`) }, onError: (e) => notify(errorMessage(e), 'error') })
  const wish = useMutation({ mutationFn: () => coffees.update(t.coffee!.id, { is_wishlisted: true }), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['coffees'] }); notify('Added to your wishlist') }, onError: (e) => notify(errorMessage(e), 'error') })
  const preferred = c.preferred_sample_id === t.id
  const label = shownLabel(lettered(c.samples).find((s) => s.id === t.id) ?? t)
  return (
    <article className={`cup-sample${preferred ? ' is-preferred' : ''}`} aria-labelledby={`s-${t.id}`}>
      <header className="cup-sample__head">
        <span className="cup-sample__label" aria-hidden="true">{label}</span>
        <div className="cup-sample__name">
          <h3 id={`s-${t.id}`}><span className="visually-hidden">Sample {label}: </span>{entryName(t)}</h3>
          <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
            {[!t.identity_hidden && (t.roaster?.name ?? t.roaster_label), preferred && 'preferred', t.would_buy && 'worth exploring',
              t.enjoyment !== null && `${t.enjoyment}/10`].filter(Boolean).join(' · ') || 'not assessed yet'}
          </p>
        </div>
        <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Close' : 'Assess'}</Button>
      </header>
      {!open ? (
        (t.observed_notes.length > 0 || t.roaster_notes.length > 0) && (
          <div className="cup-sample__body">
            <Notes notes={t.observed_notes} label="Observed notes" />
            {t.roaster_notes.length > 0 && <div><span className="muted" style={{ fontSize: 'var(--text-xs)' }}>Roaster notes: </span><Notes notes={t.roaster_notes} roaster label="Roaster notes" /></div>}
          </div>
        )
      ) : (
        <form className="cup-sample__body" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
          {save.isError && <p className="form-banner" role="alert">{errorMessage(save.error)}</p>}
          <DescriptorInput value={notes} onChange={setNotes} coffeeId={t.identity_hidden ? null : t.coffee?.id} compact />
          <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>{SCALE_NOTE}</p>
          <AssessmentFields v={v} set={(p) => setV((prev) => ({ ...prev, ...p }))} />
          <details>
            <summary>Temperature stages (hot, warm, cool…)</summary>
            <div style={{ marginTop: 12 }}><StagesEditor stages={stages} onChange={setStages} coffeeId={t.identity_hidden ? null : t.coffee?.id} /></div>
          </details>
          <Field label="Notes"><textarea className="textarea" rows={2} maxLength={5000} value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
          <label className="check"><input type="checkbox" checked={explore} onChange={(e) => setExplore(e.target.checked)} /> Worth exploring further</label>
          <div className="sx-actions">
            <Button type="submit" variant="primary" pending={save.isPending}>Save sample {label}</Button>
            <ButtonLink size="sm" variant="quiet" to={`/journal/tastings/${t.id}`}>Full record</ButtonLink>
            {t.coffee && !t.identity_hidden && <Button size="sm" pending={wish.isPending} onClick={() => wish.mutate()}>Add coffee to wishlist</Button>}
            {c.status === 'draft' && <Button size="sm" variant="danger" pending={removeSample.isPending} onClick={() => removeSample.mutate()}>Remove sample</Button>}
          </div>
        </form>
      )}
    </article>
  )
}

function CompareTable({ c }: { c: Cupping }) {
  if (c.samples.length === 0) return <p className="muted">No samples to compare yet.</p>
  const cell = (n: number | null) => (n === null ? <td className="num is-missing">—<span className="visually-hidden">not assessed</span></td> : <td className="num">{n}</td>)
  return (
    <div className="cup-table-wrap">
      <table className="cup-table">
        <caption className="visually-hidden">Samples side by side. A dash means not assessed.</caption>
        <thead>
          <tr><th scope="col">Sample</th>{lettered(c.samples).map((t) => <th key={t.id} scope="col">{shownLabel(t)}{c.preferred_sample_id === t.id && ' ★'}<div className="muted" style={{ fontWeight: 400 }}>{entryName(t)}</div></th>)}</tr>
        </thead>
        <tbody>
          {([...INTENSITIES, 'balance'] as const).map((k) => (
            <tr key={k}><th scope="row">{DIMENSION_LABELS[k]} <span className="muted">{k === 'balance' ? '1–5' : '0–5'}</span></th>{c.samples.map((t) => <Fragment key={t.id}>{cell(t[k])}</Fragment>)}</tr>
          ))}
          <tr><th scope="row">Enjoyment <span className="muted">1–10</span></th>{c.samples.map((t) => <Fragment key={t.id}>{cell(t.enjoyment)}</Fragment>)}</tr>
          <tr><th scope="row">Observed</th>{c.samples.map((t) => <td key={t.id}>{t.observed_notes.join(', ') || <span className="is-missing">—</span>}</td>)}</tr>
          <tr><th scope="row">Worth exploring</th>{c.samples.map((t) => <td key={t.id}>{t.would_buy ? 'yes' : '—'}</td>)}</tr>
        </tbody>
      </table>
      {c.preferred_sample_id && <p className="muted" style={{ fontSize: 'var(--text-sm)', marginTop: 8 }}>★ preferred sample</p>}
    </div>
  )
}
