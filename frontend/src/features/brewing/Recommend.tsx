import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { lab, type Method, type Objective, type Recommendation } from '../../api/brewing'
import { errorMessage } from '../../api/client'
import { Button } from '../../components/Button'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { formatGrams } from '../../lib/format'
import { ObjectivePicker } from './Brew'
import { METHOD_LABELS, VARIABLE_LABELS, formatDuration } from './brewFormat'
import { LabNav } from './LabPage'
import { type RecipePrefill } from './Recipes'
import { BasisTag, EquipmentSelect, StepsList } from './parts'
import { draftFromVersion, useEquipment, useCoffeeOptions } from './params'
import './brewing.css'

function prefillFrom(rec: Recommendation, coffeeName: string, objective: string | null): RecipePrefill {
  return {
    name: `${coffeeName} ${rec.is_generic ? 'starting' : 'suggested'} recipe`,
    coffee_id: rec.coffee_id,
    method: rec.method,
    description: objective ? `Starting recipe; objective: ${objective}.` : 'Starting recipe from the Brewing Lab.',
    from_recommendation: true,
    draft: {
      ...draftFromVersion({
        dose_mg: rec.dose_mg, water_mg: rec.water_mg, water_temp_c: rec.water_temp_c, grind_setting: rec.grind_setting,
        target_time_s: rec.target_time_s, brewer_id: rec.brewer_id, grinder_id: rec.grinder_id, filter_id: rec.filter_id,
        water_note: null, notes: `Grind: ${rec.grind_guidance}.`, steps: rec.steps,
      }),
    },
  }
}

export function RecommendPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const options = useCoffeeOptions()
  const equipment = useEquipment()
  const [coffeeId, setCoffeeId] = useState(params.get('coffee') ?? '')
  const [method, setMethod] = useState<Method>('pour_over')
  const [objective, setObjective] = useState<Objective | ''>('')
  const [objectiveText, setObjectiveText] = useState('')
  const [brewer, setBrewer] = useState('')
  const [grinder, setGrinder] = useState('')
  const coffee = options.data?.items.find((c) => String(c.id) === coffeeId)
  const rec = useMutation({
    mutationFn: () => lab.recommend({
      coffee_id: Number(coffeeId), method, objective: objective || null,
      objective_text: objective === 'tasting_note' || objective === 'custom' ? objectiveText.trim() || null : null,
      brewer_id: brewer ? Number(brewer) : null, grinder_id: grinder ? Number(grinder) : null,
    }),
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    if (coffeeId) rec.mutate()
  }
  const r = rec.data
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Starting recipe">
        A transparent, rule-based suggestion: each value says where it comes from. It is a place to start and adjust, not a promise about the cup.
      </PageHeader>
      <LabNav />
      <form className="lab-form" onSubmit={submit} noValidate>
        <div className="form-grid">
          <Field label="Coffee" required>
            <select className="select" value={coffeeId} onChange={(e) => { setCoffeeId(e.target.value); setObjectiveText('') }}>
              <option value="">Choose a coffee…</option>
              {options.data?.items.filter((c) => !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
          <Field label="Method">
            <select className="select" value={method} onChange={(e) => setMethod(e.target.value as Method)}>
              {Object.entries(METHOD_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
          <EquipmentSelect category="brewer" label="Brewer" value={brewer} onChange={setBrewer} list={equipment.data} hint="Default: your first active brewer." />
          <EquipmentSelect category="grinder" label="Grinder" value={grinder} onChange={setGrinder} list={equipment.data} />
        </div>
        <ObjectivePicker objective={objective} text={objectiveText} notes={coffee?.tasting_notes.map((n) => n.note) ?? []} idPrefix="rec"
          onChange={(o, t) => { setObjective(o); setObjectiveText(t) }} />
        <div className="form-actions">
          <Button type="submit" variant="primary" disabled={!coffeeId || ((objective === 'tasting_note' || objective === 'custom') && !objectiveText.trim())} pending={rec.isPending}>Suggest a starting recipe</Button>
        </div>
        {rec.isError && <p className="form-banner" role="alert">{errorMessage(rec.error)}</p>}
      </form>

      {r && (
        <section className="panel recommendation" aria-labelledby="r-h" aria-live="polite">
          <div className="panel__head">
            <h2 id="r-h">{r.name}</h2>
            <span className="muted">{r.is_generic ? 'Generic starting point' : 'Based on your own records'}</span>
          </div>
          <div className="panel__body">
            <dl className="record lab-record">
              <div><dt className="label">Dose</dt><dd className="num">{formatGrams(r.dose_mg)}</dd></div>
              <div><dt className="label">Water</dt><dd className="num">{formatGrams(r.water_mg)}</dd></div>
              <div><dt className="label">Ratio</dt><dd className="num">{r.ratio}</dd></div>
              <div><dt className="label">Temperature</dt><dd className="num">{r.water_temp_c === null ? 'Room / cold' : `${r.water_temp_c} °C`}</dd></div>
              <div><dt className="label">Time</dt><dd className="num">{formatDuration(r.target_time_s)}</dd></div>
              <div><dt className="label">Grind</dt><dd>{r.grind_setting ?? r.grind_guidance}</dd></div>
            </dl>
            {r.cautions.map((c) => <p key={c} className="form-banner form-banner--warn">{c}</p>)}
            <h3 className="label lab-sub">Why these values</h3>
            <ul className="reasons">
              {r.reasons.map((x, i) => <li key={i}><BasisTag basis={x.basis} /> {x.text}</li>)}
            </ul>
            <h3 className="label lab-sub">What the coffee record says</h3>
            <p className="muted">
              {Object.entries(r.known).filter(([, v]) => v).map(([k, v]) => `${k.replace('_', ' ')}: ${v}`).join(' · ') || 'Nothing recorded.'}
              {r.missing.length > 0 && <> · Unknown: {r.missing.join(', ')} (not guessed)</>}
            </p>
            {r.steps.length > 0 && (<><h3 className="label lab-sub">Steps</h3><StepsList steps={r.steps} /></>)}
            {r.suggestions.length > 0 && (
              <>
                <h3 className="label lab-sub">Experiments to try next — one change at a time</h3>
                <ul className="reasons">
                  {r.suggestions.map((s, i) => (
                    <li key={i}><BasisTag basis={s.basis} /> <strong>{s.direction} {VARIABLE_LABELS[s.variable] ?? s.variable.replace(/_/g, ' ')}</strong>
                      {' '}({Object.entries(s.change).map(([k, v]) => (k === 'water_mg' ? `water ${formatGrams(Number(v))}` : k === 'water_temp_c' ? `${v} °C` : String(v))).join(', ')}): {s.rationale}</li>
                  ))}
                </ul>
              </>
            )}
            <div className="form-actions">
              <Button variant="primary" onClick={() => navigate('/lab/recipes/new', { state: { prefill: prefillFrom(r, coffee?.name ?? 'Coffee', objective || null) } })}>
                Save as a recipe…
              </Button>
            </div>
            <p className="muted">Saving opens the recipe form so you can adjust anything first. From the saved recipe you can brew it or start an experiment.</p>
          </div>
        </section>
      )}
    </>
  )
}
