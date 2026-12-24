import { useState, type CSSProperties, type ReactNode } from 'react'
import { CoffeeBag } from '../../components/CoffeeBag'
import { Field } from '../../components/Field'
import { roastTone } from '../../components/roastTone'
import { CURRENCIES, formatGrams, parseGramsToMg, todayISO } from '../../lib/format'
import { fieldError } from '../../lib/hooks'
import { MAX_G, type BagFields, type Errors } from '../inventory/bagFields'
import { bagHeight, bagSize } from '../shelf/bagHeight'
import { flavourFamily } from '../shelf/flavourFamily'

/** The label box is wider and shorter than the shelf's proportions, so that it can be read. */
const SCALE = { width: 2.3, height: 1.6 }

const shortDate = (iso: string) =>
  new Date(`${iso}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

/** The bag being described: same shape, colour and size rule as on the shelf. */
export function BagPreview({ name, roaster, notes, weight, roastDate, openedOn }: {
  name: string
  roaster: string
  notes: string[]
  weight: string
  roastDate: string
  openedOn: string
}) {
  const parsed = parseGramsToMg(weight)
  const mg = parsed !== null && parsed > 0 && parsed <= MAX_G * 1000 ? parsed : null
  const size = bagSize(mg)
  const width = Math.round(size.width * SCALE.width)
  const height = Math.round(size.height * SCALE.height)
  return (
    <aside className="register__preview" aria-label="Bag preview">
      <div className="register__stand">
        <div className="bag-preview" style={{ '--bag-width': `${width}px`, '--bag-height': `${height}px` } as CSSProperties}>
          <CoffeeBag
            width={width}
            fullHeight={height}
            height={bagHeight(height, mg, mg)}
            family={flavourFamily(notes[0])}
            opened={openedOn !== ''}
            number=""
          />
          <div className="bag-preview__label">
            <p className="bag-preview__name">{name.trim() || 'Coffee name'}</p>
            {roaster.trim() && <p className="bag-preview__roaster">{roaster.trim()}</p>}
            {notes.length > 0 && <p className="bag-preview__notes">{notes.join(', ')}</p>}
            <p className="bag-preview__facts">
              {mg !== null && <span className="bag-preview__grams figure-type">{formatGrams(mg)}</span>}
              {roastDate && <span className="bag-preview__date">Roasted {shortDate(roastDate)}</span>}
            </p>
          </div>
        </div>
        <div className="bag-preview__board" aria-hidden="true" />
        <p className="bag-preview__caption">The bag fills in as you type</p>
      </div>
    </aside>
  )
}

const ROASTS = ['Light', 'Medium-light', 'Medium', 'Medium-dark', 'Dark']

export function RoastSwatches({ value, onChange, error }: { value: string; onChange: (v: string) => void; error?: string }) {
  const chosen = roastTone(value)
  // The roaster's own wording (say "Nordic light"), put back when the swatch is pressed again.
  const [ownWords, setOwnWords] = useState('')
  function press(roast: string, pressed: boolean) {
    if (pressed) return onChange(ownWords)
    if (!chosen) setOwnWords(value)
    onChange(roast)
  }
  return (
    <fieldset className="field roast" aria-describedby="roast-hint">
      <legend className="field__label">Roast</legend>
      <div className="roast__swatches">
        {ROASTS.map((roast) => {
          const tone = roastTone(roast)!
          const pressed = chosen === tone
          return (
            <button
              key={roast}
              type="button"
              aria-label={`${roast} roast`}
              aria-pressed={pressed}
              style={{ background: `var(${tone})` }}
              onClick={() => press(roast, pressed)}
            />
          )
        })}
      </div>
      <p className="field__hint" id="roast-hint">
        {value.trim() ? `${value.trim()}, as the roaster states it` : 'As the roaster states it'}
      </p>
      {error && <p className="field__error">{error}</p>}
    </fieldset>
  )
}

interface BagProps {
  v: BagFields
  set: (patch: Partial<BagFields>) => void
  errors: Errors
  server: unknown
}

const problem = ({ errors, server }: BagProps, field: string, serverField = field) =>
  errors[field] ?? fieldError(server, serverField)

/** The two bag facts that are printed on it. */
export function BagBasics(props: BagProps) {
  const { v, set } = props
  return (
    <div className="register__pair register__pair--bag">
      <Field label="In the bag" unit="g" error={problem(props, 'weight', 'purchased_weight_mg')}>
        <input className="input" inputMode="decimal" autoComplete="off" value={v.weight} onChange={(e) => set({ weight: e.target.value })} />
      </Field>
      <Field label="Roasted on" error={problem(props, 'roast_date')} hint="Rest days are counted from this date.">
        <input className="input" type="date" max={todayISO()} value={v.roast_date} onChange={(e) => set({ roast_date: e.target.value })} />
      </Field>
    </div>
  )
}

export function BagDetails(props: BagProps & { coffeeRestDays: number | null }) {
  const { v, set, coffeeRestDays } = props
  return (
    <div className="form-grid">
      <Field label="Purchased on" error={problem(props, 'purchased_on')}>
        <input className="input" type="date" max={todayISO()} value={v.purchased_on} onChange={(e) => set({ purchased_on: e.target.value })} />
      </Field>
      <Field label="Opened on" error={problem(props, 'opened_on')} hint="Leave empty while the bag is sealed.">
        <input className="input" type="date" max={todayISO()} value={v.opened_on} onChange={(e) => set({ opened_on: e.target.value })} />
      </Field>
      <Field
        label="Rest before brewing"
        unit="days"
        error={problem(props, 'rest_days')}
        hint={coffeeRestDays !== null ? `Leave empty to use this coffee's ${coffeeRestDays}-day preference.` : 'Your own preference, not a rule.'}
      >
        <input className="input" inputMode="numeric" value={v.rest_days} onChange={(e) => set({ rest_days: e.target.value })} />
      </Field>
      <Field label="Price" error={problem(props, 'price')} hint="In the currency you paid.">
        <input className="input" inputMode="decimal" value={v.price} onChange={(e) => set({ price: e.target.value })} />
      </Field>
      <Field label="Currency" error={problem(props, 'currency')}>
        <select className="select" value={v.currency} onChange={(e) => set({ currency: e.target.value })}>
          <option value="">Not recorded</option>
          {CURRENCIES.map((c) => <option key={c}>{c}</option>)}
        </select>
      </Field>
      <Field label="Bag notes" className="span-all" error={problem(props, 'notes')}>
        <textarea className="textarea" rows={2} maxLength={5000} value={v.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
    </div>
  )
}

/** An optional group, closed until asked for. Its fields stay mounted so nothing is lost. */
export function Disclosure({ id, title, summary, action, open, onToggle, children }: {
  id: string
  title: string
  summary: string
  action: string
  open: boolean
  onToggle: () => void
  children: ReactNode
}) {
  return (
    <section className="disclosure">
      <div className="disclosure__head">
        <div>
          <h2>{title}</h2>
          <p>{summary}</p>
        </div>
        <button type="button" className="disclosure__toggle" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          {open ? `Hide ${title.toLowerCase()}` : action}
        </button>
      </div>
      <div id={id} className="disclosure__body" hidden={!open}>{children}</div>
    </section>
  )
}
