import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { lab, recipes, type Method, type Recipe, type RecipeInput, type Version } from '../../api/brewing'
import { errorMessage } from '../../api/client'
import { Button, ButtonLink } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { PageHeader, Pagination } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate, formatGrams, plural } from '../../lib/format'
import { fieldError } from '../../lib/hooks'
import { METHOD_LABELS, formatDuration } from './brewFormat'
import { LabNav } from './LabPage'
import { ParamRecord, ParametersForm, StepsList } from './parts'
import { EMPTY_PARAMS, draftFromVersion, paramsFromDraft, useInvalidateBrewing, useParamDraft, validateParams, type Errors, type ParamDraft, useCoffeeOptions } from './params'
import './brewing.css'

const PAGE = 30
const ORIGIN_LABELS = { original: 'Original', duplicate: 'Duplicate', variation: 'Experimental variation', recommendation: 'From a recommendation' }

// --- collection ----------------------------------------------------------------------

export function RecipesPage() {
  const [params, setParams] = useSearchParams()
  const offset = Math.max(0, Number(params.get('offset') ?? 0) || 0)
  const coffeeId = params.get('coffee') ? Number(params.get('coffee')) : undefined
  const query = {
    q: params.get('q') ?? undefined,
    method: (params.get('method') as Method | null) ?? undefined,
    coffee_id: coffeeId,
    include_general: params.get('general') !== '0',
    status: params.get('archived') === '1' ? ('all' as const) : ('active' as const),
    limit: PAGE,
    offset,
  }
  const list = useQuery({ queryKey: ['recipes', query], queryFn: () => recipes.list(query), placeholderData: keepPreviousData })
  const options = useCoffeeOptions()
  const [q, setQ] = useState(params.get('q') ?? '')
  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    if (!('offset' in changes)) next.delete('offset')
    setParams(next, { replace: true })
  }
  return (
    <>
      <PageHeader eyebrow="Brewing Lab" title="Recipes" actions={<ButtonLink to="/lab/recipes/new" variant="primary">New recipe</ButtonLink>}>
        Each edit becomes a new version; earlier versions and the brews made with them stay exactly as they were.
      </PageHeader>
      <LabNav />
      <section className="filters">
        <form className="toolbar" role="search" onSubmit={(e) => { e.preventDefault(); update({ q: q.trim() || null }) }}>
          <div className="field toolbar__grow">
            <label className="field__label" htmlFor="rq">Search recipes</label>
            <input id="rq" className="input" type="search" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => update({ q: q.trim() || null })} />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="rcoffee">Coffee</label>
            <select id="rcoffee" className="select" value={coffeeId ?? ''} onChange={(e) => update({ coffee: e.target.value || null })}>
              <option value="">Any</option>
              {options.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="rmethod">Method</label>
            <select id="rmethod" className="select" value={query.method ?? ''} onChange={(e) => update({ method: e.target.value || null })}>
              <option value="">Any</option>
              {Object.entries(METHOD_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
        </form>
        <div className="filters__toggles">
          {coffeeId && <label className="check"><input type="checkbox" checked={query.include_general} onChange={(e) => update({ general: e.target.checked ? null : '0' })} /> Include recipes for any coffee</label>}
          <label className="check"><input type="checkbox" checked={params.get('archived') === '1'} onChange={(e) => update({ archived: e.target.checked ? '1' : null })} /> Include archived</label>
        </div>
      </section>
      {list.isPending ? (
        <LoadingRows rows={5} label="Loading recipes" />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <EmptyState title={params.toString() ? 'No recipes match' : 'No recipes yet'} action={<ButtonLink to="/lab/recipes/new" variant="primary">Write a recipe</ButtonLink>}>
          Or let the Lab <Link to="/lab/recommend" className="link">suggest a starting recipe</Link> for one of your coffees.
        </EmptyState>
      ) : (
        <>
          <div className="table-scroll">
            <table className="table lab-table">
              <thead>
                <tr><th scope="col">Recipe</th><th scope="col">Coffee</th><th scope="col">Method</th><th scope="col" className="num">Dose</th><th scope="col" className="num">Ratio</th><th scope="col" className="num">Version</th><th scope="col" className="num">Brews</th><th scope="col" className="num">Best</th></tr>
              </thead>
              <tbody>
                {list.data.items.map((r) => (
                  <tr key={r.id} className={r.is_archived ? 'is-archived' : undefined}>
                    <td>
                      <Link to={`/lab/recipes/${r.id}`} className="link-plain"><strong>{r.name}</strong></Link>
                      {r.is_preferred && <span className="lab-flag"> Preferred</span>}
                      {r.origin === 'variation' && <span className="muted"> · variation of {r.parent?.name}</span>}
                      {r.is_archived && <span className="muted"> · archived</span>}
                    </td>
                    <td>{r.coffee_name ?? <span className="muted">Any coffee</span>}</td>
                    <td>{METHOD_LABELS[r.method]}</td>
                    <td className="num">{formatGrams(r.dose_mg)}</td>
                    <td className="num">{r.ratio}</td>
                    <td className="num">v{r.current_version_number}</td>
                    <td className="num">{r.session_count}</td>
                    <td className="num">{r.best_enjoyment ? `${r.best_enjoyment}/10` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination total={list.data.total} limit={PAGE} offset={offset} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </>
      )}
    </>
  )
}

// --- create / new version --------------------------------------------------------------

export interface RecipePrefill {
  name?: string
  coffee_id?: number | null
  method?: Method
  description?: string
  draft?: ParamDraft
  from_recommendation?: boolean
}

export function RecipeFormPage() {
  const { recipeId } = useParams()
  const editingId = recipeId ? Number(recipeId) : null
  const existing = useQuery({ queryKey: ['recipe', editingId], queryFn: () => recipes.get(editingId!), enabled: editingId !== null && Number.isInteger(editingId) && editingId > 0 })
  if (editingId !== null) {
    if (!(Number.isInteger(editingId) && editingId > 0)) return <EmptyState title="This recipe does not exist" action={<ButtonLink to="/lab/recipes">All recipes</ButtonLink>} />
    if (existing.isPending) return <LoadingRows rows={6} label="Loading recipe" />
    if (existing.isError) return <ErrorState error={existing.error} onRetry={() => void existing.refetch()} />
    return <RecipeForm key={existing.data.id} recipe={existing.data} />
  }
  return <RecipeForm recipe={null} />
}

function RecipeForm({ recipe }: { recipe: Recipe | null }) {
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const prefill = (location.state as { prefill?: RecipePrefill } | null)?.prefill
  const invalidate = useInvalidateBrewing()
  const { notify } = useToast()
  const options = useCoffeeOptions()
  const params0 = useParamDraft(recipe ? draftFromVersion(recipe.current_version) : (prefill?.draft ?? EMPTY_PARAMS))
  const [name, setName] = useState(recipe?.name ?? prefill?.name ?? '')
  const [method, setMethod] = useState<Method>(recipe?.method ?? prefill?.method ?? 'pour_over')
  const [coffeeId, setCoffeeId] = useState<string>(String(recipe?.coffee_id ?? prefill?.coffee_id ?? params.get('coffee') ?? ''))
  const [description, setDescription] = useState(recipe?.description ?? prefill?.description ?? '')
  const [changeNote, setChangeNote] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const save = useMutation({
    mutationFn: async () => {
      const p = paramsFromDraft(params0.d)
      if (recipe) return recipes.addVersion(recipe.id, { ...p, change_note: changeNote.trim() || null })
      const input: RecipeInput = {
        ...p, name: name.trim(), method, coffee_id: coffeeId ? Number(coffeeId) : null,
        description: description.trim() || null, from_recommendation: prefill?.from_recommendation ?? false,
      }
      return recipes.create(input)
    },
    onSuccess: (r) => {
      invalidate()
      notify(recipe ? `Saved as version ${r.current_version.version_number}` : 'Recipe saved')
      navigate(`/lab/recipes/${r.id}`)
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    const e = validateParams(params0.d)
    if (!recipe && !name.trim()) e.name = 'Give the recipe a name.'
    setErrors(e)
    if (Object.values(e).some(Boolean)) return
    save.mutate()
  }

  return (
    <>
      <PageHeader eyebrow={recipe ? `${recipe.name} · new version` : 'Brewing Lab'} title={recipe ? `Version ${recipe.current_version.version_number + 1}` : 'New recipe'}>
        {recipe
          ? `Starts from version ${recipe.current_version.version_number}. Saving creates a new version; brews made with earlier versions keep their values.`
          : 'Parameters are exact: grams with up to three decimals, whole degrees, and m:ss times.'}
      </PageHeader>
      <form className="lab-form" onSubmit={submit} noValidate>
        {save.isError && <p className="form-banner" role="alert">{errorMessage(save.error)}</p>}
        {!recipe ? (
          <section className="form-section">
            <div className="form-grid">
              <Field label="Name" required error={errors.name ?? fieldError(save.error, 'name')}>
                <input className="input" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
              </Field>
              <Field label="Method" required hint="Fixed once saved; another method is another recipe.">
                <select className="select" value={method} onChange={(e) => setMethod(e.target.value as Method)}>
                  {Object.entries(METHOD_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              </Field>
              <Field label="Coffee" hint="Leave as “Any coffee” for a reusable recipe." error={fieldError(save.error, 'coffee_id')}>
                <select className="select" value={coffeeId} onChange={(e) => setCoffeeId(e.target.value)}>
                  <option value="">Any coffee</option>
                  {options.data?.items.filter((c) => !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </Field>
              <Field label="Description" className="span-all">
                <textarea className="textarea" rows={2} maxLength={5000} value={description} onChange={(e) => setDescription(e.target.value)} />
              </Field>
            </div>
          </section>
        ) : (
          <Field label="What changed" hint="A short note shown in the version history, e.g. “one click finer”.">
            <input className="input" maxLength={5000} value={changeNote} onChange={(e) => setChangeNote(e.target.value)} />
          </Field>
        )}
        <section className="form-section">
          <div className="form-section__head"><h2>Parameters</h2></div>
          <ParametersForm d={params0.d} set={params0.set} errors={errors} server={save.error} />
        </section>
        <div className="form-actions">
          <ButtonLink to={recipe ? `/lab/recipes/${recipe.id}` : '/lab/recipes'} variant="quiet">Cancel</ButtonLink>
          <Button type="submit" variant="primary" pending={save.isPending}>{recipe ? 'Save new version' : 'Save recipe'}</Button>
        </div>
      </form>
    </>
  )
}

// --- detail ----------------------------------------------------------------------------

function DuplicateDialog({ recipe, version, onClose }: { recipe: Recipe; version: Version; onClose: () => void }) {
  const navigate = useNavigate()
  const invalidate = useInvalidateBrewing()
  const options = useCoffeeOptions()
  const [name, setName] = useState(`${recipe.name} (copy)`)
  const [coffeeId, setCoffeeId] = useState(String(recipe.coffee_id ?? ''))
  const dup = useMutation({
    mutationFn: () => recipes.duplicate(recipe.id, { name: name.trim(), coffee_id: coffeeId ? Number(coffeeId) : null, version_id: version.id }),
    onSuccess: (r) => { invalidate(); navigate(`/lab/recipes/${r.id}`) },
  })
  return (
    <Dialog open title="Duplicate recipe" description={`Copies version ${version.version_number} into a new, independent recipe.`} onClose={onClose} busy={dup.isPending}>
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) dup.mutate() }}>
        {dup.isError && <p className="form-banner" role="alert">{errorMessage(dup.error)}</p>}
        <div className="form-grid">
          <Field label="Name" required error={!name.trim() ? 'Give the copy a name.' : undefined}>
            <input className="input" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Coffee">
            <select className="select" value={coffeeId} onChange={(e) => setCoffeeId(e.target.value)}>
              <option value="">Any coffee</option>
              {options.data?.items.filter((c) => !c.is_archived).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </Field>
        </div>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={dup.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" pending={dup.isPending}>Duplicate</Button>
        </div>
      </form>
    </Dialog>
  )
}

function PreferDialog({ recipe, onClose }: { recipe: Recipe; onClose: () => void }) {
  const invalidate = useInvalidateBrewing()
  const { notify } = useToast()
  const options = useCoffeeOptions()
  const [coffeeId, setCoffeeId] = useState(String(recipe.coffee_id ?? ''))
  const [pin, setPin] = useState(false)
  const prefer = useMutation({
    mutationFn: () => lab.setPreferred(Number(coffeeId), recipe.id, pin ? recipe.current_version.id : null),
    onSuccess: () => { invalidate(); notify('Preferred recipe saved'); onClose() },
  })
  return (
    <Dialog open title="Make preferred" description="The preferred recipe is shown on the coffee page and used first by recommendations." onClose={onClose} busy={prefer.isPending}>
      <form onSubmit={(e) => { e.preventDefault(); if (coffeeId) prefer.mutate() }}>
        {prefer.isError && <p className="form-banner" role="alert">{errorMessage(prefer.error)}</p>}
        <Field label="For coffee" required>
          <select className="select" value={coffeeId} disabled={recipe.coffee_id !== null} onChange={(e) => setCoffeeId(e.target.value)}>
            <option value="">Choose…</option>
            {options.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <label className="check"><input type="checkbox" checked={pin} onChange={(e) => setPin(e.target.checked)} /> Pin version {recipe.current_version.version_number} (otherwise the latest version is used)</label>
        <div className="dialog__actions">
          <Button variant="quiet" onClick={onClose} disabled={prefer.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!coffeeId} pending={prefer.isPending}>Make preferred</Button>
        </div>
      </form>
    </Dialog>
  )
}

export function RecipeDetailPage() {
  const id = Number(useParams().recipeId)
  const navigate = useNavigate()
  const { notify } = useToast()
  const invalidate = useInvalidateBrewing()
  const valid = Number.isInteger(id) && id > 0
  const recipe = useQuery({ queryKey: ['recipe', id], queryFn: () => recipes.get(id), enabled: valid })
  const versions = useQuery({ queryKey: ['versions', id], queryFn: () => recipes.versions(id), enabled: valid })
  const [dialog, setDialog] = useState<'duplicate' | 'prefer' | null>(null)
  const [selected, setSelected] = useState<number[]>([])
  const archive = useMutation({
    mutationFn: (r: Recipe) => (r.is_archived ? recipes.restore(r.id) : recipes.archive(r.id)),
    onSuccess: () => invalidate(),
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: () => recipes.remove(id),
    onSuccess: () => { invalidate(); notify('Recipe deleted'); navigate('/lab/recipes') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })

  if (!valid) return <EmptyState title="This recipe does not exist" action={<ButtonLink to="/lab/recipes">All recipes</ButtonLink>} />
  if (recipe.isPending) return <LoadingRows rows={6} label="Loading recipe" />
  if (recipe.isError) return <ErrorState error={recipe.error} onRetry={() => void recipe.refetch()} />
  const r = recipe.data
  const v = r.current_version
  const brewLink = (versionId: number) => `/lab/brew?version=${versionId}${r.coffee_id ? `&coffee=${r.coffee_id}` : ''}`

  return (
    <>
      <PageHeader
        eyebrow={<>{METHOD_LABELS[r.method]} · {r.coffee_id ? <Link to={`/coffees/${r.coffee_id}`} className="link">{r.coffee_name}</Link> : 'Any coffee'}</>}
        title={r.name}
        actions={!r.is_archived && <ButtonLink to={brewLink(v.id)} variant="primary">Brew this</ButtonLink>}
      >
        {ORIGIN_LABELS[r.origin]}
        {r.parent && <> of <Link to={`/lab/recipes/${r.parent.id}`} className="link">{r.parent.name}</Link></>}
        {' · '}{plural(r.version_count, 'version')} · {plural(r.session_count, 'completed brew')}
        {r.is_preferred && <> · <strong>Preferred</strong></>}
        {r.is_archived && <> · Archived</>}
      </PageHeader>
      <div className="lab-actions">
        {!r.is_archived && <ButtonLink to={`/lab/recipes/${r.id}/version`} size="sm">Edit as new version</ButtonLink>}
        <Button size="sm" onClick={() => setDialog('duplicate')}>Duplicate</Button>
        <Button size="sm" onClick={() => setDialog('prefer')}>Make preferred…</Button>
        {r.coffee_id && !r.is_archived && <ButtonLink size="sm" to={`/lab/experiments/new?baseline=${v.id}&coffee=${r.coffee_id}`}>Start an experiment</ButtonLink>}
        <Button size="sm" variant="quiet" pending={archive.isPending} onClick={() => archive.mutate(r)}>{r.is_archived ? 'Restore' : 'Archive'}</Button>
        {r.session_count === 0 && <Button size="sm" variant="danger" pending={remove.isPending} onClick={() => remove.mutate()}>Delete</Button>}
      </div>
      {r.description && <p className="prose lab-description">{r.description}</p>}
      <section className="panel" aria-labelledby="cur-h">
        <div className="panel__head"><h2 id="cur-h">Version {v.version_number}</h2><span className="muted">{formatDate(v.created_at)}{v.change_note ? ` · ${v.change_note}` : ''}</span></div>
        <div className="panel__body">
          <ParamRecord v={v} />
          {v.notes && <p className="prose">{v.notes}</p>}
          <h3 className="label lab-sub">Steps</h3>
          <StepsList steps={v.steps} />
        </div>
      </section>
      <section className="panel" aria-labelledby="hist-h">
        <div className="panel__head">
          <h2 id="hist-h">Version history</h2>
          {selected.length >= 2 && <ButtonLink size="sm" to={`/lab/compare?versions=${selected.join(',')}`}>Compare {selected.length} versions</ButtonLink>}
        </div>
        {versions.isPending ? <LoadingRows rows={2} /> : versions.isError ? <ErrorState error={versions.error} onRetry={() => void versions.refetch()} /> : (
          <div className="table-scroll">
            <table className="table lab-table">
              <thead><tr><th scope="col"><span className="visually-hidden">Select</span></th><th scope="col">Version</th><th scope="col" className="num">Dose</th><th scope="col" className="num">Water</th><th scope="col" className="num">Ratio</th><th scope="col" className="num">Temp</th><th scope="col">Grind</th><th scope="col" className="num">Time</th><th scope="col" className="num">Brews</th><th scope="col">Change</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr></thead>
              <tbody>
                {versions.data.map((x) => (
                  <tr key={x.id}>
                    <td>
                      <label className="check">
                        <input type="checkbox" checked={selected.includes(x.id)} disabled={!selected.includes(x.id) && selected.length >= 6}
                          onChange={(e) => setSelected((s) => (e.target.checked ? [...s, x.id] : s.filter((y) => y !== x.id)))} />
                        <span className="visually-hidden">Select version {x.version_number}</span>
                      </label>
                    </td>
                    <td className="num">v{x.version_number} <span className="muted">· {formatDate(x.created_at, { year: false })}</span></td>
                    <td className="num">{formatGrams(x.dose_mg)}</td>
                    <td className="num">{formatGrams(x.water_mg)}</td>
                    <td className="num">{x.ratio}</td>
                    <td className="num">{x.water_temp_c === null ? '—' : `${x.water_temp_c} °C`}</td>
                    <td>{x.grind_setting ?? '—'}</td>
                    <td className="num">{formatDuration(x.target_time_s)}</td>
                    <td className="num">{x.session_count}</td>
                    <td>{x.change_note ?? <span className="muted">—</span>}</td>
                    <td>{!r.is_archived && <Link to={brewLink(x.id)} className="link">Brew v{x.version_number}</Link>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {dialog === 'duplicate' && <DuplicateDialog recipe={r} version={v} onClose={() => setDialog(null)} />}
      {dialog === 'prefer' && <PreferDialog recipe={r} onClose={() => setDialog(null)} />}
    </>
  )
}
