import { useQuery } from '@tanstack/react-query'
import { useId, useState, type KeyboardEvent } from 'react'
import { Link, NavLink } from 'react-router'
import {
  INTENSITIES,
  journal,
  type JournalEntry,
  type Origin,
  type ProfileKey,
  type Visit,
} from '../../api/sensory'
import { Field } from '../../components/Field'
import { formatDate } from '../../lib/format'
import { useCoffeeOptions } from '../brewing/params'
import './sensory.css'
import { type Assessment, BALANCE_WORDS, CONTEXT_LABELS, DIMENSION_LABELS, entryHref, entryName, INTENSITY_WORDS, normalizeNote, ORIGIN_LABELS, VISIT_KIND_LABELS } from './sensoryFormat'

export function SensoryNav({ className = '' }: { className?: string }) {
  return (
    <nav className={`sub-nav${className ? ` ${className}` : ''}`} aria-label="Sensory Journal">
      <NavLink to="/journal" end>Journal</NavLink>
      <NavLink to="/journal/new">Add tasting</NavLink>
      <NavLink to="/journal/cupping">Cupping</NavLink>
      <NavLink to="/journal/compare">Compare</NavLink>
      <NavLink to="/explore">Exploration</NavLink>
    </nav>
  )
}

export function OriginTag({ origin }: { origin: Origin }) {
  return <span className={`status ${origin === 'brew' ? 'status--active' : 'status--neutral'}`}>{ORIGIN_LABELS[origin]}</span>
}

export function Notes({ notes, roaster = false, label }: { notes: string[]; roaster?: boolean; label: string }) {
  if (notes.length === 0) return null
  return (
    <ul className="sx-notes" aria-label={label}>
      {notes.map((n) => <li key={n} className={`sx-note${roaster ? ' sx-note--roaster' : ''}`}>{n}</li>)}
    </ul>
  )
}

/** Horizontal bars on a visible 0–5 scale. Missing is drawn differently from zero and said in text. */
export function ProfileBars({ values, dims = [...INTENSITIES, 'balance'], means }: {
  values: Partial<Record<ProfileKey, number | string | null>>
  dims?: readonly ProfileKey[]
  means?: Partial<Record<ProfileKey, number>>
}) {
  const shown = dims.filter((d) => d in values)
  return (
    <dl className="sx-profile">
      <div className="sx-profile__scale" aria-hidden="true"><span /><span><span>0</span><span>5</span></span><span /></div>
      {shown.map((d) => {
        const raw = values[d]
        const v = raw === null || raw === undefined ? null : Number(raw)
        const min = d === 'balance' ? 1 : 0
        const n = means?.[d]
        return (
          <div key={d} className="sx-profile__row">
            <dt>{DIMENSION_LABELS[d]}</dt>
            <dd>
              <div className={`sx-bar${v === null ? ' sx-bar--missing' : v === 0 ? ' sx-bar--zero' : ''}`} aria-hidden="true">
                {v !== null && v > 0 && <span className="sx-bar__fill" style={{ width: `${(v / 5) * 100}%` }} />}
              </div>
            </dd>
            <dd className={`sx-profile__value${v === null ? ' is-missing' : ''}`}>
              {v === null ? 'not assessed' : <>{raw}<span className="muted"> / 5</span></>}
              {n !== undefined && v !== null && <span className="muted"> · n {n}</span>}
              <span className="visually-hidden">{v === null ? '' : d === 'balance' ? ` (${min}–5, ${BALANCE_WORDS[Math.round(v)] ?? ''})` : ` (${INTENSITY_WORDS[Math.round(v)] ?? ''})`}</span>
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

export function ScalePicker({ name, label, value, onChange, min = 0, max = 5, words }: {
  name: string
  label: string
  value: number | null
  onChange: (v: number | null) => void
  min?: number
  max?: number
  words?: string[]
}) {
  const id = useId()
  const opts = Array.from({ length: max - min + 1 }, (_, i) => min + i)
  return (
    <fieldset className="scale">
      <legend>{label}</legend>
      <div className="scale__opts" role="radiogroup" aria-label={label}>
        {opts.map((n) => (
          <label key={n} className="scale__opt" title={words?.[n]}>
            <input type="radio" name={`${id}-${name}`} checked={value === n} onChange={() => onChange(n)} />
            <span className="num">{n}</span>
            {words?.[n] && <span className="visually-hidden">{words[n]}</span>}
          </label>
        ))}
        <button type="button" className="scale__clear link" onClick={() => onChange(null)} disabled={value === null}>
          Clear<span className="visually-hidden"> {label}</span>
        </button>
      </div>
    </fieldset>
  )
}

export function AssessmentFields({ v, set }: { v: Assessment; set: (patch: Partial<Assessment>) => void }) {
  return (
    <div className="scale-group">
      {INTENSITIES.map((k) => (
        <ScalePicker key={k} name={k} label={DIMENSION_LABELS[k]} value={v[k]} onChange={(n) => set({ [k]: n })} words={INTENSITY_WORDS} />
      ))}
      <ScalePicker name="balance" label="Balance" value={v.balance} onChange={(n) => set({ balance: n })} min={1} words={BALANCE_WORDS} />
      <ScalePicker name="enjoyment" label="Enjoyment" value={v.enjoyment} onChange={(n) => set({ enjoyment: n })} min={1} max={10} />
    </div>
  )
}

/** Observed descriptors as chips; suggestions from your history, the roaster's notes and a small common list. */
export function DescriptorInput({ value, onChange, coffeeId, label = 'Observed notes', compact = false }: {
  value: string[]
  onChange: (v: string[]) => void
  coffeeId?: number | null
  label?: string
  compact?: boolean
}) {
  const id = useId()
  const [text, setText] = useState('')
  const q = normalizeNote(text)
  const suggestions = useQuery({
    queryKey: ['descriptors', q, coffeeId ?? null],
    queryFn: () => journal.descriptors(q, coffeeId),
    staleTime: 30_000,
  })
  const have = new Set(value.map((n) => n.toLocaleLowerCase()))
  function add(raw: string) {
    const note = normalizeNote(raw).slice(0, 60)
    if (!note || have.has(note.toLocaleLowerCase()) || value.length >= 30) { setText(''); return }
    onChange([...value, note])
    setText('')
  }
  function key(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add(text) }
    if (e.key === 'Backspace' && !text && value.length) onChange(value.slice(0, -1))
  }
  const list = (suggestions.data ?? []).filter((s) => !have.has(s.text.toLocaleLowerCase())).slice(0, compact ? 6 : 10)
  return (
    <div className="sx-desc">
      <label htmlFor={id} className="field__label"><span>{label}</span><span className="field__optional"> Optional</span></label>
      {value.length > 0 && (
        <ul className="sx-notes" aria-label={`${label} added`}>
          {value.map((n) => (
            <li key={n} className="sx-note">{n}<button type="button" aria-label={`Remove ${n}`} onClick={() => onChange(value.filter((x) => x !== n))}>×</button></li>
          ))}
        </ul>
      )}
      <div className="sx-desc__entry">
        <input id={id} className="input" value={text} maxLength={60} placeholder="Type a note, press Enter" onChange={(e) => setText(e.target.value)} onKeyDown={key} />
      </div>
      {list.length > 0 && (
        <div className="sx-suggest" aria-label="Suggestions">
          {list.map((s) => (
            <button key={`${s.source}-${s.text}`} type="button" onClick={() => add(s.text)}>
              {s.text} <small>{s.source === 'yours' ? `· yours ${s.count}` : s.source === 'roaster' ? '· roaster note' : ''}</small>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** Catalogue coffee or a free-text label; both optional. */
export function CoffeeIdentity({ coffeeId, coffeeLabel, roasterLabel, onChange }: {
  coffeeId: number | null
  coffeeLabel: string
  roasterLabel: string
  onChange: (patch: { coffeeId?: number | null; coffeeLabel?: string; roasterLabel?: string }) => void
}) {
  const options = useCoffeeOptions()
  return (
    <div className="form-grid form-grid--2">
      <Field label="Coffee from your catalogue" hint="You can link it later.">
        <select className="select" value={coffeeId ?? ''} onChange={(e) => onChange({ coffeeId: e.target.value ? Number(e.target.value) : null })}>
          <option value="">Not in my catalogue / unknown</option>
          {options.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}{c.roaster ? ` — ${c.roaster.name}` : ''}</option>)}
        </select>
      </Field>
      <Field label="Name as you know it" hint="Kept as recorded, even after linking.">
        <input className="input" maxLength={120} value={coffeeLabel} placeholder="e.g. the washed Kenyan on the bar" onChange={(e) => onChange({ coffeeLabel: e.target.value })} />
      </Field>
      <Field label="Roaster as you know it">
        <input className="input" maxLength={120} value={roasterLabel} onChange={(e) => onChange({ roasterLabel: e.target.value })} />
      </Field>
    </div>
  )
}

export function EntryRow({ e }: { e: JournalEntry }) {
  const d = new Date(e.tasted_at)
  return (
    <li className={`sx-entry${e.is_archived ? ' is-archived' : ''}`}>
      <div className="sx-entry__date">
        <strong className="num">{d.getDate()}</strong>
        {d.toLocaleDateString(undefined, { month: 'short' })}
      </div>
      <div>
        <h3 className="sx-entry__title"><Link to={entryHref(e)}>{entryName(e)}</Link></h3>
        <p className="sx-entry__meta">
          <OriginTag origin={e.origin} /> {CONTEXT_LABELS[e.context]}
          {e.detail && <> · {e.detail}</>}
          {(e.roaster?.name ?? e.roaster_label) && !e.identity_hidden && <> · {e.roaster?.name ?? e.roaster_label}</>}
          {!e.coffee && !e.identity_hidden && <> · not linked to the catalogue</>}
          {e.is_archived && <> · archived</>}
        </p>
        {e.observed_notes.length > 0 && <div className="sx-entry__notes"><Notes notes={e.observed_notes} label="Observed notes" /></div>}
      </div>
      <div className="sx-entry__score">
        {e.enjoyment !== null ? <><strong className="num">{e.enjoyment}</strong> / 10 enjoyment</> : 'not rated'}
      </div>
    </li>
  )
}


export function PlaceRow({ v, cover }: { v: Visit; cover?: string }) {
  return (
    <Link to={`/explore/${v.id}`} className="place">
      {cover && <img src={cover} alt="" loading="lazy" />}
      <span className="place__text">
        <strong>{v.venue_name}</strong>
        <span className="muted">
          {VISIT_KIND_LABELS[v.kind]}{v.city || v.country ? ` in ${v.city || v.country}` : ''}, {formatDate(v.visited_on)}.
          {v.would_return !== null && (v.would_return ? ' You would go back.' : ' You would not go back.')}
          {v.is_favorite && ' Favourite.'}{v.is_archived && ' Archived.'}
        </span>
      </span>
      {v.enjoyment !== null && <span className="place__score"><span className="figure-type">{v.enjoyment}</span> of 10</span>}
    </Link>
  )
}
