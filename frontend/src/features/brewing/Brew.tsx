// Start a brew, run it (timer + steps), complete it (exactly-once deduction), review it.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import {
  brews, experiments, recipes, type Objective, type ObjectiveResult, type ReviewInput, type Session, type SessionComplete, type SessionResult,
} from '../../api/brewing'
import { ApiError, errorMessage } from '../../api/client'
import { bags as bagsApi } from '../../api/endpoints'
import type { Bag } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { Remaining, RestLine } from '../../components/Inventory'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDateTime, formatGrams, mgToGramsInput, parseGramsToMg } from '../../lib/format'
import { fieldError, ledgerErrorMessage, useLedgerMutation } from '../../lib/hooks'
import {
  INTENSITY_WORDS, METHOD_LABELS, OBJECTIVE_LABELS, RESULT_LABELS, SENSORY, durationInput, formatDuration, objectiveLabel,
  parseDuration, parseTemp, ratioText, type SensoryKey,
} from './brewFormat'
import { BrewTicket, EquipmentSelect, ParametersForm, SessionStatusMark, StepTimeline, StepsList, Verdict } from './parts'
import { EMPTY_PARAMS, invalidateBrewing, paramsFromDraft, useEquipment, useParamDraft, validateParams, type Errors, useCoffeeOptions } from './params'
import './brewing.css'

function Banner({ error }: { error: unknown }) {
  if (!error) return null
  const retry = error instanceof ApiError && error.retryable
  return <p className={`form-banner${retry ? ' form-banner--warn' : ''}`} role="alert">{ledgerErrorMessage(error)}</p>
}

function retryLabel(error: unknown, label: string) {
  return error instanceof ApiError && error.retryable ? `Retry: ${label.toLowerCase()}` : label
}

// --- objective picker ---------------------------------------------------------------------

export function ObjectivePicker({ objective, text, onChange, notes, idPrefix }: {
  objective: Objective | ''
  text: string
  onChange: (objective: Objective | '', text: string) => void
  notes: string[]
  idPrefix: string
}) {
  return (
    <div className="form-grid">
      <Field label="Flavour objective" hint="What you are aiming for. Brewing changes can make it more or less likely, never certain.">
        <select className="select" value={objective} onChange={(e) => onChange(e.target.value as Objective | '', '')}>
          <option value="">None</option>
          {Object.entries(OBJECTIVE_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </Field>
      {objective === 'tasting_note' && (
        <Field label="Roaster tasting note" required hint="Stored as written today, even if the coffee’s notes change later.">
          <select id={`${idPrefix}-note`} className="select" value={text} onChange={(e) => onChange(objective, e.target.value)}>
            <option value="">Choose…</option>
            {notes.map((n) => <option key={n}>{n}</option>)}
          </select>
        </Field>
      )}
      {objective === 'custom' && (
        <Field label="Your objective" required>
          <input className="input" maxLength={200} value={text} onChange={(e) => onChange(objective, e.target.value)} />
        </Field>
      )}
    </div>
  )
}

// --- start a brew --------------------------------------------------------------------------

export function StartBrewPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { notify } = useToast()
  const options = useCoffeeOptions()
  const versionParam = params.get('version') ? Number(params.get('version')) : null
  const [coffeeId, setCoffeeId] = useState(params.get('coffee') ?? '')
  const [bagId, setBagId] = useState(params.get('bag') ?? '')
  const [versionId, setVersionId] = useState(versionParam ? String(versionParam) : '')
  // Brewing an experiment arm links the brew to the experiment; picking another recipe unlinks it.
  const [experimentId, setExperimentId] = useState(params.get('experiment') ?? '')
  const experiment = useQuery({ queryKey: ['experiment', Number(experimentId)], queryFn: () => experiments.get(Number(experimentId)), enabled: !!experimentId })
  const [objective, setObjective] = useState<Objective | ''>('')
  const [objectiveText, setObjectiveText] = useState('')
  const manual = useParamDraft({ ...EMPTY_PARAMS, steps: [] })
  const [method, setMethod] = useState<keyof typeof METHOD_LABELS>('pour_over')
  const [errors, setErrors] = useState<Errors>({})

  const coffee = options.data?.items.find((c) => String(c.id) === coffeeId)
  const bagList = useQuery({
    queryKey: ['bags', { coffee_id: coffeeId, status: 'active' }],
    queryFn: () => bagsApi.list({ coffee_id: Number(coffeeId), status: 'active', limit: 50 }),
    enabled: !!coffeeId,
  })
  const recipeList = useQuery({
    queryKey: ['recipes', { coffee_id: coffeeId, brew: true }],
    queryFn: () => recipes.list({ coffee_id: Number(coffeeId), include_general: true, limit: 100 }),
    enabled: !!coffeeId,
  })
  const version = useQuery({ queryKey: ['version', versionId], queryFn: () => recipes.version(Number(versionId)), enabled: !!versionId })

  // Pick the only usable bag automatically; never hide that a bag is resting.
  const usable = (bagList.data?.items ?? []).filter((b) => b.remaining_weight_mg > 0)
  const chosenBag: Bag | undefined = bagList.data?.items.find((b) => String(b.id) === bagId) ?? (usable.length === 1 ? usable[0] : undefined)

  const create = useLedgerMutation(
    (_: void, key: string) => {
      const base = {
        bag_id: chosenBag!.id,
        objective: objective || (experiment.data?.objective ?? null),
        objective_text: objective === 'tasting_note' || objective === 'custom' ? objectiveText.trim() : (objective ? null : (experiment.data?.objective_text ?? null)),
        experiment_id: versionId && experimentId ? Number(experimentId) : null,
      }
      if (versionId) return brews.create({ ...base, recipe_version_id: Number(versionId) }, key)
      const p = paramsFromDraft(manual.d)
      return brews.create({
        ...base, method, planned_dose_mg: p.dose_mg, planned_water_mg: p.water_mg, planned_temp_c: p.water_temp_c,
        planned_grind_setting: p.grind_setting, planned_time_s: p.target_time_s, brewer_id: p.brewer_id,
        grinder_id: p.grinder_id, filter_id: p.filter_id, water_note: p.water_note,
      }, key)
    },
    (s) => { notify('Brew prepared — nothing has been deducted yet'); navigate(`/lab/brews/${s.id}`) },
  )

  function submit(event: FormEvent) {
    event.preventDefault()
    const e: Errors = versionId ? {} : validateParams(manual.d)
    if (!chosenBag) e.bag = bagList.data?.items.length === 0 ? 'Register a bag for this coffee before preparing a brew.' : 'Choose the bag you are brewing from.'
    if ((objective === 'tasting_note' || objective === 'custom') && !objectiveText.trim()) e.objective = 'Describe the objective.'
    setErrors(e)
    if (Object.values(e).some(Boolean)) return
    create.mutate()
  }

  const coffeeNotes = coffee?.tasting_notes?.map((n) => n.note) ?? []
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Start a brew">
        Choose the coffee and the physical bag, then a recipe or a manual brew. Coffee is deducted only when you complete the brew.
      </PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        <Banner error={create.error} />
        <section className="form-section" aria-labelledby="s1">
          <div className="form-section__head"><h2 id="s1">1 · Coffee and bag</h2></div>
          <Field label="Coffee" required>
            <select className="select" value={coffeeId} onChange={(e) => { setCoffeeId(e.target.value); setBagId(''); if (!versionParam) setVersionId('') }}>
              <option value="">Choose a coffee…</option>
              {options.data?.items.filter((c) => !c.is_archived).map((c) => (
                <option key={c.id} value={c.id}>{c.name}{c.remaining_weight_mg > 0 ? ` — ${formatGrams(c.remaining_weight_mg)} in stock` : ' — no stock'}</option>
              ))}
            </select>
          </Field>
          {coffeeId && (bagList.isPending ? <LoadingRows rows={2} label="Loading bags" /> : bagList.isError ? <ErrorState error={bagList.error} onRetry={() => void bagList.refetch()} /> : bagList.data.items.length === 0 ? (
            <EmptyState title="No active bag for this coffee" action={<ButtonLink to={`/coffees/${coffeeId}`}>Register a bag</ButtonLink>}>
              Brews deduct from a physical bag, so register the bag first.
              {errors.bag && <span className="field__error" role="alert"> {errors.bag}</span>}
            </EmptyState>
          ) : (
            <fieldset className="bag-pick">
              <legend className="label">Bag</legend>
              {errors.bag && <p className="field__error">{errors.bag}</p>}
              {bagList.data.items.map((b) => (
                <label key={b.id} className={`bag-pick__option${chosenBag?.id === b.id ? ' is-selected' : ''}`}>
                  <input type="radio" name="bag" value={b.id} checked={chosenBag?.id === b.id} disabled={b.remaining_weight_mg === 0} onChange={() => setBagId(String(b.id))} />
                  <span className="bag-pick__body">
                    <strong>Bag #{b.id}</strong> <Remaining bag={b} />
                    <RestLine freshness={b.freshness} roastDate={b.roast_date} />
                  </span>
                </label>
              ))}
            </fieldset>
          ))}
        </section>

        {coffeeId && (
          <section className="form-section" aria-labelledby="s2">
            <div className="form-section__head"><h2 id="s2">2 · Recipe</h2></div>
            <Field label="Recipe" hint="Planned values are copied from the chosen version.">
              <select className="select" value={versionId} onChange={(e) => { setVersionId(e.target.value); setExperimentId('') }}>
                <option value="">Manual brew (no recipe)</option>
                {version.data && !recipeList.data?.items.some((r) => String(r.current_version_id) === versionId) && (
                  <option value={version.data.id}>Version {version.data.version_number} (selected)</option>
                )}
                {recipeList.data?.items.map((r) => (
                  <option key={r.id} value={r.current_version_id}>{r.is_preferred ? '★ ' : ''}{r.name} v{r.current_version_number} — {formatGrams(r.dose_mg)} · {r.ratio}</option>
                ))}
              </select>
            </Field>
            {experimentId && experiment.data && (
              <p className="form-banner form-banner--info">
                Part of the experiment <strong>{experiment.data.title}</strong> ({objectiveLabel(experiment.data.objective, experiment.data.objective_text)}).
                {' '}<button type="button" className="link" onClick={() => setExperimentId('')}>Brew outside the experiment</button>
              </p>
            )}
            {versionId ? (
              version.isPending ? <LoadingRows rows={1} /> : version.isError ? <ErrorState error={version.error} /> : (
                <div className="planned-preview">
                  <p className="num">
                    Planned: <strong>{formatGrams(version.data.dose_mg)}</strong> coffee · {formatGrams(version.data.water_mg)} water · {version.data.ratio}
                    {version.data.water_temp_c !== null && ` · ${version.data.water_temp_c} °C`}
                    {version.data.grind_setting && ` · grind ${version.data.grind_setting}`}
                    {version.data.target_time_s !== null && ` · ${formatDuration(version.data.target_time_s)}`}
                  </p>
                  {chosenBag && chosenBag.remaining_weight_mg < version.data.dose_mg && (
                    <p className="form-banner form-banner--warn">This bag has {formatGrams(chosenBag.remaining_weight_mg)} left — less than the planned dose. You can still brew a smaller dose.</p>
                  )}
                </div>
              )
            ) : (
              <>
                <Field label="Method">
                  <select className="select" value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
                    {Object.entries(METHOD_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </select>
                </Field>
                <ParametersForm d={manual.d} set={manual.set} errors={errors} server={create.error} showSteps={false} />
              </>
            )}
          </section>
        )}

        {coffeeId && (
          <section className="form-section" aria-labelledby="s3">
            <div className="form-section__head"><h2 id="s3">3 · Objective (optional)</h2></div>
            <ObjectivePicker objective={objective} text={objectiveText} notes={coffeeNotes} idPrefix="start"
              onChange={(o, t) => { setObjective(o); setObjectiveText(t) }} />
            {errors.objective && <p className="field__error">{errors.objective}</p>}
          </section>
        )}
        <div className="form-actions">
          <ButtonLink to="/lab" variant="quiet">Cancel</ButtonLink>
          <Button type="submit" variant="primary" pending={create.isPending} disabled={!coffeeId}>{retryLabel(create.error, 'Prepare brew')}</Button>
        </div>
      </form>
    </>
  )
}

// --- timer ---------------------------------------------------------------------------------

function useStopwatch() {
  const [elapsedMs, setElapsed] = useState(0)
  const [running, setRunning] = useState(false)
  const origin = useRef<number | null>(null)
  const base = useRef(0)
  useEffect(() => {
    if (!running) return
    const id = window.setInterval(() => setElapsed(base.current + (performance.now() - (origin.current ?? performance.now()))), 250)
    return () => window.clearInterval(id)
  }, [running])
  return {
    seconds: Math.floor(elapsedMs / 1000),
    running,
    start: () => { origin.current = performance.now(); setRunning(true) },
    pause: () => { base.current += performance.now() - (origin.current ?? performance.now()); setElapsed(base.current); setRunning(false) },
    reset: () => { base.current = 0; origin.current = null; setElapsed(0); setRunning(false) },
  }
}

function Timer({ session, onUse }: { session: Session; onUse: (seconds: number) => void }) {
  const t = useStopwatch()
  const steps = session.steps
  let current = -1
  steps.forEach((s, i) => { if (s.start_s !== null && s.start_s <= t.seconds) current = i })
  if (current === -1 && steps.length && t.seconds > 0) current = 0
  const target = session.planned_time_s
  return (
    <section className="panel timer" aria-labelledby="timer-h">
      <div className="panel__head"><h2 id="timer-h">Timer</h2><span className="muted">Optional — not needed to record a brew</span></div>
      <div className="panel__body">
        <p className="timer__clock num" role="timer" aria-live="off">{formatDuration(t.seconds)}</p>
        <p className="muted num">{target === null ? 'No planned time' : `Planned ${formatDuration(target)}${t.seconds === 0 ? '' : t.seconds <= target ? ` · ${formatDuration(target - t.seconds)} to go` : ` · ${formatDuration(t.seconds - target)} over`}`}</p>
        <div className="timer__buttons">
          {t.running ? <Button onClick={t.pause}>Pause</Button> : <Button variant="primary" onClick={t.start}>{t.seconds ? 'Resume' : 'Start'}</Button>}
          <Button variant="quiet" onClick={t.reset} disabled={t.seconds === 0 && !t.running}>Reset</Button>
          <Button variant="quiet" onClick={() => onUse(t.seconds)} disabled={t.seconds === 0}>Use as brew time</Button>
        </div>
        {steps.length > 0 && (
          <>
            {current >= 0 && <p className="timer__now" aria-live="polite">Now: step {current + 1}</p>}
            <StepsList steps={steps} current={current >= 0 ? current : undefined} />
          </>
        )}
      </div>
    </section>
  )
}

// --- session page --------------------------------------------------------------------------

interface ActualDraft {
  dose: string; water: string; temp: string; grind: string; time: string
  brewer: string; grinder: string; filter: string; water_note: string; observations: string
}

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
  if (!a.dose.trim()) e.dose = 'Enter the dose you actually used — it is deducted from the bag.'
  else if (dose === null || dose <= 0) e.dose = 'Enter grams, e.g. 15 or 15.2.'
  if (a.water.trim() && !parseGramsToMg(a.water)) e.water = 'Enter grams, e.g. 250.'
  if (a.temp.trim() && parseTemp(a.temp) === null) e.temp = 'Whole degrees from 0 to 100.'
  if (a.time.trim() && !parseDuration(a.time)) e.time = 'Use m:ss or seconds.'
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

function DraftWorkspace({ s, onCompleted }: { s: Session; onCompleted: (r: SessionResult) => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const { notify } = useToast()
  const equipment = useEquipment(true)
  const [a, setA] = useState<ActualDraft>(() => actualFrom(s))
  const [errors, setErrors] = useState<Errors>({})
  const set = (patch: Partial<ActualDraft>) => setA((prev) => ({ ...prev, ...patch }))
  const complete = useLedgerMutation(
    (body: SessionComplete, key: string) => brews.complete(s.id, body, key),
    (result) => {
      onCompleted(result)
      invalidateBrewing(qc)
      notify(`Brew completed · ${formatGrams(result.session.deducted_mg)} deducted`)
    },
  )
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
  // A conflict (already completed elsewhere, stock changed) means the shown state is stale.
  useEffect(() => {
    if (complete.error instanceof ApiError && complete.error.kind === 'conflict') invalidateBrewing(qc)
  }, [complete.error, qc])

  const dose = parseGramsToMg(a.dose)
  const short = dose !== null && dose > s.bag.remaining_weight_mg
  function submit(event: FormEvent) {
    event.preventDefault()
    const e = validateActual(a)
    setErrors(e)
    if (Object.values(e).some(Boolean)) return
    complete.mutate(completionBody(a))
  }
  const err = (f: string, server = f) => errors[f] ?? fieldError(complete.error, server)
  return (
    <div className="brew-workspace">
      <Timer session={s} onUse={(sec) => set({ time: durationInput(sec) })} />
      <form className="panel" onSubmit={submit} noValidate aria-labelledby="actual-h">
        <div className="panel__head"><h2 id="actual-h">Actual brew</h2><span className="muted">Planned values are prefilled; change what differed.</span></div>
        <div className="panel__body">
          <Banner error={complete.error} />
          <div className="form-grid">
            <Field label="Coffee used" required unit="g" error={err('dose', 'dose_mg')}
              hint={<>Planned {s.planned_dose_mg ? formatGrams(s.planned_dose_mg) : '—'} · bag has <span className="num">{formatGrams(s.bag.remaining_weight_mg)}</span></>}>
              <input className="input num" inputMode="decimal" value={a.dose} onChange={(e) => set({ dose: e.target.value })} />
            </Field>
            <Field label="Water" unit="g" error={err('water', 'water_mg')} hint={ratioText(dose, parseGramsToMg(a.water)) ? `Ratio ${ratioText(dose, parseGramsToMg(a.water))}` : undefined}>
              <input className="input num" inputMode="decimal" value={a.water} onChange={(e) => set({ water: e.target.value })} />
            </Field>
            <Field label="Water temperature" unit="°C" error={err('temp', 'water_temp_c')}>
              <input className="input num" inputMode="numeric" value={a.temp} onChange={(e) => set({ temp: e.target.value })} />
            </Field>
            <Field label="Brew time" error={err('time', 'brew_time_s')} hint="m:ss — or use the timer">
              <input className="input num" value={a.time} onChange={(e) => set({ time: e.target.value })} />
            </Field>
            <Field label="Grind setting" hint={s.grinder_name ? `On ${s.grinder_name}` : undefined}>
              <input className="input" maxLength={200} value={a.grind} onChange={(e) => set({ grind: e.target.value })} />
            </Field>
            <EquipmentSelect category="grinder" label="Grinder" value={a.grinder} onChange={(v) => set({ grinder: v })} list={equipment.data} />
            <EquipmentSelect category="brewer" label="Brewer" value={a.brewer} onChange={(v) => set({ brewer: v })} list={equipment.data} />
            <EquipmentSelect category="filter" label="Filter" value={a.filter} onChange={(v) => set({ filter: v })} list={equipment.data} />
            <Field label="Observations" className="span-all" hint="Drawdown, bed, anything unusual. Tasting goes in the review.">
              <textarea className="textarea" rows={2} maxLength={5000} value={a.observations} onChange={(e) => set({ observations: e.target.value })} />
            </Field>
          </div>
          {short && <p className="form-banner form-banner--warn">That is more than the bag holds ({formatGrams(s.bag.remaining_weight_mg)}). Completing will be refused; use another bag or a smaller dose.</p>}
          <div className="form-actions">
            <Button variant="danger" onClick={() => discard.mutate()} pending={discard.isPending} disabled={complete.isPending}>Discard draft</Button>
            <Button onClick={() => saveDraft.mutate()} pending={saveDraft.isPending} disabled={complete.isPending}>Save draft</Button>
            <Button type="submit" variant="primary" pending={complete.isPending}>{retryLabel(complete.error, `Complete brew · deduct ${dose ? formatGrams(dose) : ''}`)}</Button>
          </div>
          {saveDraft.isError && <p className="field__error" role="alert">{errorMessage(saveDraft.error)}</p>}
        </div>
      </form>
    </div>
  )
}

function Confirmation({ result }: { result: SessionResult }) {
  const s = result.session
  return (
    <section className="panel confirmation" aria-labelledby="done-h" role="status">
      <div className="panel__head"><h2 id="done-h">Brew recorded</h2></div>
      <div className="panel__body">
        <p className="num confirmation__line">
          <strong>{formatGrams(s.deducted_mg)}</strong> deducted from <Link to={`/bags/${s.bag.id}`} className="link">bag #{s.bag.id}</Link>
          {' · '}<strong>{formatGrams(result.bag_remaining_weight_mg)}</strong> left (confirmed by the server)
        </p>
        {result.warnings.map((w) => <p key={w.code} className="muted">{w.detail}</p>)}
        <p><a href="#review" className="link">Review this brew below</a></p>
      </div>
    </section>
  )
}

function DoseDialog({ s, onClose }: { s: Session; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [dose, setDose] = useState(mgToGramsInput(s.dose_mg ?? 0))
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string>()
  const correct = useLedgerMutation(
    (body: { dose_mg: number; reason: string }, key: string) => brews.correctDose(s.id, body, key),
    (r) => {
      invalidateBrewing(qc)
      notify(r.inventory_event_ids.length ? `Dose corrected · bag now ${formatGrams(r.bag_remaining_weight_mg)}` : 'No change — the dose already had that value')
      onClose()
    },
  )
  return (
    <Dialog open title="Correct the dose" description="Adds a correction to the bag ledger for the difference; nothing is deleted. Enter the dose you really used." onClose={() => { correct.abandon(); onClose() }} busy={correct.isPending}>
      <form onSubmit={(e) => {
        e.preventDefault()
        const mg = parseGramsToMg(dose)
        if (!mg) return setError('Enter grams, e.g. 15.2.')
        if (!reason.trim()) return setError('Say why, e.g. “misread the scale”.')
        setError(undefined)
        correct.mutate({ dose_mg: mg, reason: reason.trim() })
      }}>
        <Banner error={correct.error} />
        <Field label="Actual dose" required unit="g" hint={`Currently ${formatGrams(s.dose_mg ?? 0)}`}>
          <input className="input num" inputMode="decimal" value={dose} onChange={(e) => setDose(e.target.value)} />
        </Field>
        <Field label="Reason" required error={error}>
          <input className="input" maxLength={900} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={correct.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" pending={correct.isPending}>{retryLabel(correct.error, 'Correct dose')}</Button>
        </div>
      </form>
    </Dialog>
  )
}

function VoidDialog({ s, onClose }: { s: Session; onClose: () => void }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [reason, setReason] = useState('')
  const voidIt = useLedgerMutation(
    (body: { reason: string | null }, key: string) => brews.void(s.id, body, key),
    (r) => { invalidateBrewing(qc); notify(`Brew voided · ${formatGrams(s.deducted_mg)} returned, bag now ${formatGrams(r.bag_remaining_weight_mg)}`); onClose() },
  )
  return (
    <Dialog open title="Void this brew" description={`Returns ${formatGrams(s.deducted_mg)} to bag #${s.bag.id} with a ledger correction. The brew stays in history, marked voided. This cannot be undone.`} onClose={() => { voidIt.abandon(); onClose() }} busy={voidIt.isPending}>
      <form onSubmit={(e) => { e.preventDefault(); voidIt.mutate({ reason: reason.trim() || null }) }}>
        <Banner error={voidIt.error} />
        <Field label="Reason" hint="e.g. “recorded on the wrong bag”">
          <input className="input" maxLength={900} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={voidIt.isPending}>Keep the brew</Button>
          <Button type="submit" variant="danger-solid" pending={voidIt.isPending}>{retryLabel(voidIt.error, 'Void brew')}</Button>
        </div>
      </form>
    </Dialog>
  )
}

function Row({ label, planned, actual }: { label: string; planned: string; actual: string }) {
  const differs = planned !== '—' && actual !== '—' && planned !== actual
  return (
    <tr className={differs ? 'is-different' : undefined}>
      <th scope="row">{label}</th>
      <td className="num">{planned}</td>
      <td className="num">{actual}{differs && <span className="visually-hidden"> (differs from plan)</span>}</td>
    </tr>
  )
}

function ReviewPanel({ s }: { s: Session }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const r = s.review
  const [v, setV] = useState<ReviewInput>(() => ({
    aroma: r?.aroma ?? null, sweetness: r?.sweetness ?? null, acidity: r?.acidity ?? null, body: r?.body ?? null,
    clarity: r?.clarity ?? null, bitterness: r?.bitterness ?? null, astringency: r?.astringency ?? null,
    enjoyment: r?.enjoyment ?? null, objective_met: r?.objective_met ?? null, would_repeat: r?.would_repeat ?? null,
    next_time: r?.next_time ?? null, notes: r?.notes ?? null, compared_to_session_id: r?.compared_to_session_id ?? null,
  }))
  const [notes, setNotes] = useState((r?.observed_notes ?? []).join(', '))
  const others = useQuery({ queryKey: ['brews', { coffee_id: s.coffee_id, review: true }], queryFn: () => brews.list({ coffee_id: s.coffee_id, limit: 50 }) })
  const save = useMutation({
    mutationFn: () => brews.review(s.id, { ...v, observed_notes: notes.split(',').map((n) => n.trim()).filter(Boolean) }),
    onSuccess: () => { invalidateBrewing(qc); notify('Review saved') },
  })
  const set = (patch: ReviewInput) => setV((prev) => ({ ...prev, ...patch }))
  return (
    <form id="review" className="panel" aria-labelledby="review-h" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      <div className="panel__head"><h2 id="review-h">Your review</h2><span className="muted">Personal, not a cupping score</span></div>
      <div className="panel__body">
        {save.isError && <p className="form-banner" role="alert">{errorMessage(save.error)}</p>}
        <p className="muted">Intensity says how much of something you tasted (0 = not perceived, 5 = very strong) — more is not better. Enjoyment is how much you liked the cup.</p>
        {r?.rating_5 != null && (
          <p className="num">Brew Bench rating <strong>{r.rating_5}</strong>/5 <span className="muted">· given on the phone; a separate scale from enjoyment, edited in Brew Bench</span></p>
        )}
        <div className="sensory">
          {SENSORY.map((key: SensoryKey) => (
            <fieldset key={key} className="sensory__row">
              <legend>{key[0].toUpperCase() + key.slice(1)}</legend>
              <div className="scale" role="radiogroup" aria-label={`${key} intensity`}>
                {[0, 1, 2, 3, 4, 5].map((n) => (
                  <label key={n} className="scale__opt" title={INTENSITY_WORDS[n]}>
                    <input type="radio" name={key} checked={v[key] === n} onChange={() => set({ [key]: n })} />
                    <span className="num">{n}</span>
                    <span className="visually-hidden">{INTENSITY_WORDS[n]}</span>
                  </label>
                ))}
                <button type="button" className="scale__clear link" onClick={() => set({ [key]: null })} disabled={v[key] === null}>Clear<span className="visually-hidden"> {key}</span></button>
              </div>
            </fieldset>
          ))}
        </div>
        <div className="form-grid">
          <Field label="Enjoyment" unit="/ 10" error={fieldError(save.error, 'enjoyment')}>
            <select className="select" value={v.enjoyment ?? ''} onChange={(e) => set({ enjoyment: e.target.value ? Number(e.target.value) : null })}>
              <option value="">Not rated</option>
              {[10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </Field>
          {s.objective && (
            <Field label={`Objective: ${objectiveLabel(s.objective, s.objective_text)}`}>
              <select className="select" value={v.objective_met ?? ''} onChange={(e) => set({ objective_met: (e.target.value || null) as ObjectiveResult | null })}>
                <option value="">Not judged</option>
                {Object.entries(RESULT_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </Field>
          )}
          <Field label="Brew it again?">
            <select className="select" value={v.would_repeat === null || v.would_repeat === undefined ? '' : v.would_repeat ? 'yes' : 'no'}
              onChange={(e) => set({ would_repeat: e.target.value === '' ? null : e.target.value === 'yes' })}>
              <option value="">Undecided</option><option value="yes">Yes</option><option value="no">No</option>
            </select>
          </Field>
          <Field label="Tasted notes" className="span-all" hint="What you noticed, comma-separated. Kept separate from the roaster’s notes.">
            <input className="input" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <Field label="Next time" className="span-all" hint="What you would change.">
            <input className="input" maxLength={5000} value={v.next_time ?? ''} onChange={(e) => set({ next_time: e.target.value || null })} />
          </Field>
          <Field label="Notes" className="span-all">
            <textarea className="textarea" rows={3} maxLength={5000} value={v.notes ?? ''} onChange={(e) => set({ notes: e.target.value || null })} />
          </Field>
          <Field label="Compared with" hint="Optional: the brew you judged this one against.">
            <select className="select" value={v.compared_to_session_id ?? ''} onChange={(e) => set({ compared_to_session_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="">None</option>
              {others.data?.items.filter((o) => o.id !== s.id).map((o) => (
                <option key={o.id} value={o.id}>#{o.id} · {formatDateTime(o.brewed_at)}{o.recipe_name ? ` · ${o.recipe_name} v${o.recipe_version_number}` : ''}</option>
              ))}
            </select>
          </Field>
        </div>
        <div className="form-actions"><Button type="submit" variant="primary" pending={save.isPending}>{r ? 'Update review' : 'Save review'}</Button></div>
      </div>
    </form>
  )
}

function NotesEditor({ s }: { s: Session }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const [obs, setObs] = useState(s.observations ?? '')
  const save = useMutation({
    mutationFn: () => brews.update(s.id, { observations: obs.trim() || null }),
    onSuccess: () => { invalidateBrewing(qc); notify('Observations saved — stock unchanged') },
  })
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="notes-editor">
      <Field label="Observations" hint="Editing notes never changes the bag." error={save.isError ? errorMessage(save.error) : undefined}>
        <textarea className="textarea" rows={2} maxLength={5000} value={obs} onChange={(e) => setObs(e.target.value)} />
      </Field>
      <Button size="sm" type="submit" pending={save.isPending} disabled={obs === (s.observations ?? '')}>Save observations</Button>
    </form>
  )
}

export function SessionPage() {
  const id = Number(useParams().sessionId)
  const valid = Number.isInteger(id) && id > 0
  const session = useQuery({ queryKey: ['brew', id], queryFn: () => brews.get(id), enabled: valid })
  const [dialog, setDialog] = useState<'dose' | 'void' | null>(null)
  // Shown only from the server's confirmed completion response, never optimistically.
  const [confirmed, setConfirmed] = useState<SessionResult | null>(null)
  if (!valid) return <EmptyState title="This brew does not exist" action={<ButtonLink to="/lab/brews">Brew history</ButtonLink>} />
  if (session.isPending) return <LoadingRows rows={6} label="Loading brew" />
  if (session.isError) return <ErrorState error={session.error} onRetry={() => void session.refetch()} />
  const s = session.data
  const g = (v: number | null) => (v === null ? '—' : formatGrams(v))
  const again = `/lab/brew?coffee=${s.coffee_id}&bag=${s.bag.id}${s.recipe_version_id ? `&version=${s.recipe_version_id}` : ''}`
  return (
    <>
      <PageHeader
        eyebrow={<>Brew #{s.id} · <SessionStatusMark s={s} /></>}
        title={s.coffee_name}
        actions={s.status !== 'draft' && <ButtonLink to={again}>Brew again</ButtonLink>}
      >
        {s.recipe_name ? <><Link to={`/lab/recipes/${s.recipe_id}`} className="link">{s.recipe_name}</Link> version {s.recipe_version_number}</> : `${METHOD_LABELS[s.method]} · manual brew`}
        {s.experiment_id && <> · experiment <Link to={`/lab/experiments/${s.experiment_id}`} className="link">{s.experiment_title}</Link> ({s.arm_label})</>}
        {s.objective && <> · aiming for {objectiveLabel(s.objective, s.objective_text)}</>}
        {' · '}{formatDateTime(s.brewed_at)}
      </PageHeader>
      <BrewTicket s={s} />
      <StepTimeline steps={s.steps} />
      {s.status !== 'draft' && <Verdict review={s.review} />}
      <section className="panel bag-context" aria-label="Bag">
        <div className="panel__body">
          <p><Link to={`/bags/${s.bag.id}`} className="link">Bag #{s.bag.id}</Link> · <Remaining bag={s.bag} />{s.roast_age_days !== null && <span className="muted num"> · roasted {s.roast_age_days} days before this brew</span>}</p>
          <RestLine freshness={s.bag.freshness} roastDate={s.bag.roast_date} />
        </div>
      </section>
      {s.status === 'draft' ? (
        <DraftWorkspace key={s.updated_at} s={s} onCompleted={setConfirmed} />
      ) : (
        <>
          {confirmed?.session.id === s.id && <Confirmation result={confirmed} />}
          <section className="panel" aria-labelledby="pa-h">
            <div className="panel__head">
              <h2 id="pa-h">Planned and actual</h2>
              {s.status === 'completed' ? (
                <span className="num"><strong>{formatGrams(s.deducted_mg)}</strong> deducted · ledger event #{s.consumption_event_id}</span>
              ) : (
                <span className="num">Voided {formatDateTime(s.voided_at)} · stock returned{s.void_reason ? ` · ${s.void_reason}` : ''}</span>
              )}
            </div>
            <div className="table-scroll">
              <table className="table lab-table pa-table">
                <thead><tr><th scope="col">Parameter</th><th scope="col" className="num">Planned</th><th scope="col" className="num">Actual</th></tr></thead>
                <tbody>
                  <Row label="Coffee" planned={g(s.planned_dose_mg)} actual={g(s.dose_mg)} />
                  <Row label="Water" planned={g(s.planned_water_mg)} actual={g(s.water_mg)} />
                  <Row label="Ratio" planned={s.planned_ratio ?? '—'} actual={s.ratio ?? '—'} />
                  <Row label="Temperature" planned={s.planned_temp_c === null ? '—' : `${s.planned_temp_c} °C`} actual={s.water_temp_c === null ? '—' : `${s.water_temp_c} °C`} />
                  <Row label="Grind" planned={s.planned_grind_setting ?? '—'} actual={s.grind_setting ?? '—'} />
                  <Row label="Time" planned={formatDuration(s.planned_time_s)} actual={formatDuration(s.brew_time_s)} />
                </tbody>
              </table>
            </div>
            <div className="panel__body">
              <p className="muted">{[s.brewer_name && `Brewer ${s.brewer_name}`, s.grinder_name && `Grinder ${s.grinder_name}`, s.filter_name && `Filter ${s.filter_name}`, s.water_note && `Water ${s.water_note}`].filter(Boolean).join(' · ') || 'No equipment recorded'}</p>
              <NotesEditor key={s.updated_at} s={s} />
              {s.status === 'completed' && (
                <div className="lab-actions">
                  <Button size="sm" onClick={() => setDialog('dose')}>Correct dose…</Button>
                  <Button size="sm" variant="danger" onClick={() => setDialog('void')}>Void brew…</Button>
                  <ButtonLink size="sm" to={`/lab/brews?coffee=${s.coffee_id}&select=${s.id}`}>Compare with another brew</ButtonLink>
                </div>
              )}
            </div>
          </section>
          {s.status === 'completed' ? <ReviewPanel key={s.review?.updated_at ?? 'new'} s={s} /> : s.review && (
            <section className="panel"><div className="panel__body"><p>Review kept: enjoyment {s.review.enjoyment ?? '—'}/10.</p></div></section>
          )}
          {s.steps.length > 0 && (
            <section className="panel" aria-labelledby="st-h"><div className="panel__head"><h2 id="st-h">Recipe steps</h2></div><div className="panel__body"><StepsList steps={s.steps} /></div></section>
          )}
        </>
      )}
      {dialog === 'dose' && <DoseDialog s={s} onClose={() => setDialog(null)} />}
      {dialog === 'void' && <VoidDialog s={s} onClose={() => setDialog(null)} />}
    </>
  )
}
