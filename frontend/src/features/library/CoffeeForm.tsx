import { useQuery } from '@tanstack/react-query'
import { useState, type KeyboardEvent } from 'react'
import { coffees, roasters } from '../../api/endpoints'
import { type CoffeeErrors, type CoffeeValues } from './coffeeValues'
import { Field } from '../../components/Field'
import { fieldError } from '../../lib/hooks'
import { flavourFamily } from '../shelf/flavourFamily'
import './library.css'

export function TastingNotesInput({ value, onChange, onDraft, id, error }: {
  value: string[]; onChange: (v: string[]) => void; onDraft?: (draft: string) => void; id?: string; error?: string
}) {
  const [draft, setText] = useState('')
  const setDraft = (text: string) => {
    setText(text)
    onDraft?.(text)
  }
  function add(raw: string) {
    const parts = raw.split(',').map((p) => p.trim().replace(/\s+/g, ' ')).filter(Boolean)
    const next = [...value]
    for (const p of parts) {
      if (p.length <= 100 && !next.some((x) => x.toLowerCase() === p.toLowerCase()) && next.length < 30) next.push(p)
    }
    onChange(next)
    setDraft('')
  }
  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault()
      if (draft.trim()) add(draft)
    } else if (e.key === 'Backspace' && !draft && value.length) {
      onChange(value.slice(0, -1))
    }
  }
  return (
    <div className="notes-input" aria-invalid={error ? true : undefined}>
      {value.map((note, i) => (
        <span key={note} className="note-chip" style={noteColours(note)}>
          {note}
          <button type="button" aria-label={`Remove ${note}`} onClick={() => onChange(value.filter((_, j) => j !== i))}>
            ×
          </button>
        </span>
      ))}
      <input
        id={id}
        value={draft}
        maxLength={100}
        placeholder={value.length ? 'Add another' : 'e.g. jasmine, bergamot, peach'}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={onKey}
        onBlur={() => draft.trim() && add(draft)}
        aria-describedby={id ? `${id}-hint` : undefined}
      />
    </div>
  )
}

function noteColours(note: string) {
  const family = flavourFamily(note)
  return { background: `var(--flavour-${family})`, color: `var(--flavour-${family}-ink)` }
}

interface FieldsProps {
  v: CoffeeValues
  set: (patch: Partial<CoffeeValues>) => void
  errors: CoffeeErrors
  server: unknown
  allowNewRoaster?: boolean
  newRoaster?: { name: string; country: string }
  setNewRoaster?: (r: { name: string; country: string }) => void
}

type SectionProps = Pick<FieldsProps, 'v' | 'set' | 'errors' | 'server'>

function fieldBinding({ v, set, errors, server }: SectionProps) {
  return {
    e: (k: keyof CoffeeValues) => errors[k] ?? fieldError(server, k),
    bind: (k: keyof CoffeeValues) => ({
      value: v[k] as string,
      onChange: (ev: { target: { value: string } }) => set({ [k]: ev.target.value } as Partial<CoffeeValues>),
    }),
  }
}

/** Suggestions for the free-text fields, from what is already recorded. */
export function CoffeeDatalists() {
  const facets = useQuery({ queryKey: ['coffees', 'facets'], queryFn: coffees.facets, staleTime: 60_000 })
  return (
    <>
      <datalist id="dl-countries">{facets.data?.countries.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="dl-processes">{facets.data?.processes.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="dl-roasts">{facets.data?.roast_levels.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="dl-varieties">{facets.data?.varieties.map((x) => <option key={x} value={x} />)}</datalist>
    </>
  )
}

export function ProvenanceFields({ v, set, errors, server }: SectionProps) {
  const { e, bind } = fieldBinding({ v, set, errors, server })
  return (
    <>
      <div className="form-grid">
        <Field label="Country" error={e('country')}><input className="input" list="dl-countries" maxLength={200} {...bind('country')} /></Field>
        <Field label="Region" error={e('region')}><input className="input" maxLength={200} {...bind('region')} /></Field>
        <Field label="Farm or washing station" error={e('farm')}><input className="input" maxLength={200} {...bind('farm')} /></Field>
        <Field label="Producer" error={e('producer')}><input className="input" maxLength={200} {...bind('producer')} /></Field>
        <Field label="Cooperative" error={e('cooperative')}><input className="input" maxLength={200} {...bind('cooperative')} /></Field>
        <Field label="Lot" error={e('lot')}><input className="input" maxLength={200} {...bind('lot')} /></Field>
        <Field label="Variety" error={e('variety')}><input className="input" list="dl-varieties" maxLength={200} {...bind('variety')} /></Field>
        <Field label="Process" error={e('process')}><input className="input" list="dl-processes" maxLength={200} {...bind('process')} /></Field>
        <Field label="Process detail" error={e('process_detail')} hint="e.g. 72 h anaerobic"><input className="input" maxLength={200} {...bind('process_detail')} /></Field>
        <Field label="Altitude from" unit="m" error={e('altitude_min_m')}><input className="input" inputMode="numeric" {...bind('altitude_min_m')} /></Field>
        <Field label="Altitude to" unit="m" error={e('altitude_max_m')}><input className="input" inputMode="numeric" {...bind('altitude_max_m')} /></Field>
        <Field label="Harvest year" error={e('harvest_year')}><input className="input" inputMode="numeric" maxLength={4} {...bind('harvest_year')} /></Field>
        <Field label="Harvest note" error={e('harvest_note')} hint="e.g. Oct–Dec 2025"><input className="input" maxLength={200} {...bind('harvest_note')} /></Field>
      </div>
      <label className="check">
        <input type="checkbox" checked={v.is_blend} onChange={(ev) => set({ is_blend: ev.target.checked })} />
        This is a blend
      </label>
      {v.is_blend && (
        <Field label="Blend components" error={e('blend_description')}>
          <textarea className="textarea" rows={2} maxLength={5000} {...bind('blend_description')} />
        </Field>
      )}
    </>
  )
}

export function YoursFields({ v, set, errors, server }: SectionProps) {
  const { e, bind } = fieldBinding({ v, set, errors, server })
  return (
    <>
      <div className="form-grid form-grid--2">
        <Field label="Preferred rest after roast" unit="days" error={e('default_rest_days')} hint="Your own resting preference for bags of this coffee; it never blocks brewing.">
          <input className="input" inputMode="numeric" {...bind('default_rest_days')} />
        </Field>
        <Field label="Would you buy it again?" error={e('repurchase')}>
          <select className="select" {...bind('repurchase')}>
            <option value="">Not decided</option>
            <option value="yes">Yes</option>
            <option value="maybe">Maybe</option>
            <option value="no">No</option>
          </select>
        </Field>
        <fieldset className="field span-all" style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="field__label" style={{ width: '100%' }}>
            <span>Enjoyment</span><span className="field__optional"> Optional, 1–10: how much you enjoyed it (not a cupping score)</span>
          </legend>
          <div className="rating">
            {Array.from({ length: 10 }, (_, i) => i + 1).map((r) => (
              <button key={r} type="button" aria-pressed={v.enjoyment_rating === r} aria-label={`Enjoyment ${r} of 10`} onClick={() => set({ enjoyment_rating: v.enjoyment_rating === r ? null : r })}>
                {r}
              </button>
            ))}
          </div>
        </fieldset>
        <Field label="Your notes" className="span-all" error={e('personal_notes')}>
          <textarea className="textarea serif" rows={4} maxLength={5000} {...bind('personal_notes')} />
        </Field>
      </div>
      <div className="filters__toggles">
        <label className="check">
          <input type="checkbox" checked={v.is_favorite} onChange={(ev) => set({ is_favorite: ev.target.checked })} />
          Favorite
        </label>
        <label className="check">
          <input type="checkbox" checked={v.is_wishlisted} onChange={(ev) => set({ is_wishlisted: ev.target.checked })} />
          On my wishlist
        </label>
      </div>
      {v.is_wishlisted && (
        <Field label="Wishlist note" error={e('wishlist_note')} hint="Why you want it, where to buy it…">
          <textarea className="textarea" rows={2} maxLength={5000} {...bind('wishlist_note')} />
        </Field>
      )}
    </>
  )
}

export function CoffeeFields({ v, set, errors, server, allowNewRoaster = false, newRoaster, setNewRoaster }: FieldsProps) {
  const roasterList = useQuery({ queryKey: ['roasters', 'all-names'], queryFn: () => roasters.list({ status: 'all', limit: 200 }), staleTime: 60_000 })
  const { e, bind } = fieldBinding({ v, set, errors, server })

  return (
    <>
      <CoffeeDatalists />

      <section className="form-section">
        <div className="form-section__head">
          <h2>The coffee</h2>
          <p>Only the name is required. Everything else can be added later.</p>
        </div>
        <div className="form-grid form-grid--2">
          <Field label="Coffee name" required error={e('name')} hint="As printed on the bag, e.g. “Gesha Village Lot 74”.">
            <input className="input" maxLength={200} autoFocus {...bind('name')} />
          </Field>
          <Field label="Roaster" error={e('roaster_id')}>
            <select className="select" {...bind('roaster_id')}>
              <option value="">Not recorded</option>
              {allowNewRoaster && <option value="new">+ New roaster…</option>}
              {roasterList.data?.items.map((r) => (
                <option key={r.id} value={r.id} disabled={r.is_archived && String(r.id) !== v.roaster_id}>
                  {r.name}{r.is_archived ? ' (archived)' : ''}
                </option>
              ))}
            </select>
          </Field>
          {allowNewRoaster && v.roaster_id === 'new' && newRoaster && setNewRoaster && (
            <>
              <Field label="New roaster name" required error={errors.new_roaster_name}>
                <input className="input" maxLength={200} value={newRoaster.name} onChange={(ev) => setNewRoaster({ ...newRoaster, name: ev.target.value })} />
              </Field>
              <Field label="Roaster country">
                <input className="input" maxLength={200} value={newRoaster.country} onChange={(ev) => setNewRoaster({ ...newRoaster, country: ev.target.value })} />
              </Field>
            </>
          )}
        </div>
      </section>

      <section className="form-section">
        <div className="form-section__head">
          <h2>Provenance</h2>
          <p>Where it was grown and how it was processed. Leave unknown fields empty rather than guessing.</p>
        </div>
        <ProvenanceFields v={v} set={set} errors={errors} server={server} />
      </section>

      <section className="form-section">
        <div className="form-section__head">
          <h2>From the roaster</h2>
          <p>What the roaster says about it — kept separate from your own impressions.</p>
        </div>
        <div className="form-grid form-grid--2">
          <Field label="Roast level" error={e('roast_level')} hint="As the roaster states it."><input className="input" list="dl-roasts" maxLength={200} {...bind('roast_level')} /></Field>
          <div className="field">
            <label className="field__label" htmlFor="tasting-notes">
              <span>Roaster tasting notes</span><span className="field__optional"> Optional</span>
            </label>
            <TastingNotesInput id="tasting-notes" value={v.tasting_notes} onChange={(tasting_notes) => set({ tasting_notes })} error={e('tasting_notes')} />
            <p className="field__hint" id="tasting-notes-hint">Press Enter or comma after each note. Up to 30.</p>
            {e('tasting_notes') && <p className="field__error">{e('tasting_notes')}</p>}
          </div>
          <Field label="Roaster description" className="span-all" error={e('roaster_description')} hint="Paste the roaster’s own text; it is kept as written.">
            <textarea className="textarea serif" rows={4} maxLength={5000} {...bind('roaster_description')} />
          </Field>
        </div>
      </section>

      <section className="form-section">
        <div className="form-section__head">
          <h2>Yours</h2>
          <p>Your preferences and impressions. None of this is shared or scored.</p>
        </div>
        <YoursFields v={v} set={set} errors={errors} server={server} />
      </section>
    </>
  )
}
