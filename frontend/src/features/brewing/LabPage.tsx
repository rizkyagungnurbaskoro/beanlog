import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { lab } from '../../api/brewing'
import { ButtonLink } from '../../components/Button'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { formatGrams, plural } from '../../lib/format'
import { METHOD_LABELS, objectiveLabel } from './brewFormat'
import { SessionRow } from './parts'
import './brewing.css'
import { NextBrewStrip } from '../intelligence/Contextual'

export function LabNav() {
  return (
    <nav className="lab-nav" aria-label="Brewing Lab">
      <Link to="/lab" className="link-plain">Lab</Link>
      <Link to="/lab/brews" className="link-plain">History</Link>
      <Link to="/lab/recipes" className="link-plain">Recipes</Link>
      <Link to="/lab/experiments" className="link-plain">Experiments</Link>
      <Link to="/lab/recommend" className="link-plain">Recommend</Link>
      <Link to="/lab/equipment" className="link-plain">Equipment</Link>
      <Link to="/lab/mobile" className="link-plain">Mobile &amp; import</Link>
    </nav>
  )
}

export function LabPage() {
  const overview = useQuery({ queryKey: ['lab', 'overview'], queryFn: lab.overview })
  return (
    <>
      <PageHeader
        eyebrow="Brewing Lab"
        title="Bench"
        actions={<ButtonLink to="/lab/brew" variant="primary">Start a brew</ButtonLink>}
      >
        Recipes with version history, brews that deduct exactly what you used, and small experiments toward the cup you want.
      </PageHeader>
      <LabNav />
      <NextBrewStrip />
      {overview.isPending ? (
        <LoadingRows rows={6} label="Loading the lab" />
      ) : overview.isError ? (
        <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />
      ) : (
        <div className="lab-grid">
          <section className="panel lab-grid__wide" aria-labelledby="recent-h">
            <div className="panel__head">
              <h2 id="recent-h">Recent brews</h2>
              <span className="muted num">
                {plural(overview.data.session_count, 'brew')} · {overview.data.reviewed_count} reviewed
              </span>
            </div>
            <div className="panel__body">
              {overview.data.drafts.length > 0 && (
                <>
                  <h3 className="label">Unfinished drafts</h3>
                  <ul className="brew-list">{overview.data.drafts.map((s) => <SessionRow key={s.id} s={s} />)}</ul>
                </>
              )}
              {overview.data.recent_sessions.length === 0 ? (
                <EmptyState title="No brews yet" action={<ButtonLink to="/lab/brew" variant="primary">Brew something</ButtonLink>}>
                  Pick a coffee and a bag, follow a recipe or brew freely, and BeanLog deducts the dose from that bag.
                </EmptyState>
              ) : (
                <>
                  <ul className="brew-list">{overview.data.recent_sessions.map((s) => <SessionRow key={s.id} s={s} />)}</ul>
                  <p><Link to="/lab/brews" className="link">All brews and comparisons</Link></p>
                </>
              )}
            </div>
          </section>

          <section className="panel" aria-labelledby="exp-h">
            <div className="panel__head"><h2 id="exp-h">Active experiments</h2><Link to="/lab/experiments" className="link">All</Link></div>
            <div className="panel__body">
              {overview.data.active_experiments.length === 0 ? (
                <p className="muted">None running. Start one from a recipe you brew often, aiming at one flavour objective.</p>
              ) : (
                <ul className="lab-list">
                  {overview.data.active_experiments.map((e) => (
                    <li key={e.id}>
                      <Link to={`/lab/experiments/${e.id}`} className="link-plain"><strong>{e.title}</strong></Link>
                      <span className="muted">{e.coffee_name} · {objectiveLabel(e.objective, e.objective_text)} · {plural(e.arm_count, 'arm')}, {plural(e.brew_count, 'brew')}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="panel" aria-labelledby="pref-h">
            <div className="panel__head"><h2 id="pref-h">Preferred recipes</h2></div>
            <div className="panel__body">
              {overview.data.preferred.length === 0 ? (
                <p className="muted">Mark a recipe as preferred for a coffee to find it here and in recommendations.</p>
              ) : (
                <ul className="lab-list">
                  {overview.data.preferred.map((p) => (
                    <li key={p.coffee_id}>
                      <Link to={`/lab/recipes/${p.recipe_id}`} className="link-plain"><strong>{p.recipe_name}</strong></Link>
                      <span className="muted num">
                        v{p.version.version_number} · {formatGrams(p.version.dose_mg)} · {p.version.ratio}
                        {' · '}<Link to={`/coffees/${p.coffee_id}`} className="link">coffee</Link>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="panel" aria-labelledby="rec-h">
            <div className="panel__head"><h2 id="rec-h">Recipes</h2><Link to="/lab/recipes" className="link">All</Link></div>
            <div className="panel__body">
              {overview.data.recipes.length === 0 ? (
                <p className="muted">No recipes yet. <Link to="/lab/recipes/new" className="link">Write one</Link> or <Link to="/lab/recommend" className="link">get a starting recipe</Link>.</p>
              ) : (
                <ul className="lab-list">
                  {overview.data.recipes.map((r) => (
                    <li key={r.id}>
                      <Link to={`/lab/recipes/${r.id}`} className="link-plain"><strong>{r.name}</strong></Link>
                      <span className="muted num">{METHOD_LABELS[r.method]} · v{r.current_version_number} · {formatGrams(r.dose_mg)} · {r.ratio}{r.coffee_name ? ` · ${r.coffee_name}` : ' · any coffee'}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="panel" aria-labelledby="tools-h">
            <div className="panel__head"><h2 id="tools-h">Equipment and help</h2></div>
            <div className="panel__body lab-tools">
              <p className="muted num">{plural(overview.data.equipment_count, 'item')} of equipment registered.</p>
              <ButtonLink to="/lab/equipment" size="sm">Manage equipment</ButtonLink>
              <ButtonLink to="/lab/recommend" size="sm">Recommend a starting recipe</ButtonLink>
            </div>
          </section>
        </div>
      )}
    </>
  )
}
