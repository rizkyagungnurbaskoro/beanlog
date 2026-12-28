import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, useSyncExternalStore, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { errorMessage } from '../../api/client'
import { coffees } from '../../api/endpoints'
import {
  INTENSITIES,
  journal,
  tastings,
  visits,
  type Context,
  type JournalContext,
  type JournalQuery,
  type Origin,
  type Stage,
  type Tasting,
  type TastingInput,
} from '../../api/sensory'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows, StaleNotice } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { fieldError } from '../../lib/hooks'
import { todayISO } from '../../lib/format'
import { useCoffeeOptions } from '../brewing/params'
import { AssessmentFields, CoffeeIdentity, DescriptorInput, Notes, OriginTag, PlaceRow, ProfileBars, SensoryNav } from './parts'
import { type Assessment, CONTEXT_LABELS, invalidateSensory, contextOptions, entryHref, entryName, hasProfile, normalizeNote, ORIGIN_LABELS, SCALE_NOTE, STAGE_SUGGESTIONS, whenText } from './sensoryFormat'
import { TasteStrip } from '../intelligence/Contextual'
import { CupList } from './Cup'
import { REREAD, useConfirmed, useEntryRecords } from './cupSessions'
import { CUP_TABLES, cupName, plainSampleName, shownLabel, tableOf, tasteHeadline, whileRereading } from './cups'
import { FinishedCupping, UnfinishedCupping } from './LastCupping'

const PAGE = 24
const PHONE = '(max-width: 859px)'

function usePhone(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia(PHONE)
      media.addEventListener('change', changed)
      return () => media.removeEventListener('change', changed)
    },
    () => window.matchMedia(PHONE).matches,
    () => false,
  )
}

// --- the table -------------------------------------------------------------------

export function JournalPage() {
  const [params, setParams] = useSearchParams()
  const get = (k: string) => params.get(k) ?? ''
  const offset = Math.max(0, Number(get('offset')) || 0)
  const query: JournalQuery = {
    q: get('q') || undefined,
    coffee_id: Number(get('coffee')) || undefined,
    context: (get('context') || undefined) as JournalContext | undefined,
    origin: (get('origin') || undefined) as Origin | undefined,
    min_enjoyment: Number(get('min')) || undefined,
    note: get('note') || undefined,
    date_from: get('from') || undefined,
    date_to: get('to') || undefined,
    include_archived: get('archived') === '1' || undefined,
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['journal', query], queryFn: () => journal.list(query), ...REREAD })
  const summary = useQuery({ queryKey: ['journal-summary'], queryFn: journal.summary, ...REREAD })
  const options = useCoffeeOptions()
  const [q, setQ] = useState(get('q'))
  const [lastQ, setLastQ] = useState(get('q'))
  if (get('q') !== lastQ) { setLastQ(get('q')); setQ(get('q')) }
  const update = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    if (!('offset' in patch)) next.delete('offset')
    setParams(next)
  }
  const filtered = ['q', 'coffee', 'context', 'origin', 'min', 'note', 'from', 'to', 'archived'].some((k) => params.get(k))
  const badRange = !!(query.date_from && query.date_to && query.date_from > query.date_to)
  const [open, setOpen] = useState(filtered)
  const headline = tasteHeadline(summary.data)
  const entries = list.data?.items ?? []
  const lookup = useEntryRecords(entries)
  const listConfirmed = useConfirmed(list, ['journal', query])
  const summaryConfirmed = useConfirmed(summary, ['journal-summary'])
  const cups = entries.map((e) => ({ table: tableOf(e.context), cup: whileRereading(lookup.cupOf(e), !listConfirmed || lookup.rereading) }))
  const phone = usePhone()
  // A link elsewhere on the page can set a filter: open the disclosure that shows it.
  const search = params.toString()
  const [lastSearch, setLastSearch] = useState(search)
  if (search !== lastSearch) { setLastSearch(search); if (filtered) setOpen(true) }

  return (
    <div className="taste-page">
      <section className="taste-band" aria-labelledby="taste-h">
        <header className="taste-band__head">
          <div>
            <h1 id="taste-h">{headline.title}</h1>
            <p className="taste-band__lede">{headline.basis && `${headline.basis} `}Cup colour is the first note noticed, the number is your enjoyment out of 10.</p>
          </div>
          <div className="taste-band__aside">
            <div className="taste-band__tools">
              <SensoryNav className="page-header__links" />
              <details className="taste-filter__control" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
                <summary className="taste-filter__toggle" aria-expanded={open} aria-controls="taste-filter-panel">Search and filter</summary>
              </details>
            </div>
            <ButtonLink to="/journal/new" variant="primary">Record a tasting</ButtonLink>
          </div>
        </header>

        {open && (
          <div className="taste-filter" id="taste-filter-panel">
            <form className="sx-filters" role="search" aria-label="Filter the journal" onSubmit={(e) => { e.preventDefault(); update({ q: q.trim() }) }}>
              <div className="sx-filters__row">
                <Field label="Search" className="field--wide">
                  <input className="input" type="search" value={q} maxLength={200} placeholder="Coffee, roaster, note, venue" onChange={(e) => setQ(e.target.value)} />
                </Field>
                <Field label="Coffee">
                  <select className="select" value={get('coffee')} onChange={(e) => update({ coffee: e.target.value })}>
                    <option value="">Any coffee</option>
                    {options.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Field>
                <Field label="Context">
                  <select className="select" value={get('context')} onChange={(e) => update({ context: e.target.value })}>
                    <option value="">Any context</option>
                    {(Object.keys(CONTEXT_LABELS) as JournalContext[]).map((c) => <option key={c} value={c}>{CONTEXT_LABELS[c]}</option>)}
                  </select>
                </Field>
                <Field label="Record">
                  <select className="select" value={get('origin')} onChange={(e) => update({ origin: e.target.value })}>
                    <option value="">All records</option>
                    {(Object.keys(ORIGIN_LABELS) as Origin[]).map((o) => <option key={o} value={o}>{ORIGIN_LABELS[o]}</option>)}
                  </select>
                </Field>
              </div>
              <div className="sx-filters__row">
                <Field label="Enjoyment at least">
                  <select className="select" value={get('min')} onChange={(e) => update({ min: e.target.value })}>
                    <option value="">Any</option>
                    {[9, 8, 7, 6, 5].map((n) => <option key={n} value={n}>{n} / 10</option>)}
                  </select>
                </Field>
                <Field label="Observed note">
                  <input className="input" value={get('note')} maxLength={60} placeholder="e.g. jasmine" onChange={(e) => update({ note: normalizeNote(e.target.value) })} />
                </Field>
                <Field label="From"><input className="input" type="date" value={get('from')} onChange={(e) => update({ from: e.target.value })} /></Field>
                <Field label="To" error={badRange ? 'The end date is before the start date.' : undefined}><input className="input" type="date" value={get('to')} onChange={(e) => update({ to: e.target.value })} /></Field>
              </div>
              <div className="sx-filters__row">
                <label className="check"><input type="checkbox" checked={get('archived') === '1'} onChange={(e) => update({ archived: e.target.checked ? '1' : '' })} /> Include archived</label>
                <Button type="submit" size="sm">Search</Button>
                {filtered && <Button size="sm" variant="quiet" onClick={() => { setQ(''); setParams(new URLSearchParams()) }}>Clear filters</Button>}
              </div>
            </form>
          </div>
        )}

        {badRange ? <p>The end date is before the start date. Change it under search and filter.</p> : list.isPending ? <LoadingRows rows={4} label="Loading journal" /> : list.isError ? (
          <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        ) : list.data.items.length === 0 ? (
          filtered ? <EmptyState title="Nothing matches these filters">Try a wider date range or clear a filter.</EmptyState> : (
            <EmptyState title="Your journal is empty" action={<ButtonLink to="/journal/new" variant="primary">Add your first tasting</ButtonLink>}>
              Review a brew in the Brewing Lab or add a tasting from a café, a roastery or a cupping. It all lands here.
            </EmptyState>
          )
        ) : (
          <>
            {lookup.failed && <StaleNotice title="Could not load your notes" error={lookup.failed.error} onRetry={() => void lookup.failed!.refetch()} />}
            <p className="muted num" aria-live="polite">{list.data.total} {list.data.total === 1 ? 'entry' : 'entries'}</p>
            <div className="taste-tables">
              {CUP_TABLES.map(([table, title]) => {
                const shown = cups.filter((c) => c.table === table).map((c) => c.cup)
                return (
                  <section key={table} aria-labelledby={`table-${table}`}>
                    <h2 className="taste-tables__head" id={`table-${table}`}>{title} <span className="figure-type">{shown.length}</span></h2>
                    {shown.length > 0 ? <CupList cups={shown} label={title} /> : <p className="muted">No cups here.</p>}
                  </section>
                )
              })}
            </div>
            <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: String(o) })} />
          </>
        )}
      </section>

      <div className="taste-lower">
        {/* On a phone the cup still waiting comes first, in focus order too. */}
        {phone && <UnfinishedCupping />}
        <div className="taste-lower__main"><FinishedCupping /></div>
        <div className="taste-lower__side">
          {!phone && <UnfinishedCupping />}
          <RecentPlaces />
        </div>
      </div>

      <TasteStrip />
      {summary.data?.entries !== 0 && (
        <details className="taste-more">
          <summary>More from your journal</summary>
          <SummaryAside summary={summary} confirmed={summaryConfirmed} />
        </details>
      )}
    </div>
  )
}

function RecentPlaces() {
  const query = { limit: 3, status: 'active' as const }
  const list = useQuery({ queryKey: ['visits', query], queryFn: () => visits.list(query) })
  return (
    <section className="taste-places" aria-labelledby="places-h">
      <h2 id="places-h">Places you tasted</h2>
      {list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} title="Could not load your places" /> : list.data && (
        list.data.items.length === 0 ? <p className="muted">No visits yet.</p> : <ul className="places">{list.data.items.map((v) => <li key={v.id}><PlaceRow v={v} /></li>)}</ul>
      )}
      <div className="taste-actions">
        <Link className="taste-link" to="/explore/new">Record a visit</Link>
        <Link className="taste-link" to="/explore">All places</Link>
      </div>
    </section>
  )
}

function SummaryAside({ summary, confirmed }: { confirmed: boolean; summary: ReturnType<typeof useQuery<Awaited<ReturnType<typeof journal.summary>>>> }) {
  if (summary.isPending) return <aside className="sx-aside"><LoadingRows rows={4} label="Loading summary" /></aside>
  if (summary.isError) return <aside className="sx-aside"><ErrorState error={summary.error} onRetry={() => void summary.refetch()} title="Summary unavailable" /></aside>
  const s = summary.data
  if (s.entries === 0) return null
  return (
    <aside className="sx-aside" aria-label="Journal summary">
      <div className="sx-kpis">
        <div><strong className="num">{s.entries}</strong><span>entries</span></div>
        <div><strong className="num">{s.coffees_tasted}</strong><span>catalogue coffees</span></div>
        <div><strong className="num">{s.cupping_sessions}</strong><span>cupping sessions</span></div>
      </div>
      <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
        {s.brew_reviews} brew reviews and {s.tastings} tastings; {s.rated} rated, {s.unidentified} not linked to a catalogue coffee.
      </p>
      {s.top_descriptors.length > 0 && (
        <section>
          <h2>Notes you notice most</h2>
          <p className="muted" style={{ fontSize: 'var(--text-xs)', marginBottom: 6 }}>Counted per entry, across {s.descriptors_basis} entries with notes.</p>
          <ol>{s.top_descriptors.slice(0, 8).map((c) => <li key={c.label} className="sx-stat"><Link className="link" to={`/journal?note=${encodeURIComponent(c.label)}`}>{c.label}</Link><span className="num muted">{c.count}</span></li>)}</ol>
        </section>
      )}
      {s.highest_rated.length > 0 && (
        <section>
          <h2>Highest enjoyment</h2>
          <ol>{s.highest_rated.map((h) => <li key={`${h.source}-${h.id}`} className="sx-stat"><Link className="link" to={entryHref(h)}>{h.origin === 'cupping' && !confirmed ? plainSampleName(null) : h.name}</Link><span className="num muted">{h.enjoyment}/10</span></li>)}</ol>
        </section>
      )}
      {(s.countries.length > 0 || s.processes.length > 0) && (
        <section>
          <h2>Explored</h2>
          <ul>
            {s.countries.slice(0, 5).map((c) => <li key={c.label} className="sx-stat"><span>{c.label}</span><span className="num muted">{c.count} {c.count === 1 ? 'coffee' : 'coffees'}</span></li>)}
            {s.processes.slice(0, 4).map((c) => <li key={`p-${c.label}`} className="sx-stat"><span>{c.label} process</span><span className="num muted">{c.count}</span></li>)}
          </ul>
        </section>
      )}
      {/* A favourite can be known only from a sample that has since turned blind. */}
      {confirmed && s.favorite_coffees.length > 0 && (
        <section>
          <h2>Favourites you have tasted</h2>
          <ul>{s.favorite_coffees.map((c) => <li key={c.id}><Link className="link" to={`/coffees/${c.id}`}>{c.name}</Link></li>)}</ul>
        </section>
      )}
    </aside>
  )
}

// --- tasting form ----------------------------------------------------------------

const EMPTY: Assessment = {
  aroma: null, sweetness: null, acidity: null, body: null, clarity: null, bitterness: null, astringency: null,
  aftertaste: null, balance: null, enjoyment: null,
}

function triState(v: boolean | null): string {
  return v === null ? '' : v ? 'yes' : 'no'
}
function fromTri(s: string): boolean | null {
  return s === '' ? null : s === 'yes'
}

export function StagesEditor({ stages, onChange, coffeeId }: { stages: Stage[]; onChange: (s: Stage[]) => void; coffeeId?: number | null }) {
  const used = new Set(stages.map((s) => s.label.toLowerCase()))
  const next = STAGE_SUGGESTIONS.find((l) => !used.has(l)) ?? ''
  const set = (i: number, patch: Partial<Stage>) => onChange(stages.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  return (
    <div className="stack" style={{ gap: 12 }}>
      {stages.map((s, i) => (
        <fieldset key={i} className="sx-stage-edit">
          <legend className="visually-hidden">Stage {i + 1}</legend>
          <div className="form-grid">
            <Field label="Stage" required>
              <input className="input" value={s.label} maxLength={120} list="stage-labels" onChange={(e) => set(i, { label: e.target.value })} />
            </Field>
            <Field label="Measured temperature" unit="°C" hint="Only if you measured it.">
              <input className="input" inputMode="numeric" value={s.temperature_c ?? ''} onChange={(e) => {
                const n = e.target.value.trim() === '' ? null : Number(e.target.value)
                set(i, { temperature_c: n !== null && Number.isInteger(n) && n >= 0 && n <= 100 ? n : null })
              }} />
            </Field>
          </div>
          <DescriptorInput label={`Notes at ${s.label || 'this stage'}`} value={s.observed_notes} onChange={(v) => set(i, { observed_notes: v })} coffeeId={coffeeId} compact />
          <Field label="Comment">
            <input className="input" value={s.notes ?? ''} maxLength={5000} onChange={(e) => set(i, { notes: e.target.value || null })} />
          </Field>
          <div><Button size="sm" variant="quiet" onClick={() => onChange(stages.filter((_, j) => j !== i))}>Remove stage</Button></div>
        </fieldset>
      ))}
      <datalist id="stage-labels">{STAGE_SUGGESTIONS.map((l) => <option key={l} value={l} />)}</datalist>
      {stages.length < 6 && (
        <div><Button size="sm" onClick={() => onChange([...stages, { label: next, temperature_c: null, observed_notes: [], notes: null }])}>Add a stage{next ? ` (${next})` : ''}</Button></div>
      )}
    </div>
  )
}

function useTastingDraft(t?: Tasting) {
  const [assess, setAssess] = useState<Assessment>(() => (t ? Object.fromEntries([...INTENSITIES, 'balance', 'enjoyment'].map((k) => [k, t[k as keyof Assessment]])) as Assessment : EMPTY))
  const [notes, setNotes] = useState<string[]>(t?.observed_notes ?? [])
  const [stages, setStages] = useState<Stage[]>(t?.stages ?? [])
  const [comment, setComment] = useState(t?.notes ?? '')
  const [repeat, setRepeat] = useState(triState(t?.would_repeat ?? null))
  const [buy, setBuy] = useState(triState(t?.would_buy ?? null))
  return { assess, setAssess, notes, setNotes, stages, setStages, comment, setComment, repeat, setRepeat, buy, setBuy }
}

function stageErrors(stages: Stage[]): string | null {
  return stages.some((s) => !s.label.trim()) ? 'Give every stage a name (for example hot, warm, cool) or remove it.' : null
}

export function TastingFormPage() {
  const { tastingId } = useParams()
  const id = tastingId ? Number(tastingId) : null
  const valid = id === null || (Number.isInteger(id) && id > 0)
  const existing = useQuery({ queryKey: ['tasting', id], queryFn: () => tastings.get(id!), enabled: id !== null && valid })
  if (!valid) return <EmptyState title="This tasting does not exist" action={<ButtonLink to="/journal">Journal</ButtonLink>} />
  if (id !== null) {
    if (existing.isPending) return <LoadingRows rows={8} label="Loading tasting" />
    if (existing.isError) return <ErrorState error={existing.error} onRetry={() => void existing.refetch()} />
    return <TastingForm key={existing.data.updated_at} existing={existing.data} />
  }
  return <TastingForm />
}

function TastingForm({ existing }: { existing?: Tasting }) {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const isSample = !!existing?.cupping
  const visitParam = Number(params.get('visit')) || null
  const [context, setContext] = useState<Context>(existing?.context ?? ((params.get('context') as Context) || 'home'))
  const [coffeeId, setCoffeeId] = useState<number | null>(existing?.coffee?.id ?? (Number(params.get('coffee')) || null))
  const [coffeeLabel, setCoffeeLabel] = useState(existing?.coffee_label ?? '')
  const [roasterLabel, setRoasterLabel] = useState(existing?.roaster_label ?? '')
  const [date, setDate] = useState(existing ? todayISO(new Date(existing.tasted_at)) : params.get('date') || todayISO())
  const [method, setMethod] = useState(existing?.method ?? '')
  const [prep, setPrep] = useState(existing?.preparation ?? '')
  const [purchased, setPurchased] = useState(existing?.purchased ?? false)
  const d = useTastingDraft(existing)
  const [error, setError] = useState<string | null>(null)
  const visitId = existing ? existing.visit?.id ?? null : visitParam

  const save = useMutation({
    mutationFn: () => {
      const body: TastingInput = {
        ...d.assess,
        observed_notes: d.notes,
        stages: d.stages.map((s) => ({ ...s, label: s.label.trim() })),
        notes: d.comment.trim() || null,
        would_repeat: fromTri(d.repeat),
        would_buy: fromTri(d.buy),
        preparation: prep.trim() || null,
      }
      if (!existing?.identity_hidden) {
        // A blind sample's identity is never sent back while hidden, so it cannot be erased.
        Object.assign(body, { coffee_label: coffeeLabel.trim() || null, roaster_label: roasterLabel.trim() || null, coffee_id: coffeeId })
      }
      if (!isSample) {
        Object.assign(body, { context, method: method.trim() || null, purchased, visit_id: visitId })
        if (!existing || date !== todayISO(new Date(existing.tasted_at))) body.tasted_on = date
      }
      return existing ? tastings.update(existing.id, body) : tastings.create(body)
    },
    onSuccess: (t) => {
      invalidateSensory(qc)
      notify(existing ? 'Tasting updated' : 'Tasting added to your journal')
      navigate(`/journal/tastings/${t.id}`)
    },
  })
  function submit(e: FormEvent) {
    e.preventDefault()
    const problem = stageErrors(d.stages) ?? (!isSample && !date ? 'Choose the date of the tasting.' : null)
    setError(problem)
    if (!problem) save.mutate()
  }
  const coffee = useCoffeeOptions().data?.items.find((c) => c.id === coffeeId)
  return (
    <>
      <PageHeader eyebrow={isSample ? `Cupping · ${existing!.cupping!.title}` : 'Sensory Journal'} title={existing ? (isSample ? (shownLabel(existing) ? `Sample ${shownLabel(existing)}` : 'Blind sample') : 'Edit tasting') : 'Add a tasting'}>
        {isSample ? 'Assess this sample. Its date and context come from the cupping session.' : 'Only what you remember matters. Everything except the date is optional — you can return and add more.'}
      </PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        {(error || save.isError) && <p className="form-banner" role="alert">{error ?? errorMessage(save.error)}</p>}
        <section className="form-section" aria-labelledby="t1">
          <div className="form-section__head"><h2 id="t1">What and where</h2></div>
          {!isSample && (
            <div className="form-grid">
              <Field label="Date" required error={fieldError(save.error, 'tasted_on')}>
                <input className="input" type="date" value={date} max={todayISO()} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field label="Context" required>
                <select className="select" value={context} onChange={(e) => setContext(e.target.value as Context)}>
                  {contextOptions().map((c) => <option key={c} value={c}>{CONTEXT_LABELS[c]}</option>)}
                </select>
              </Field>
              <Field label="How it was prepared" hint="e.g. V60, espresso, batch brew">
                <input className="input" value={method} maxLength={120} onChange={(e) => setMethod(e.target.value)} />
              </Field>
            </div>
          )}
          {existing?.identity_hidden ? (
            <p className="sx-hint">This is a blind sample: its identity stays hidden until you reveal the session.</p>
          ) : (
            <CoffeeIdentity
              coffeeId={coffeeId} coffeeLabel={coffeeLabel} roasterLabel={roasterLabel}
              onChange={(p) => { if ('coffeeId' in p) setCoffeeId(p.coffeeId ?? null); if (p.coffeeLabel !== undefined) setCoffeeLabel(p.coffeeLabel); if (p.roasterLabel !== undefined) setRoasterLabel(p.roasterLabel) }}
            />
          )}
          {visitId && !isSample && <p className="muted">Linked to a visit. <Link className="link" to={`/explore/${visitId}`}>Open the visit</Link></p>}
          <Field label="Preparation details">
            <textarea className="textarea" rows={2} maxLength={5000} value={prep} onChange={(e) => setPrep(e.target.value)} />
          </Field>
        </section>

        <section className="form-section" aria-labelledby="t2">
          <div className="form-section__head"><h2 id="t2">What you noticed</h2><p>{SCALE_NOTE}</p></div>
          {coffee && coffee.tasting_notes.length > 0 && (
            <div>
              <p className="muted" style={{ fontSize: 'var(--text-sm)', marginBottom: 6 }}>Roaster's notes for reference — not your observations:</p>
              <Notes notes={coffee.tasting_notes.map((n) => n.note)} roaster label="Roaster notes" />
            </div>
          )}
          <DescriptorInput value={d.notes} onChange={d.setNotes} coffeeId={coffeeId} />
          <AssessmentFields v={d.assess} set={(p) => d.setAssess((prev) => ({ ...prev, ...p }))} />
        </section>

        <section className="form-section" aria-labelledby="t3">
          <div className="form-section__head"><h2 id="t3">As it cooled</h2><p>Optional. Record how it changed — use your own stage names.</p></div>
          <StagesEditor stages={d.stages} onChange={d.setStages} coffeeId={coffeeId} />
        </section>

        <section className="form-section" aria-labelledby="t4">
          <div className="form-section__head"><h2 id="t4">Reflection</h2></div>
          <Field label="Notes">
            <textarea className="textarea" rows={4} maxLength={5000} value={d.comment} onChange={(e) => d.setComment(e.target.value)} />
          </Field>
          <div className="form-grid">
            <Field label="Would you have it again?">
              <select className="select" value={d.repeat} onChange={(e) => d.setRepeat(e.target.value)}><option value="">Not decided</option><option value="yes">Yes</option><option value="no">No</option></select>
            </Field>
            <Field label="Worth buying?">
              <select className="select" value={d.buy} onChange={(e) => d.setBuy(e.target.value)}><option value="">Not decided</option><option value="yes">Yes</option><option value="no">No</option></select>
            </Field>
          </div>
          {!isSample && (
            <label className="check"><input type="checkbox" checked={purchased} onChange={(e) => setPurchased(e.target.checked)} /> I bought a bag of this</label>
          )}
          <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>Tastings never change your inventory. Coffee you drink at home from your own bags is recorded in the Brewing Lab or on the bag.</p>
        </section>
        <div className="form-actions">
          <Button type="submit" variant="primary" pending={save.isPending}>{existing ? 'Save changes' : 'Add to journal'}</Button>
          <ButtonLink variant="quiet" to={existing ? `/journal/tastings/${existing.id}` : '/journal'}>Cancel</ButtonLink>
        </div>
      </form>
    </>
  )
}

// --- tasting detail ----------------------------------------------------------------

export function TastingPage() {
  const id = Number(useParams().tastingId)
  const valid = Number.isInteger(id) && id > 0
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { notify } = useToast()
  const t = useQuery({ queryKey: ['tasting', id], queryFn: () => tastings.get(id), enabled: valid })
  const [confirm, setConfirm] = useState(false)
  const archive = useMutation({
    mutationFn: () => (t.data!.is_archived ? tastings.restore(id) : tastings.archive(id)),
    onSuccess: (r) => { invalidateSensory(qc); notify(r.is_archived ? 'Tasting archived' : 'Tasting restored') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => tastings.remove(id),
    onSuccess: () => { invalidateSensory(qc); notify('Tasting deleted'); navigate(t.data?.cupping ? `/journal/cupping/${t.data.cupping.id}` : '/journal') },
  })
  const wish = useMutation({
    mutationFn: () => coffees.update(t.data!.coffee!.id, { is_wishlisted: true }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['coffees'] }); notify('Added to your wishlist') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  if (!valid) return <EmptyState title="This tasting does not exist" action={<ButtonLink to="/journal">Journal</ButtonLink>} />
  if (t.isPending) return <LoadingRows rows={8} label="Loading tasting" />
  if (t.isError) return <ErrorState error={t.error} onRetry={() => void t.refetch()} />
  const x = t.data
  const origin: Origin = x.cupping ? 'cupping' : x.visit ? 'visit' : 'tasting'
  const completedSample = x.cupping?.status === 'completed'
  return (
    <div className="sx-page">
      <PageHeader
        title={x.identity_hidden ? cupName(x, x.sample_label) : entryName(x)}
        actions={<ButtonLink to={`/journal/tastings/${x.id}/edit`} variant="primary">{x.cupping ? 'Assess' : 'Edit'}</ButtonLink>}
      >
        <p><OriginTag origin={origin} /> {CONTEXT_LABELS[x.context]}, {whenText(x.tasted_at, x.time_known)}</p>
        {!x.identity_hidden && (x.roaster || x.roaster_label) && <p>{x.roaster ? <Link className="link" to={`/roasters/${x.roaster.id}`}>{x.roaster.name}</Link> : x.roaster_label}</p>}
        {!x.identity_hidden && x.coffee && x.coffee_label && x.coffee_label !== x.coffee.name && <p>Recorded as “{x.coffee_label}”</p>}
        {x.cupping && <p><Link className="link" to={`/journal/cupping/${x.cupping.id}`}>{x.cupping.title}</Link>{shownLabel(x) && `, sample ${shownLabel(x)}`}{x.is_preferred && ' (preferred)'}</p>}
        {x.visit && <p>At <Link className="link" to={`/explore/${x.visit.id}`}>{x.visit.name}</Link></p>}
        {x.is_archived && <p>Archived</p>}
      </PageHeader>
      <SensoryNav />
      <div className="sx-detail">
        {x.identity_hidden && <p className="sx-hint">Blind sample — identity and roaster notes stay hidden until the session is revealed. Your assessment is kept either way.</p>}
        {!x.coffee && !x.identity_hidden && (
          <p className="sx-hint">Not linked to a coffee in your catalogue. <Link className="link" to={`/journal/tastings/${x.id}/edit`}>Link it</Link> when you know which one it was — what you recorded stays as it is.</p>
        )}
        <section aria-labelledby="obs-h">
          <h2 id="obs-h" className="label" style={{ marginBottom: 8 }}>Observed</h2>
          {x.observed_notes.length ? <Notes notes={x.observed_notes} label="Observed notes" /> : <p className="muted">No notes recorded.</p>}
          {x.roaster_notes.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <p className="muted" style={{ fontSize: 'var(--text-sm)', marginBottom: 6 }}>Roaster's notes (their description, not yours):</p>
              <Notes notes={x.roaster_notes} roaster label="Roaster notes" />
            </div>
          )}
        </section>
        <section aria-labelledby="prof-h">
          <h2 id="prof-h" className="label" style={{ marginBottom: 8 }}>Profile</h2>
          {hasProfile(x) ? <ProfileBars values={x} /> : <p className="muted">No intensities recorded.</p>}
          <p style={{ marginTop: 12 }}>Enjoyment: {x.enjoyment !== null ? <strong className="num">{x.enjoyment} / 10</strong> : <span className="muted">not rated</span>}</p>
        </section>
        {x.stages.length > 0 && (
          <section aria-labelledby="stage-h">
            <h2 id="stage-h" className="label" style={{ marginBottom: 8 }}>As it cooled</h2>
            <ol className="sx-stages">
              {x.stages.map((s, i) => (
                <li key={i} className="sx-stage">
                  <strong>{s.label}</strong>{s.temperature_c !== null && <span className="muted num">, {s.temperature_c} °C measured</span>}
                  {s.observed_notes.length > 0 && <div style={{ marginTop: 4 }}><Notes notes={s.observed_notes} label={`Notes at ${s.label}`} /></div>}
                  {s.notes && <p style={{ marginTop: 4 }}>{s.notes}</p>}
                </li>
              ))}
            </ol>
          </section>
        )}
        {x.notes && <section aria-label="Notes"><p className="sx-prose">{x.notes}</p></section>}
        <dl className="sx-facts">
          {x.method && <><dt>Prepared</dt><dd>{x.method}</dd></>}
          {x.preparation && <><dt>Preparation</dt><dd>{x.preparation}</dd></>}
          <dt>Have again</dt><dd>{x.would_repeat === null ? 'not decided' : x.would_repeat ? 'yes' : 'no'}</dd>
          <dt>Worth buying</dt><dd>{x.would_buy === null ? 'not decided' : x.would_buy ? 'yes' : 'no'}</dd>
          {x.purchased && <><dt>Bought</dt><dd>yes{x.coffee && <> — <Link className="link" to={`/coffees/${x.coffee.id}`}>register the bag on the coffee</Link> to track it in inventory</>}</dd></>}
        </dl>
        <div className="sx-actions">
          {x.coffee && <ButtonLink size="sm" to={`/journal/compare?coffee=${x.coffee.id}`}>Compare this coffee</ButtonLink>}
          {x.coffee && !x.identity_hidden && <Button size="sm" pending={wish.isPending} onClick={() => wish.mutate()}>Add coffee to wishlist</Button>}
          {!x.cupping && <Button size="sm" pending={archive.isPending} onClick={() => archive.mutate()}>{x.is_archived ? 'Restore' : 'Archive'}</Button>}
          {!completedSample && <Button size="sm" variant="danger" onClick={() => setConfirm(true)}>{x.cupping ? 'Remove sample' : 'Delete'}</Button>}
        </div>
      </div>
      <Dialog open={confirm} title={x.cupping ? 'Remove this sample?' : 'Delete this tasting?'} description="It is removed permanently. Inventory is not affected." onClose={() => setConfirm(false)} busy={remove.isPending}>
        {remove.isError && <p className="form-banner">{errorMessage(remove.error)}</p>}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={() => setConfirm(false)} disabled={remove.isPending}>Cancel</Button>
          <Button variant="danger-solid" pending={remove.isPending} onClick={() => remove.mutate()}>Delete</Button>
        </div>
      </Dialog>
    </div>
  )
}
