import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { lab } from '../../api/brewing'
import { errorMessage } from '../../api/client'
import type { Coffee } from '../../api/types'
import { Button, ButtonLink } from '../../components/Button'
import { ErrorState, LoadingRows } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatGrams, plural } from '../../lib/format'
import { METHOD_LABELS, formatDuration, objectiveLabel } from './brewFormat'
import { useInvalidateBrewing } from './params'
import { SessionRow } from './parts'
import './brewing.css'

/** The Brewing Lab as seen from one coffee: preferred recipe, recipes, brews, experiments. */
export function CoffeeBrewingSection({ coffee }: { coffee: Coffee }) {
  const data = useQuery({ queryKey: ['coffee-brewing', coffee.id], queryFn: () => lab.coffee(coffee.id) })
  const invalidate = useInvalidateBrewing()
  const { notify } = useToast()
  const clear = useMutation({
    mutationFn: () => lab.clearPreferred(coffee.id),
    onSuccess: () => { invalidate(); notify('Preferred recipe cleared') },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const canBrew = !coffee.is_archived && coffee.remaining_weight_mg > 0
  return (
    <section className="record-block" aria-labelledby="brew-h">
      <div className="record-block__head">
        <h2 id="brew-h">Brewing</h2>
        <span className="coffee-brew__actions">
          {canBrew && <ButtonLink size="sm" variant="primary" to={`/lab/brew?coffee=${coffee.id}${data.data?.preferred ? `&version=${data.data.preferred.version.id}` : ''}`}>Brew this coffee</ButtonLink>}
          <ButtonLink size="sm" to={`/lab/recommend?coffee=${coffee.id}`}>Suggest a recipe</ButtonLink>
        </span>
      </div>
      {data.isPending ? <LoadingRows rows={3} label="Loading brewing records" /> : data.isError ? (
        <ErrorState error={data.error} onRetry={() => void data.refetch()} title="Could not load brewing records" />
      ) : (
        <>
          {!canBrew && !coffee.is_archived && <p className="muted">No coffee on hand — register a bag to brew it.</p>}
          {data.data.preferred ? (
            <div className="planned-preview">
              <p>
                <span className="label">Preferred recipe</span>{' '}
                <Link to={`/lab/recipes/${data.data.preferred.recipe_id}`} className="link"><strong>{data.data.preferred.recipe_name}</strong></Link>
                <span className="num"> v{data.data.preferred.version.version_number}{data.data.preferred.recipe_version_id !== null ? ' (pinned)' : ''} · {formatGrams(data.data.preferred.version.dose_mg)} · {data.data.preferred.version.ratio}
                  {data.data.preferred.version.water_temp_c !== null && ` · ${data.data.preferred.version.water_temp_c} °C`} · {formatDuration(data.data.preferred.version.target_time_s)}</span>
                {' '}<Button size="sm" variant="quiet" pending={clear.isPending} onClick={() => clear.mutate()}>Clear</Button>
              </p>
            </div>
          ) : (
            <p className="muted">No preferred recipe. Mark one from a recipe page or by concluding an experiment.</p>
          )}
          {data.data.recipes.length > 0 && (
            <>
              <h3 className="label lab-sub">Recipes</h3>
              <ul className="lab-list">
                {data.data.recipes.map((r) => (
                  <li key={r.id}>
                    <Link to={`/lab/recipes/${r.id}`} className="link-plain"><strong>{r.name}</strong></Link>
                    <span className="muted num">{METHOD_LABELS[r.method]} · v{r.current_version_number} · {formatGrams(r.dose_mg)} · {r.ratio}{r.coffee_id === null ? ' · any coffee' : ''}{r.best_enjoyment ? ` · best ${r.best_enjoyment}/10` : ''}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {data.data.experiments.length > 0 && (
            <>
              <h3 className="label lab-sub">Experiments</h3>
              <ul className="lab-list">
                {data.data.experiments.map((e) => (
                  <li key={e.id}>
                    <Link to={`/lab/experiments/${e.id}`} className="link-plain"><strong>{e.title}</strong></Link>
                    <span className="muted">{objectiveLabel(e.objective, e.objective_text)} · {e.status === 'active' ? 'active' : 'concluded'} · {plural(e.brew_count, 'brew')}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3 className="label lab-sub">Recent brews <span className="muted num">({data.data.session_count} total)</span></h3>
          {data.data.recent_sessions.length === 0 ? <p className="muted">Not brewed yet.</p> : (
            <>
              <ul className="brew-list">{data.data.recent_sessions.map((s) => <SessionRow key={s.id} s={s} />)}</ul>
              <p><Link to={`/lab/brews?coffee=${coffee.id}`} className="link">All brews of this coffee</Link></p>
            </>
          )}
        </>
      )}
    </section>
  )
}
