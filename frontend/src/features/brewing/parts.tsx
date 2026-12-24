// Shared Brewing Lab building blocks: parameter form, equipment selects, records, rows.
import { type ReactNode } from 'react'
import { Link } from 'react-router'
import { type Basis, type Category, type Equipment, type Session, type Step, type StepKind, type Version } from '../../api/brewing'
import { Button } from '../../components/Button'
import { Field } from '../../components/Field'
import { StatusMark } from '../../components/Inventory'
import { formatGrams, formatShortDateTime, parseGramsToMg } from '../../lib/format'
import { fieldError } from '../../lib/hooks'
import {
  BASIS_LABELS, METHOD_LABELS, STEP_LABELS, formatDuration, objectiveLabel, ratioText, stepClock, ticketName, ticketParams, timedSteps,
} from './brewFormat'
import { useEquipment, type Errors, type ParamDraft, type StepDraft } from './params'

export function EquipmentSelect({ category, value, onChange, label, error, list, hint }: {
  category: Category
  value: string
  onChange: (v: string) => void
  label: string
  error?: string
  list: Equipment[] | undefined
  hint?: ReactNode
}) {
  const options = (list ?? []).filter((e) => e.category === category && (!e.is_archived || String(e.id) === value))
  return (
    <Field label={label} error={error} hint={hint}>
      <select className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{options.length ? 'None' : 'None registered'}</option>
        {options.map((e) => (
          <option key={e.id} value={e.id}>{e.name}{e.is_archived ? ' (archived)' : ''}</option>
        ))}
      </select>
    </Field>
  )
}

/** Server field errors map onto the draft's field names. */
const SERVER_FIELDS: Record<string, string> = {
  dose: 'dose_mg', water: 'water_mg', temp: 'water_temp_c', grind: 'grind_setting', time: 'target_time_s',
  brewer: 'brewer_id', grinder: 'grinder_id', filter: 'filter_id',
}

export function ParametersForm({ d, set, errors, server, showSteps = true, grindHint }: {
  d: ParamDraft
  set: (patch: Partial<ParamDraft>) => void
  errors: Errors
  server: unknown
  showSteps?: boolean
  grindHint?: ReactNode
}) {
  const equipment = useEquipment(true)
  const err = (f: string) => errors[f] ?? fieldError(server, SERVER_FIELDS[f] ?? f)
  const grinder = equipment.data?.find((e) => String(e.id) === d.grinder)
  const ratio = ratioText(parseGramsToMg(d.dose), parseGramsToMg(d.water))
  return (
    <>
      <div className="form-grid">
        <Field label="Coffee dose" required unit="g" error={err('dose')}>
          <input className="input num" inputMode="decimal" value={d.dose} onChange={(e) => set({ dose: e.target.value })} />
        </Field>
        <Field label="Water" required unit="g" error={err('water')} hint={ratio ? <>Ratio <span className="num">{ratio}</span></> : 'Weighed water (espresso: the beverage yield).'}>
          <input className="input num" inputMode="decimal" value={d.water} onChange={(e) => set({ water: e.target.value })} />
        </Field>
        <Field label="Water temperature" unit="°C" error={err('temp')}>
          <input className="input num" inputMode="numeric" value={d.temp} onChange={(e) => set({ temp: e.target.value })} />
        </Field>
        <Field label="Target time" error={err('time')} hint="m:ss, e.g. 3:00">
          <input className="input num" inputMode="numeric" value={d.time} onChange={(e) => set({ time: e.target.value })} />
        </Field>
        <EquipmentSelect category="brewer" label="Brewer" value={d.brewer} onChange={(v) => set({ brewer: v })} list={equipment.data} error={err('brewer')} />
        <EquipmentSelect category="grinder" label="Grinder" value={d.grinder} onChange={(v) => set({ grinder: v })} list={equipment.data} error={err('grinder')} />
        <Field
          label="Grind setting"
          error={err('grind')}
          hint={grindHint ?? (grinder?.setting_convention ? `${grinder.name}: ${grinder.setting_convention}` : 'As shown on your grinder; not comparable across grinders.')}
        >
          <input className="input" maxLength={200} value={d.grind} onChange={(e) => set({ grind: e.target.value })} />
        </Field>
        <EquipmentSelect category="filter" label="Filter" value={d.filter} onChange={(v) => set({ filter: v })} list={equipment.data} error={err('filter')} />
        <Field label="Water notes" className="span-all" hint="Brand, recipe or minerals, if you track them." error={err('water_note')}>
          <input className="input" maxLength={5000} value={d.water_note} onChange={(e) => set({ water_note: e.target.value })} />
        </Field>
        <Field label="Preparation notes" className="span-all" error={err('notes')}>
          <textarea className="textarea" rows={2} maxLength={5000} value={d.notes} onChange={(e) => set({ notes: e.target.value })} />
        </Field>
      </div>
      {showSteps && <StepsEditor steps={d.steps} onChange={(steps) => set({ steps })} errors={errors} server={server} />}
    </>
  )
}

function StepsEditor({ steps, onChange, errors, server }: { steps: StepDraft[]; onChange: (s: StepDraft[]) => void; errors: Errors; server: unknown }) {
  const update = (i: number, patch: Partial<StepDraft>) => onChange(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)))
  const move = (i: number, by: number) => {
    const next = [...steps]
    const [item] = next.splice(i, 1)
    next.splice(i + by, 0, item)
    onChange(next)
  }
  return (
    <fieldset className="steps-editor">
      <legend className="label">Brewing steps</legend>
      {steps.length === 0 && <p className="muted">No steps. Add them for guided brewing, or leave the recipe as parameters only.</p>}
      <ol>
        {steps.map((s, i) => (
          <li key={i} className="steps-editor__row">
            <span className="steps-editor__n num" aria-hidden="true">{i + 1}</span>
            <label className="visually-hidden" htmlFor={`step-kind-${i}`}>Step {i + 1} type</label>
            <select id={`step-kind-${i}`} className="select" value={s.kind} onChange={(e) => update(i, { kind: e.target.value as StepKind })}>
              {Object.entries(STEP_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <label className="visually-hidden" htmlFor={`step-start-${i}`}>Step {i + 1} starts at</label>
            <input id={`step-start-${i}`} className="input num" placeholder="at m:ss" value={s.start} onChange={(e) => update(i, { start: e.target.value })} />
            <label className="visually-hidden" htmlFor={`step-water-${i}`}>Step {i + 1} water total in grams</label>
            <input id={`step-water-${i}`} className="input num" inputMode="decimal" placeholder="to g" value={s.water} onChange={(e) => update(i, { water: e.target.value })} />
            <label className="visually-hidden" htmlFor={`step-text-${i}`}>Step {i + 1} instruction</label>
            <input id={`step-text-${i}`} className="input steps-editor__text" placeholder="Instruction" maxLength={5000} value={s.instruction} onChange={(e) => update(i, { instruction: e.target.value })} />
            <span className="steps-editor__tools">
              <Button size="sm" variant="quiet" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move step ${i + 1} up`}>↑</Button>
              <Button size="sm" variant="quiet" disabled={i === steps.length - 1} onClick={() => move(i, 1)} aria-label={`Move step ${i + 1} down`}>↓</Button>
              <Button size="sm" variant="quiet" onClick={() => onChange(steps.filter((_, j) => j !== i))} aria-label={`Remove step ${i + 1}`}>Remove</Button>
            </span>
            {(errors[`step${i}`] || fieldError(server, `steps[${i}].start_s`) || fieldError(server, `steps[${i}].water_target_mg`)) && (
              <p className="field__error steps-editor__error">
                {errors[`step${i}`] ?? fieldError(server, `steps[${i}].start_s`) ?? fieldError(server, `steps[${i}].water_target_mg`)}
              </p>
            )}
          </li>
        ))}
      </ol>
      <Button size="sm" disabled={steps.length >= 30} onClick={() => onChange([...steps, { kind: steps.length ? 'pour' : 'bloom', start: '', water: '', instruction: '' }])}>
        Add step
      </Button>
    </fieldset>
  )
}


// --- read-only displays ------------------------------------------------------------------

function Item({ label, children, unknown }: { label: string; children: ReactNode; unknown?: boolean }) {
  return (
    <div>
      <dt className="label">{label}</dt>
      <dd className={unknown ? 'unknown' : 'num'}>{children}</dd>
    </div>
  )
}

export function ParamRecord({ v }: { v: Version }) {
  return (
    <dl className="record lab-record">
      <Item label="Dose">{formatGrams(v.dose_mg)}</Item>
      <Item label="Water">{formatGrams(v.water_mg)}</Item>
      <Item label="Ratio">{v.ratio ?? '—'}</Item>
      <Item label="Temperature" unknown={v.water_temp_c === null}>{v.water_temp_c === null ? 'Not set' : `${v.water_temp_c} °C`}</Item>
      <Item label="Grind" unknown={!v.grind_setting}>{v.grind_setting ? `${v.grind_setting}${v.grinder_name ? ` · ${v.grinder_name}` : ''}` : 'Not set'}</Item>
      <Item label="Target time" unknown={v.target_time_s === null}>{v.target_time_s === null ? 'Not set' : formatDuration(v.target_time_s)}</Item>
      <Item label="Brewer" unknown={!v.brewer_name}>{v.brewer_name ?? 'Not set'}</Item>
      <Item label="Filter" unknown={!v.filter_name}>{v.filter_name ?? 'Not set'}</Item>
      {v.water_note && <Item label="Water notes">{v.water_note}</Item>}
    </dl>
  )
}

export function StepsList({ steps, current }: { steps: (Step & { position?: number })[]; current?: number }) {
  if (steps.length === 0) return <p className="muted">No steps recorded.</p>
  return (
    <ol className="steps-list">
      {steps.map((s, i) => (
        <li key={i} className={current === i ? 'is-current' : undefined} aria-current={current === i ? 'step' : undefined}>
          <span className="steps-list__time num">{s.start_s === null ? '' : formatDuration(s.start_s)}</span>
          <span className="steps-list__kind">{STEP_LABELS[s.kind]}</span>
          <span className="steps-list__water num">{s.water_target_mg === null ? '' : `to ${formatGrams(s.water_target_mg)}`}</span>
          <span className="steps-list__text">{s.instruction}</span>
        </li>
      ))}
    </ol>
  )
}

/** Hero band: what was brewed and the parameters the record really has. */
export function BrewTicket({ s }: { s: Session }) {
  const params = ticketParams(s)
  return (
    <section className="brew-ticket" aria-labelledby="ticket-h">
      <h2 id="ticket-h" className="brew-ticket__name">{ticketName(s)}</h2>
      {params.length > 0 && (
        <dl className="brew-ticket__params num">
          {params.map((p) => (
            <div key={p.label}>
              <dt>{p.label}</dt>
              <dd>{p.value}{p.planned && <span className="brew-ticket__planned"> planned</span>}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}

/** Static picture of the timed steps; the hidden list is its text alternative. */
export function StepTimeline({ steps }: { steps: Step[] }) {
  const timed = timedSteps(steps)
  if (timed.length === 0) return null
  const water = (mg: number | null) => (mg === null ? null : `to ${formatGrams(mg)}`)
  return (
    <div className="step-timeline">
      {/* tabIndex -1: some browsers make any scrolling box a tab stop, and this one is hidden from screen readers */}
      <ol className="step-timeline__track" aria-hidden="true" tabIndex={-1}>
        {timed.map((s, i) => (
          <li key={i}>
            <span className="step-timeline__time num">{stepClock(s.start_s)}</span>
            <span className="step-timeline__kind">{STEP_LABELS[s.kind]}</span>
            {s.water_target_mg !== null && <span className="muted num">{water(s.water_target_mg)}</span>}
          </li>
        ))}
      </ol>
      <ol className="visually-hidden" aria-label="Step timeline">
        {timed.map((s, i) => (
          <li key={i}>
            {[`At ${stepClock(s.start_s)}`, STEP_LABELS[s.kind], water(s.water_target_mg), s.instruction].filter(Boolean).join(', ')}
          </li>
        ))}
      </ol>
    </div>
  )
}

/** The rating and tasting notes of a reviewed brew. No rating means no numeral. */
export function Verdict({ review }: { review: Session['review'] }) {
  if (!review) return null
  // Enjoyment (1–10) and the phone's 1–5 rating are separate scales; never converted.
  const rating = review.enjoyment !== null
    ? { value: review.enjoyment, max: 10, label: 'Enjoyment' }
    : review.rating_5 !== null ? { value: review.rating_5, max: 5, label: 'Brew Bench rating' } : null
  const tasted = review.observed_notes.join(', ')
  if (!rating && !tasted && !review.notes) return null
  return (
    <section className="panel brew-verdict" aria-labelledby="verdict-h">
      <div className="panel__head"><h2 id="verdict-h">Verdict</h2></div>
      <div className="panel__body">
        {rating && (
          <p className="brew-verdict__rating">
            <span className="visually-hidden">{rating.label} {rating.value} out of {rating.max}</span>
            <span className="brew-verdict__numeral num" aria-hidden="true">{rating.value}</span>
            <span className="muted num" aria-hidden="true">/{rating.max} · {rating.label}</span>
          </p>
        )}
        {tasted && <p className="brew-verdict__notes">{tasted}</p>}
        {review.notes && <p className="brew-verdict__notes">{review.notes}</p>}
      </div>
    </section>
  )
}

export function BasisTag({ basis }: { basis: Basis }) {
  return <span className={`basis-tag basis--${basis}`}>{BASIS_LABELS[basis]}</span>
}

export function SessionStatusMark({ s }: { s: Pick<Session, 'status'> }) {
  if (s.status === 'draft') return <StatusMark kind="resting">Draft</StatusMark>
  if (s.status === 'voided') return <StatusMark kind="cancelled">Voided</StatusMark>
  return <StatusMark kind="neutral">Completed</StatusMark>
}

export function SessionRow({ s, select }: { s: Session; select?: { checked: boolean; disabled: boolean; onChange: (v: boolean) => void } }) {
  const dose = s.status === 'draft' ? s.planned_dose_mg : s.dose_mg
  return (
    <li className="brew-row">
      {select && (
        <label className="check brew-row__select">
          <input type="checkbox" checked={select.checked} disabled={select.disabled} onChange={(e) => select.onChange(e.target.checked)} />
          <span className="visually-hidden">Select brew {s.id} for comparison</span>
        </label>
      )}
      <div className="brew-row__main">
        <Link to={`/lab/brews/${s.id}`} className="link-plain brew-row__title">
          {s.coffee_name}
        </Link>
        <span className="muted">
          {s.recipe_name ? `${s.recipe_name} v${s.recipe_version_number}` : `${METHOD_LABELS[s.method]} · manual`}
          {s.arm_label && !s.recipe_name?.endsWith(s.arm_label) ? ` · ${s.arm_label}` : ''}
        </span>
      </div>
      <span className="brew-row__params num">
        {dose ? formatGrams(dose) : '—'}
        {s.ratio || s.planned_ratio ? ` · ${s.ratio ?? s.planned_ratio}` : ''}
        {s.brew_time_s ? ` · ${formatDuration(s.brew_time_s)}` : ''}
      </span>
      <span className="brew-row__review">
        {s.review?.enjoyment ? <span className="num"><strong>{s.review.enjoyment}</strong>/10</span> : s.status === 'completed' && s.review?.rating_5 == null ? <span className="muted">Not reviewed</span> : null}
        {s.review?.rating_5 != null && <span className="num muted" title="Brew Bench rating (1–5)">{s.review.rating_5}/5 Brew Bench</span>}
        {s.objective && <span className="muted brew-row__objective">{objectiveLabel(s.objective, s.objective_text)}</span>}
      </span>
      <span className="brew-row__when muted num">{formatShortDateTime(s.brewed_at)}</span>
      <SessionStatusMark s={s} />
    </li>
  )
}
