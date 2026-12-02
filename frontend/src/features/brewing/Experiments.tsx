import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { experiments, recipes, type Arm, type Experiment, type Objective, type ParameterChanges, type Parameters } from '../../api/brewing'
import { errorMessage } from '../../api/client'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate, formatGrams, plural } from '../../lib/format'
import { ObjectivePicker } from './Brew'
import { RESULT_LABELS, VARIABLE_LABELS, formatDuration, objectiveLabel } from './brewFormat'
import { LabNav } from './LabPage'
import { BasisTag, ParamRecord, ParametersForm, SessionRow } from './parts'
import { draftFromVersion, paramsFromDraft, useInvalidateBrewing, useParamDraft, validateParams, type Errors, useCoffeeOptions } from './params'
import './brewing.css'

// --- list ------------------------------------------------------------------------------------

export function ExperimentsPage() {
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') as 'active' | 'concluded' | 'all' | null) ?? 'all'
  const list = useQuery({ queryKey: ['experiments', { status }], queryFn: () => experiments.list({ status, limit: 100 }), placeholderData: keepPreviousData })
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Experiments" actions={<ButtonLink to="/lab/experiments/new" variant="primary">New experiment</ButtonLink>}>
        A baseline recipe and variations that each change one thing, brewed and reviewed toward one flavour objective.
      </PageHeader>
      <LabNav />
      <div className="segmented lab-filter" role="group" aria-label="Status">
        {(['all', 'active', 'concluded'] as const).map((s) => (
          <button key={s} type="button" aria-pressed={status === s} onClick={() => setParams(s === 'all' ? {} : { status: s }, { replace: true })}>
            {s === 'all' ? 'All' : s === 'active' ? 'Active' : 'Concluded'}
          </button>
        ))}
      </div>
      {list.isPending ? <LoadingRows rows={4} label="Loading experiments" /> : list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : list.data.items.length === 0 ? (
        <EmptyState title="No experiments" action={<ButtonLink to="/lab/experiments/new" variant="primary">Start an experiment</ButtonLink>}>
          Pick a recipe you brew for a coffee as the baseline, choose what you want more (or less) of, then try one change at a time.
        </EmptyState>
      ) : (
        <ul className="lab-list lab-list--cards">
          {list.data.items.map((e) => (
            <li key={e.id} className="panel">
              <div className="panel__body">
                <Link to={`/lab/experiments/${e.id}`} className="link-plain"><strong>{e.title}</strong></Link>
                <span className="muted">{e.coffee_name} · {objectiveLabel(e.objective, e.objective_text)} · {plural(e.arm_count, 'arm')} · {plural(e.brew_count, 'brew')} · {e.status === 'active' ? 'Active' : `Concluded ${formatDate(e.concluded_at)}`}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

// --- create ----------------------------------------------------------------------------------

export function NewExperimentPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const invalidate = useInvalidateBrewing()
  const options = useCoffeeOptions()
  const [coffeeId, setCoffeeId] = useState(params.get('coffee') ?? '')
  const [baseline, setBaseline] = useState(params.get('baseline') ?? '')
  const [title, setTitle] = useState('')
  const [objective, setObjective] = useState<Objective | ''>('sweetness')
  const [objectiveText, setObjectiveText] = useState('')
  const [hypothesis, setHypothesis] = useState('')
  const [error, setError] = useState<string>()
  const coffee = options.data?.items.find((c) => String(c.id) === coffeeId)
  const recipeList = useQuery({
    queryKey: ['recipes', { coffee_id: coffeeId, experiment: true }],
    queryFn: () => recipes.list({ coffee_id: Number(coffeeId), include_general: true, limit: 100 }),
    enabled: !!coffeeId,
  })
  const create = useMutation({
    mutationFn: () => experiments.create({
      coffee_id: Number(coffeeId), title: title.trim(), objective: objective as Objective,
      objective_text: objective === 'tasting_note' || objective === 'custom' ? objectiveText.trim() : null,
      hypothesis: hypothesis.trim() || null, baseline_version_id: Number(baseline),
    }),
    onSuccess: (e) => { invalidate(); navigate(`/lab/experiments/${e.id}`) },
  })
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!coffeeId || !baseline) return setError('Choose a coffee and a baseline recipe.')
    if (!title.trim()) return setError('Give the experiment a title.')
    if (!objective) return setError('Choose an objective.')
    if ((objective === 'tasting_note' || objective === 'custom') && !objectiveText.trim()) return setError('Describe the objective.')
    setError(undefined)
    create.mutate()
  }
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="New experiment">
        The baseline is a recipe version you already know. Variations are added on the experiment page.
      </PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        {(error || create.isError) && <p className="form-banner" role="alert">{error ?? errorMessage(create.error)}</p>}
        <div className="form-grid">
          <Field label="Coffee" required>
            <select className="select" value={coffeeId} onChange={(e) => { setCoffeeId(e.target.value); setBaseline('') }}>
              <option value="">Choose a coffee…</option>
              {options.data?.items.filter((c) => !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
          <Field label="Baseline recipe" required hint={coffeeId && recipeList.data?.items.length === 0 ? 'No recipes yet — write one or get a recommendation first.' : undefined}>
            <select className="select" value={baseline} disabled={!coffeeId} onChange={(e) => setBaseline(e.target.value)}>
              <option value="">Choose…</option>
              {baseline && !recipeList.data?.items.some((r) => String(r.current_version_id) === baseline) && <option value={baseline}>Selected version</option>}
              {recipeList.data?.items.map((r) => <option key={r.id} value={r.current_version_id}>{r.name} v{r.current_version_number} — {formatGrams(r.dose_mg)} · {r.ratio}</option>)}
            </select>
          </Field>
          <Field label="Title" required className="span-all">
            <input className="input" maxLength={200} value={title} placeholder="e.g. Sweeter Kenya" onChange={(e) => setTitle(e.target.value)} />
          </Field>
        </div>
        <ObjectivePicker objective={objective} text={objectiveText} notes={coffee?.tasting_notes.map((n) => n.note) ?? []} idPrefix="exp"
          onChange={(o, t) => { setObjective(o); setObjectiveText(t) }} />
        <Field label="Hypothesis" hint="What you expect, e.g. “finer grind brings out more sweetness”. Optional.">
          <input className="input" maxLength={5000} value={hypothesis} onChange={(e) => setHypothesis(e.target.value)} />
        </Field>
        <div className="form-actions">
          <ButtonLink to="/lab/experiments" variant="quiet">Cancel</ButtonLink>
          <Button type="submit" variant="primary" pending={create.isPending}>Create experiment</Button>
        </div>
      </form>
    </>
  )
}

// --- detail ----------------------------------------------------------------------------------

const CHANGE_KEYS: (keyof Parameters)[] = ['dose_mg', 'water_mg', 'water_temp_c', 'grind_setting', 'target_time_s', 'brewer_id', 'grinder_id', 'filter_id', 'water_note', 'steps']

function diff(base: Parameters, next: Parameters): ParameterChanges {
  const out: Record<string, unknown> = {}
  for (const k of CHANGE_KEYS) {
    const a = base[k] ?? null
    const b = next[k] ?? null
    if (JSON.stringify(a) !== JSON.stringify(b)) out[k] = b
  }
  return out as ParameterChanges
}

function VariantDialog({ e, onClose }: { e: Experiment; onClose: () => void }) {
  const invalidate = useInvalidateBrewing()
  const { notify } = useToast()
  const base = e.arms.find((a) => a.role === 'baseline')!.version
  const p = useParamDraft(draftFromVersion(base))
  const [label, setLabel] = useState('')
  const [hypothesis, setHypothesis] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const baseParams = paramsFromDraft(draftFromVersion(base))
  const changes = diff(baseParams, paramsFromDraft(p.d))
  const changed = [...new Set(Object.keys(changes).map((k) => VARIABLE_LABELS[k] ?? k))]
  const add = useMutation({
    mutationFn: () => experiments.addVariant(e.id, { label: label.trim(), hypothesis: hypothesis.trim() || null, changes }),
    onSuccess: (r) => {
      invalidate()
      notify(r.warnings.length ? r.warnings[0].detail : 'Variation added')
      onClose()
    },
  })
  return (
    <Dialog open title="Add a variation" description="Starts from the baseline. Change one thing to learn what it does; changing several is allowed but harder to read." onClose={onClose} busy={add.isPending} size="wide">
      <form onSubmit={(ev) => {
        ev.preventDefault()
        const err = validateParams(p.d)
        if (!label.trim()) err.label = 'Name the variation, e.g. “Finer by 2”.'
        setErrors(err)
        if (Object.values(err).some(Boolean) || changed.length === 0) return
        add.mutate()
      }} noValidate>
        {add.isError && <p className="form-banner" role="alert">{errorMessage(add.error)}</p>}
        <div className="form-grid">
          <Field label="Label" required error={errors.label}><input className="input" maxLength={100} value={label} onChange={(ev) => setLabel(ev.target.value)} /></Field>
          <Field label="Hypothesis"><input className="input" maxLength={5000} value={hypothesis} onChange={(ev) => setHypothesis(ev.target.value)} /></Field>
        </div>
        <ParametersForm d={p.d} set={p.set} errors={errors} server={add.error} />
        <p className={changed.length === 1 ? 'muted' : 'form-banner form-banner--warn'} aria-live="polite">
          {changed.length === 0 ? 'Nothing differs from the baseline yet.' : changed.length === 1 ? `Changes one variable: ${changed[0]}.` : `Changes ${changed.length} variables (${changed.join(', ')}) — a difference in the cup cannot be attributed to one of them.`}
        </p>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={add.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={changed.length === 0} pending={add.isPending}>Add variation</Button>
        </div>
      </form>
    </Dialog>
  )
}

function ConcludeDialog({ e, onClose }: { e: Experiment; onClose: () => void }) {
  const invalidate = useInvalidateBrewing()
  const [conclusion, setConclusion] = useState(e.conclusion ?? '')
  const [preferred, setPreferred] = useState('')
  const conclude = useMutation({
    mutationFn: () => experiments.conclude(e.id, { conclusion: conclusion.trim(), preferred_version_id: preferred ? Number(preferred) : null }),
    onSuccess: () => { invalidate(); onClose() },
  })
  return (
    <Dialog open title="Conclude experiment" description="Record what you learned. Choosing a preferred arm makes its recipe the coffee’s preferred recipe." onClose={onClose} busy={conclude.isPending}>
      <form onSubmit={(ev) => { ev.preventDefault(); if (conclusion.trim()) conclude.mutate() }}>
        {conclude.isError && <p className="form-banner" role="alert">{errorMessage(conclude.error)}</p>}
        <Field label="Conclusion" required hint="e.g. “Finer was sweeter in 3 of 3 brews; keeping it.”">
          <textarea className="textarea" rows={3} maxLength={5000} value={conclusion} onChange={(ev) => setConclusion(ev.target.value)} />
        </Field>
        <Field label="Preferred arm">
          <select className="select" value={preferred} onChange={(ev) => setPreferred(ev.target.value)}>
            <option value="">None — keep the current preferred recipe</option>
            {e.arms.map((a) => <option key={a.version.id} value={a.version.id}>{a.label}</option>)}
          </select>
        </Field>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={conclude.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!conclusion.trim()} pending={conclude.isPending}>Conclude</Button>
        </div>
      </form>
    </Dialog>
  )
}

function ArmPanel({ e, a }: { e: Experiment; a: Arm }) {
  const results = Object.entries(a.stats.objective_met).filter(([, n]) => n > 0)
  return (
    <section className={`panel arm${a.role === 'baseline' ? ' arm--baseline' : ''}`} aria-label={a.label}>
      <div className="panel__head">
        <h3>{a.label}{a.role === 'baseline' && <span className="muted"> · baseline</span>}{e.preferred_version_id === a.version.id && <span className="lab-flag"> Preferred</span>}</h3>
        {e.status === 'active' && <ButtonLink size="sm" variant="primary" to={`/lab/brew?coffee=${e.coffee_id}&version=${a.version.id}&experiment=${e.id}`}>Brew this arm</ButtonLink>}
      </div>
      <div className="panel__body">
        <p className="muted">
          <Link to={`/lab/recipes/${a.recipe_id}`} className="link">{a.recipe_name}</Link> v{a.version.version_number}
          {a.changed_variables.length > 0 && <> · changes <strong>{a.changed_variables.join(', ')}</strong></>}
        </p>
        {a.hypothesis && <p>{a.hypothesis}</p>}
        <p className="num">
          {plural(a.stats.brew_count, 'brew')} · {a.stats.reviewed_count} reviewed
          {a.stats.mean_enjoyment && <> · mean enjoyment <strong>{a.stats.mean_enjoyment}</strong>/10</>}
          {results.length > 0 && <> · {results.map(([k, n]) => `${RESULT_LABELS[k as keyof typeof RESULT_LABELS]} ×${n}`).join(', ')}</>}
        </p>
        <details>
          <summary className="link">Parameters</summary>
          <ParamRecord v={a.version} />
        </details>
        {a.sessions.length > 0 && <ul className="brew-list brew-list--compact">{a.sessions.map((s) => <SessionRow key={s.id} s={s} />)}</ul>}
      </div>
    </section>
  )
}

export function ExperimentPage() {
  const id = Number(useParams().experimentId)
  const navigate = useNavigate()
  const { notify } = useToast()
  const invalidate = useInvalidateBrewing()
  const valid = Number.isInteger(id) && id > 0
  const exp = useQuery({ queryKey: ['experiment', id], queryFn: () => experiments.get(id), enabled: valid })
  const [dialog, setDialog] = useState<'variant' | 'conclude' | null>(null)
  const [showIdeas, setShowIdeas] = useState(false)
  const ideas = useQuery({ queryKey: ['experiment', id, 'suggestions'], queryFn: () => experiments.suggestions(id), enabled: showIdeas })
  const reopen = useMutation({ mutationFn: () => experiments.reopen(id), onSuccess: () => invalidate(), onError: (e) => notify(errorMessage(e), 'error') })
  const remove = useMutation({
    mutationFn: () => experiments.remove(id),
    onSuccess: () => { invalidate(); navigate('/lab/experiments') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  if (!valid) return <EmptyState title="This experiment does not exist" action={<ButtonLink to="/lab/experiments">All experiments</ButtonLink>} />
  if (exp.isPending) return <LoadingRows rows={6} label="Loading experiment" />
  if (exp.isError) return <ErrorState error={exp.error} onRetry={() => void exp.refetch()} />
  const e = exp.data
  const sessionIds = e.arms.flatMap((a) => a.sessions.filter((s) => s.status === 'completed').map((s) => s.id)).slice(0, 6)
  return (
    <>
      <PageHeader
        eyebrow={<>Experiment · <Link to={`/coffees/${e.coffee_id}`} className="link">{e.coffee_name}</Link> · {e.status === 'active' ? 'Active' : `Concluded ${formatDate(e.concluded_at)}`}</>}
        title={e.title}
      >
        Objective: <strong>{objectiveLabel(e.objective, e.objective_text)}</strong>{e.hypothesis && <> · {e.hypothesis}</>}
      </PageHeader>
      <LabNav />
      <div className="lab-actions">
        {e.status === 'active' ? (
          <>
            <Button size="sm" variant="primary" onClick={() => setDialog('variant')}>Add a variation</Button>
            <Button size="sm" onClick={() => setShowIdeas(true)} disabled={showIdeas}>Suggest changes</Button>
            <Button size="sm" onClick={() => setDialog('conclude')}>Conclude…</Button>
          </>
        ) : (
          <Button size="sm" pending={reopen.isPending} onClick={() => reopen.mutate()}>Reopen</Button>
        )}
        {sessionIds.length >= 2 && <ButtonLink size="sm" to={`/lab/compare?brews=${sessionIds.join(',')}`}>Compare brews</ButtonLink>}
        {e.brew_count === 0 && <Button size="sm" variant="danger" pending={remove.isPending} onClick={() => remove.mutate()}>Delete</Button>}
      </div>
      {e.caution && <p className="form-banner form-banner--info">{e.caution}</p>}
      {e.conclusion && (
        <section className="panel"><div className="panel__head"><h2>Conclusion</h2></div><div className="panel__body"><p className="prose">{e.conclusion}</p></div></section>
      )}
      {showIdeas && (
        <section className="panel" aria-labelledby="ideas-h">
          <div className="panel__head"><h2 id="ideas-h">Changes worth trying</h2><span className="muted">Hypotheses, not promises</span></div>
          <div className="panel__body">
            {ideas.isPending ? <LoadingRows rows={2} /> : ideas.isError ? <ErrorState error={ideas.error} /> : ideas.data.suggestions.length === 0 ? (
              <p className="muted">No rule-based suggestion for this objective.</p>
            ) : (
              <ul className="reasons">
                {ideas.data.suggestions.map((s, i) => (
                  <li key={i}><BasisTag basis={s.basis} /> <strong>{s.direction} {VARIABLE_LABELS[s.variable] ?? s.variable.replace(/_/g, ' ')}</strong>
                    {' '}({Object.entries(s.change).map(([k, v]) => (k.endsWith('_mg') ? formatGrams(Number(v)) : k === 'water_temp_c' ? `${v} °C` : k.endsWith('_s') ? formatDuration(Number(v)) : String(v))).join(', ')}): {s.rationale}</li>
                ))}
              </ul>
            )}
          </div>
        </section>
      )}
      <h2 className="lab-heading">Arms</h2>
      <div className="arms">{e.arms.map((a) => <ArmPanel key={a.version.id} e={e} a={a} />)}</div>
      {dialog === 'variant' && <VariantDialog e={e} onClose={() => setDialog(null)} />}
      {dialog === 'conclude' && <ConcludeDialog e={e} onClose={() => setDialog(null)} />}
    </>
  )
}
