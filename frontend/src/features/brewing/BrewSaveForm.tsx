// The draft brew: an optional timer disclosure, then "How was this brew?" beside the bag it draws from.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type CSSProperties, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { brews, type ReviewInput, type Session, type SessionComplete, type SessionResult } from '../../api/brewing'
import { ApiError, errorMessage } from '../../api/client'
import { coffees } from '../../api/endpoints'
import { Button } from '../../components/Button'
import { CoffeeBag } from '../../components/CoffeeBag'
import { Field } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { formatGrams, mgToGramsInput, parseGramsToMg } from '../../lib/format'
import { fieldError, invalidateInventory, ledgerErrorMessage } from '../../lib/hooks'
import { bagHeight, bagSize } from '../shelf/bagHeight'
import { flavourFamily } from '../shelf/flavourFamily'
import { brewRemaining, brewsLeftLine } from './brewRemaining'
import { durationInput, parseDuration, parseTemp, ratioText } from './brewFormat'
import { EquipmentSelect } from './parts'
import { invalidateBrewing, useEquipment, type Errors } from './params'
import { isUnresolved, newSaveProgress, saveBrew } from './saveBrew'
import './saveBrew.css'

interface ActualDraft {
  dose: string; water: string; temp: string; grind: string; time: string
  brewer: string; grinder: string; filter: string; water_note: string; observations: string
}

interface Tasting {
  enjoyment: number | null; sweetness: number | null; acidity: number | null
  notes: string[]; typing: string; next: string
}

const EMPTY_TASTING: Tasting = { enjoyment: null, sweetness: null, acidity: null, notes: [], typing: '', next: '' }

function actualFrom(s: Session): ActualDraft {
  const g = (v: number | null) => (v === null ? '' : mgToGramsInput(v))
  return {
    dose: g(s.dose_mg ?? s.planned_dose_mg), water: g(s.water_mg ?? s.planned_water_mg),
    temp: String(s.water_temp_c ?? s.planned_temp_c ?? ''), grind: s.grind_setting ?? s.planned_grind_setting ?? '',
    time: durationInput(s.brew_time_s ?? null), brewer: s.brewer_id ? String(s.brewer_id) : '',
    grinder: s.grinder_id ? String(s.grinder_id) : '', filter: s.filter_id ? String(s.filter_id) : '',
    water_note: s.water_note ?? '', observations: s.observations ?? '',
  }
}

function validateActual(a: ActualDraft): Errors {
  const e: Errors = {}
  const dose = parseGramsToMg(a.dose)
  if (!a.dose.trim()) e.dose = 'Enter the dose you actually used. It is taken off the bag.'
  else if (dose === null || dose <= 0) e.dose = 'Enter grams, such as 15 or 15.2.'
  if (a.water.trim() && !parseGramsToMg(a.water)) e.water = 'Enter grams, such as 250.'
  if (a.temp.trim() && parseTemp(a.temp) === null) e.temp = 'Enter whole degrees from 0 to 100.'
  if (a.time.trim() && !parseDuration(a.time)) e.time = 'Enter minutes and seconds such as 3:12, or seconds.'
  return e
}

function completionBody(a: ActualDraft): SessionComplete {
  const n = (s: string) => (s ? Number(s) : null)
  return {
    dose_mg: parseGramsToMg(a.dose) ?? 0,
    water_mg: a.water.trim() ? parseGramsToMg(a.water) : null,
    water_temp_c: a.temp.trim() ? parseTemp(a.temp) : null,
    grind_setting: a.grind.trim() || null,
    brew_time_s: a.time.trim() ? parseDuration(a.time) : null,
    brewer_id: n(a.brewer), grinder_id: n(a.grinder), filter_id: n(a.filter),
    water_note: a.water_note.trim() || null, observations: a.observations.trim() || null,
  }
}

const withNote = (notes: string[], note: string) => {
  const clean = note.trim()
  return !clean || notes.some((n) => n.toLowerCase() === clean.toLowerCase()) ? notes : [...notes, clean]
}

/** Null when nothing was tasted, so no empty review is stored. */
function reviewFrom(t: Tasting): ReviewInput | null {
  const observed_notes = withNote(t.notes, t.typing)
  const next_time = t.next.trim() || null
  if (t.enjoyment === null && t.sweetness === null && t.acidity === null && !next_time && observed_notes.length === 0) return null
  return { enjoyment: t.enjoyment, sweetness: t.sweetness, acidity: t.acidity, observed_notes, next_time }
}

function Scale({ legend, max, value, onChange, low, high }: {
  legend: string; max: number; value: number | null; onChange: (v: number | null) => void; low: string; high: string
}) {
  const name = legend.toLowerCase()
  return (
    <fieldset className={`save-scale save-scale--${max}`}>
      <legend>{legend}</legend>
      <div className="save-scale__options">
        {Array.from({ length: max }, (_, i) => i + 1).map((n) => (
          <label key={n}>
            <input type="radio" name={name} checked={value === n} onChange={() => onChange(n)} />
            <span>{n}</span>
          </label>
        ))}
      </div>
      <div className="save-scale__ends">
        <span>{low}</span>
        {value !== null && <button type="button" className="link" onClick={() => onChange(null)}>Clear {name}</button>}
        <span>{high}</span>
      </div>
    </fieldset>
  )
}

function TastedNotes({ tasting, error, onChange }: { tasting: Tasting; error?: string; onChange: (patch: Partial<Tasting>) => void }) {
  const add = () => onChange({ notes: withNote(tasting.notes, tasting.typing), typing: '' })
  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Enter' && event.key !== ',') return
    event.preventDefault() // Enter here adds a note; it must not save the brew.
    add()
  }
  return (
    <div className="save-notes">
      {tasting.notes.length > 0 && (
        <ul aria-label="Added notes">
          {tasting.notes.map((note) => {
            const family = flavourFamily(note)
            return (
              <li key={note}>
                <button type="button" aria-label={`Remove ${note}`} style={{ background: `var(--flavour-${family})`, color: `var(--flavour-${family}-ink)` }}
                  onClick={() => onChange({ notes: tasting.notes.filter((n) => n !== note) })}>
                  <span>{note}</span>
                  <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="1.5" /></svg>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      <Field label="What you tasted" error={error} hint="Your words, kept apart from the roaster’s notes. Press Enter to add one, up to 30.">
        <input className="input" maxLength={100} value={tasting.typing} onChange={(e) => onChange({ typing: e.target.value })} onKeyDown={onKeyDown} />
      </Field>
    </div>
  )
}

/** The bag, drawn at what is in it. With `fromMg` it shrinks from there, once. */
export function BagFigure({ s, leftMg, fromMg }: { s: Session; leftMg: number; fromMg?: number }) {
  const coffee = useQuery({ queryKey: ['coffee', s.coffee_id], queryFn: () => coffees.get(s.coffee_id) })
  const note = [...(coffee.data?.tasting_notes ?? [])].sort((a, b) => a.position - b.position)[0]?.note
  const size = bagSize(s.bag.purchased_weight_mg)
  const height = (mg: number) => bagHeight(size.height, mg, s.bag.purchased_weight_mg)
  return (
    <span className={`save-bag__figure${fromMg === undefined ? '' : ' save-bag__figure--shrunk'}`}
      style={fromMg === undefined ? undefined : ({ '--from-height': `${height(fromMg)}px` } as CSSProperties)}>
      <CoffeeBag width={size.width} fullHeight={size.height} height={height(leftMg)} family={flavourFamily(note)} opened
        number={String(s.bag.freshness.days_since_roast ?? '?')} />
    </span>
  )
}

/** The bag beside the form: what is in it now and what this dose leaves. */
export function BagForecast({ s, doseMg }: { s: Session; doseMg: number | null }) {
  const r = brewRemaining(s.bag.remaining_weight_mg, doseMg)
  return (
    <aside className="save-bag" aria-labelledby="bag-h">
      <h3 id="bag-h">The bag</h3>
      <div className="save-bag__stage">
        {r.kind !== 'unknown' && <BagFigure s={s} leftMg={r.nowMg} />}
        <div aria-live="polite">
          {r.kind === 'ok' && doseMg !== null && (
            <>
              <p className="save-bag__figures figure-type">{formatGrams(r.afterMg)}</p>
              <p>after this brew</p>
              <p className="save-bag__sum">{formatGrams(r.nowMg)} now, less {formatGrams(doseMg)}</p>
            </>
          )}
          {(r.kind === 'no-dose' || r.kind === 'short') && (
            <>
              <p className="save-bag__figures figure-type">{formatGrams(r.nowMg)}</p>
              <p>in the bag now</p>
            </>
          )}
        </div>
      </div>
      {r.kind === 'ok' && doseMg !== null && <p>{brewsLeftLine(r.brewsLeft, formatGrams(doseMg))}</p>}
      {r.kind === 'no-dose' && <p>Enter the coffee used to see what is left.</p>}
      {r.kind === 'short' && <p className="field__error">That is {formatGrams(r.shortMg)} more than the bag holds. Enter a smaller dose, or start the brew from another bag.</p>}
      {r.kind === 'unknown' && <p>This bag has no weight recorded, so what is left can’t be shown.</p>}
    </aside>
  )
}

function failureText(error: unknown): string {
  if (error instanceof ApiError && error.kind === 'network') return 'Check the connection, then try again.'
  if (error instanceof ApiError && error.kind === 'busy') return 'BeanLog is busy. Wait a moment, then try again.'
  if (error instanceof ApiError && error.kind === 'rate_limited') return `${error.message} Wait a moment, then try again.`
  return 'Something failed on the server. Try again in a moment.'
}

export function NotSaved({ error, brewSaved, summary, pending, onRetry, onBack }: {
  error: unknown; brewSaved: boolean; summary: string; pending: boolean; onRetry: () => void; onBack: () => void
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [])
  return (
    <section className="not-saved" aria-labelledby="ns-h">
      <div className="not-saved__band" role="alert">
        <h2 id="ns-h" ref={heading} tabIndex={-1}>{brewSaved ? 'This tasting isn’t saved yet' : 'This brew isn’t saved yet'}</h2>
        <p>{brewSaved && 'The brew is saved. '}What you entered is still on this page. {failureText(error)}</p>
      </div>
      <p className="not-saved__summary">{summary}</p>
      <div className="save-brew__actions">
        <Button variant="primary" pending={pending} onClick={onRetry}>Try saving again</Button>
        <Button variant="quiet" disabled={pending} onClick={onBack}>Back to the form</Button>
      </div>
    </section>
  )
}

export function DraftWorkspace({ s, timer, below, onHold, onRelease, onCompleted }: {
  s: Session
  timer: (onUse: (seconds: number) => void) => ReactNode
  /** Sits inside the timer disclosure. */
  below: ReactNode
  /** Keeps this form on the page while a save is unresolved, whatever a refetch says. */
  onHold: (s: Session) => void
  onRelease: () => void
  onCompleted: (result: SessionResult, earlierDoseMg: number | null) => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const equipment = useEquipment(true)
  const form = useRef<HTMLFormElement>(null)
  const [a, setA] = useState<ActualDraft>(() => actualFrom(s))
  const [t, setT] = useState<Tasting>(EMPTY_TASTING)
  const [errors, setErrors] = useState<Errors>({})
  const [progress] = useState(newSaveProgress)
  const [brewSaved, setBrewSaved] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  // Some attempt got no clear answer, so the brew may be recorded whatever a later one says.
  const uncertain = useRef(false)
  const [elsewhere, setElsewhere] = useState(false)
  const [more, setMore] = useState(false)
  const set = (patch: Partial<ActualDraft>) => setA((prev) => ({ ...prev, ...patch }))
  const taste = (patch: Partial<Tasting>) => setT((prev) => ({ ...prev, ...patch }))

  const save = useMutation({
    mutationFn: ({ body, review }: { body: SessionComplete; review: ReviewInput | null }) => saveBrew(brews, progress, s.id, body, review),
    // Send even when the browser says it is offline: a paused save would spin for ever.
    networkMode: 'always',
    retry: false,
    onSuccess: (result) => {
      setFailure(null)
      qc.setQueryData(['brew', s.id], result.session)
      onCompleted(result, progress.earlierDoseMg)
      onRelease()
      invalidateInventory(qc)
      invalidateBrewing(qc)
      notify(`Brew saved, ${formatGrams(result.session.deducted_mg)} off the bag`)
    },
    onError: (error) => {
      setBrewSaved(progress.completed !== null)
      // The coffee is off the bag even though the save did not finish.
      if (progress.completed) {
        invalidateInventory(qc)
        invalidateBrewing(qc)
      }
      if (isUnresolved(error)) {
        uncertain.current = true
        return setFailure(error)
      }
      setFailure(null)
      // Recorded by another tab or device: keep what was typed here and say so.
      if (error instanceof ApiError && (error.code === 'session_already_completed' || error.code === 'session_voided')) {
        setElsewhere(true)
        invalidateInventory(qc)
        return invalidateBrewing(qc)
      }
      // The form must not give way to the record while this brew may be on it.
      if (progress.completed || uncertain.current) return
      // Refused and nothing recorded: show what the server has now.
      onRelease()
      if (error instanceof ApiError && error.kind === 'conflict') invalidateBrewing(qc)
    },
  })
  const saveDraft = useMutation({
    mutationFn: () => {
      const b = completionBody(a)
      return brews.update(s.id, { ...b, dose_mg: a.dose.trim() ? b.dose_mg : undefined })
    },
    onSuccess: () => { invalidateBrewing(qc); notify('Draft saved') },
  })
  const discard = useMutation({
    mutationFn: () => brews.remove(s.id),
    onSuccess: () => { invalidateBrewing(qc); notify('Draft discarded'); navigate('/lab') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })

  function send(withTasting: boolean) {
    if (save.isPending) return
    const e = validateActual(a)
    setErrors(e)
    if (Object.values(e).some(Boolean)) {
      setFailure(null)
      if (e.temp) setMore(true)
      requestAnimationFrame(() => form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus())
      return
    }
    onHold(s)
    save.mutate({ body: completionBody(a), review: withTasting ? reviewFrom(t) : null })
  }
  // "Try saving again" sends what the first press asked for.
  const retry = () => send(save.variables?.review !== null)
  const submit = (event: FormEvent) => { event.preventDefault(); send(true) }

  const serverError = save.error
  const err = (f: string, server = f) => errors[f] ?? fieldError(serverError, server)
  const dose = parseGramsToMg(a.dose)
  const summary = [s.coffee_name, a.dose.trim() && `${a.dose.trim()} g`, a.time.trim(), t.enjoyment !== null && `enjoyment ${t.enjoyment}`].filter(Boolean).join(', ')
  const unsaved = failure !== null

  return (
    <div className="brew-workspace">
      {/* Closing the disclosure hides the timer without removing it, so it keeps its time. */}
      <details className="save-brew__timer" hidden={unsaved}>
        <summary>Time the brew</summary>
        <div className="save-brew__timer-panel">
          {timer((sec) => set({ time: durationInput(sec) }))}
          {below}
        </div>
      </details>
      {unsaved && (
        <NotSaved error={failure} brewSaved={brewSaved} summary={summary} pending={save.isPending} onRetry={retry} onBack={() => setFailure(null)} />
      )}
      <div className="save-brew" hidden={unsaved}>
        <form ref={form} onSubmit={submit} noValidate aria-labelledby="actual-h">
          <header>
            <h2 id="actual-h">How was this brew?</h2>
            <p className="save-brew__lead">{s.coffee_name}{s.recipe_name ? ` on the ${s.recipe_name}` : ''}. The plan is filled in, so change only what was different.</p>
          </header>
          {elsewhere && (
            <p className="form-banner" role="alert">This brew was already saved, perhaps in another tab or on another device. What you typed is still here: copy anything you want to keep, then open the saved brew.</p>
          )}
          {serverError && !elsewhere && (
            <p className="form-banner" role="alert">
              {brewSaved ? `The brew is saved, its tasting is not. ${errorMessage(serverError)} Change it and save again.` : ledgerErrorMessage(serverError)}
            </p>
          )}
          <div className="save-brew__fields">
            <Field label="Coffee" required unit="g" error={err('dose', 'dose_mg')} hint={brewSaved ? 'Already off the bag. Correct it after saving.' : undefined}>
              <input className="input num" inputMode="decimal" readOnly={brewSaved} value={a.dose} onChange={(e) => set({ dose: e.target.value })} />
            </Field>
            <Field label="Water" unit="g" error={err('water', 'water_mg')} hint={ratioText(dose, parseGramsToMg(a.water)) ? `Ratio ${ratioText(dose, parseGramsToMg(a.water))}` : undefined}>
              <input className="input num" inputMode="decimal" value={a.water} onChange={(e) => set({ water: e.target.value })} />
            </Field>
            <Field label="Grind" error={err('grind', 'grind_setting')} hint={s.grinder_name ? `On ${s.grinder_name}` : undefined}>
              <input className="input" maxLength={200} value={a.grind} onChange={(e) => set({ grind: e.target.value })} />
            </Field>
            <Field label="Time" error={err('time', 'brew_time_s')} hint="Minutes and seconds">
              <input className="input num" value={a.time} onChange={(e) => set({ time: e.target.value })} />
            </Field>
          </div>
          <Scale legend="Enjoyment" max={10} value={t.enjoyment} onChange={(v) => taste({ enjoyment: v })} low="Would not drink again" high="Best cup you can imagine" />
          <div className="save-brew__pair">
            <Scale legend="Sweetness" max={5} value={t.sweetness} onChange={(v) => taste({ sweetness: v })} low="Low" high="High" />
            <Scale legend="Acidity" max={5} value={t.acidity} onChange={(v) => taste({ acidity: v })} low="Low" high="High" />
          </div>
          <TastedNotes tasting={t} error={fieldError(serverError, 'observed_notes')} onChange={taste} />
          <Field label="Next time" error={fieldError(serverError, 'next_time')}>
            <textarea className="textarea" rows={2} maxLength={5000} value={t.next} onChange={(e) => taste({ next: e.target.value })} />
          </Field>
          <details open={more} onToggle={(e) => setMore(e.currentTarget.open)}>
            <summary>Temperature, equipment and observations</summary>
            <div className="save-brew__more">
              <Field label="Water temperature" unit="°C" error={err('temp', 'water_temp_c')}>
                <input className="input num" inputMode="numeric" value={a.temp} onChange={(e) => set({ temp: e.target.value })} />
              </Field>
              <EquipmentSelect category="grinder" label="Grinder" value={a.grinder} onChange={(v) => set({ grinder: v })} list={equipment.data} />
              <EquipmentSelect category="brewer" label="Brewer" value={a.brewer} onChange={(v) => set({ brewer: v })} list={equipment.data} />
              <EquipmentSelect category="filter" label="Filter" value={a.filter} onChange={(v) => set({ filter: v })} list={equipment.data} />
              <Field label="Observations" className="save-brew__wide" hint="Drawdown, bed, anything unusual.">
                <textarea className="textarea" rows={2} maxLength={5000} value={a.observations} onChange={(e) => set({ observations: e.target.value })} />
              </Field>
            </div>
          </details>
          {elsewhere ? (
            <div className="save-brew__actions">
              <Button variant="primary" onClick={() => { invalidateBrewing(qc); onRelease() }}>Open the saved brew</Button>
            </div>
          ) : (
            <div className="save-brew__actions">
              <Button type="submit" variant="primary" pending={save.isPending}>Save brew</Button>
              <Button variant="quiet" disabled={save.isPending} onClick={() => send(false)}>Skip the tasting for now</Button>
            </div>
          )}
          {!brewSaved && !elsewhere && (
            <>
              <div className="save-brew__actions">
                <Button onClick={() => saveDraft.mutate()} pending={saveDraft.isPending} disabled={save.isPending}>Save draft</Button>
                <Button variant="danger" onClick={() => discard.mutate()} pending={discard.isPending} disabled={save.isPending}>Discard draft</Button>
              </div>
              <p className="save-brew__note">A draft keeps the brew details. The tasting is kept only when you save the brew.</p>
            </>
          )}
          {saveDraft.isError && <p className="field__error" role="alert">{errorMessage(saveDraft.error)}</p>}
        </form>
        {/* After the brew is recorded the held weight is out of date. */}
        {!brewSaved && !elsewhere && <BagForecast s={s} doseMg={dose} />}
      </div>
    </div>
  )
}
