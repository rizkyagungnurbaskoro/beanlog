// Small insight strips shown inside other screens. They read the same Intelligence API as the
// Intelligence pages (no second calculation) and link back to the full view.
import { Link } from 'react-router'
import { intelligence } from '../../api/intelligence'
import { ErrorState } from '../../components/States'
import { formatGrams, plural } from '../../lib/format'
import { useIntel } from './intelState'
import { Basis } from './parts'
import './intelligence.css'

function Strip({ title, children, more }: { title: string; children: React.ReactNode; more?: { to: string; label: string } }) {
  const id = `ix-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
  return (
    <section className="ix-context" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
      {more && <p className="ix-context__more"><Link className="link" to={more.to}>{more.label}</Link></p>}
    </section>
  )
}

function Failed({ error, retry }: { error: unknown; retry: () => void }) {
  return <ErrorState error={error} onRetry={retry} title="Could not load insights" />
}

export function CoffeeIntelCard({ coffeeId }: { coffeeId: number }) {
  const q = useIntel(['coffee', coffeeId], () => intelligence.coffee(coffeeId))
  if (q.isPending) return null
  if (q.isError) return <Failed error={q.error} retry={() => void q.refetch()} />
  const d = q.data
  const a = d.assessments
  const lines: string[] = []
  if (a && a.score !== null) lines.push(`Your assessments average ${a.score} / 10 (${a.brews} brew, ${a.tastings} tasting, ${a.cupping} cupping). Each kind counts once.`)
  else lines.push('No brew review or tasting with an enjoyment rating yet.')
  if (d.catalogue_rating !== null) lines.push(`Catalogue rating: ${d.catalogue_rating} / 10 (kept separate).`)
  lines.push(`${plural(d.brews.completed, 'completed brew')}, ${d.brews.reviewed} reviewed. ${formatGrams(d.consumed_mg)} consumed in total.`)
  for (const c of d.bean_cost_per_brew) lines.push(`Bean cost about ${c.average.display} ${c.average.currency} per brew over ${plural(c.brews, 'priced brew')}.`)
  if (d.stock.remaining_mg > 0) {
    const dep = d.stock.depletion
    lines.push(`${formatGrams(d.stock.remaining_mg)} in stock${dep?.status === 'estimated' ? `, lasting about ${dep.days_early}–${dep.days_late} days at your recent pace` : ''}.`)
  }
  if (d.recipe) lines.push(`Recipe: ${d.recipe.label} (${d.recipe.source === 'preferred' ? 'preferred' : 'best reviewed'}).`)
  return (
    <Strip title="Your history with this coffee" more={{ to: '/intelligence/taste', label: 'See your Taste DNA' }}>
      <ul>{lines.map((l) => <li key={l}>{l}</li>)}</ul>
      {d.brew_next && <p><Basis kind={d.brew_next.kind} /> Scores {d.brew_next.score} / 100 among your stocked coffees for brewing next. <Link className="link" to={d.brew_next.action.href}>{d.brew_next.action.label}</Link></p>}
      {d.wishlist_match && <p><Basis kind="evidence" /> {d.wishlist_match.text}</p>}
      <p className="ix-card__meta">{d.basis}</p>
    </Strip>
  )
}

export function NextBrewStrip() {
  const q = useIntel(['recommendations'], () => intelligence.recommendations())
  if (q.isPending) return null
  if (q.isError) return <Failed error={q.error} retry={() => void q.refetch()} />
  const items = q.data.brew_next.items.slice(0, 3)
  const idea = q.data.experiments[0]
  if (items.length === 0 && !idea) return null
  return (
    <Strip title="Suggested next" more={{ to: '/intelligence/recommendations', label: 'All recommendations and how they are scored' }}>
      {items.length > 0 && <ul>{items.map((i) => <li key={i.coffee.coffee_id}><Link className="link" to={i.action.href}>{i.coffee.name}</Link> <Basis kind={i.kind} /> — {i.score} / 100{i.resting ? ', still resting' : ''}</li>)}</ul>}
      {idea && <p><Basis kind="hypothesis" /> {idea.coffee.name}: {idea.text} <Link className="link" to={idea.action.href}>{idea.action.label}</Link></p>}
    </Strip>
  )
}

export function StockStrip() {
  const q = useIntel(['inventory', {}], () => intelligence.inventory())
  if (q.isPending) return null
  if (q.isError) return <Failed error={q.error} retry={() => void q.refetch()} />
  const d = q.data
  const est = d.depletion.filter((x) => x.status === 'estimated').slice(0, 3)
  if (d.low_stock.length === 0 && est.length === 0 && d.unused.length === 0 && d.repurchase.length === 0) return null
  return (
    <Strip title="Stock insights" more={{ to: '/intelligence/inventory', label: 'Open inventory intelligence' }}>
      <ul>
        {d.low_stock.slice(0, 3).map((b) => <li key={b.bag_id}><Link className="link" to={`/bags/${b.bag_id}`}>{b.coffee}</Link> is running low: {formatGrams(b.remaining_mg)} left.</li>)}
        {est.map((x) => <li key={x.coffee_id}>{x.coffee} should last about {x.days_early}–{x.days_late} days (an estimate from recent use).</li>)}
        {d.unused.slice(0, 2).map((u) => <li key={u.coffee_id}>{u.coffee} has not been used for {u.days_idle ?? 'many'} days.</li>)}
        {d.repurchase.slice(0, 2).map((r) => <li key={r.coffee_id}>Consider buying {r.coffee} again. {r.reasons[0]}</li>)}
      </ul>
    </Strip>
  )
}

export function WishlistStrip() {
  const q = useIntel(['recommendations'], () => intelligence.recommendations())
  if (q.isPending) return null
  if (q.isError) return <Failed error={q.error} retry={() => void q.refetch()} />
  const w = q.data.wishlist
  if (w.wishlisted === 0) return null
  return (
    <Strip title="Matches with what you enjoy" more={{ to: '/intelligence/taste', label: 'See the preferences these come from' }}>
      {w.items.length === 0
        ? <p>None of your wishlisted coffees matches a recorded preference yet. Preferences need at least two rated coffees sharing an attribute.</p>
        : <ul>{w.items.map((i) => <li key={i.coffee.coffee_id}><Link className="link" to={`/coffees/${i.coffee.coffee_id}`}>{i.coffee.name}</Link> <Basis kind="evidence" /> {i.text}</li>)}</ul>}
    </Strip>
  )
}

export function TasteStrip() {
  const q = useIntel(['taste', {}], () => intelligence.tasteDna())
  if (q.isPending) return null
  if (q.isError) return <Failed error={q.error} retry={() => void q.refetch()} />
  const d = q.data
  if (d.sample.assessments === 0) return null
  const freq = d.descriptors.frequent.slice(0, 4).map((x) => x.label)
  const loved = d.descriptors.enjoyed.slice(0, 3).map((x) => x.label)
  return (
    <Strip title="What your journal shows" more={{ to: '/intelligence/taste', label: 'Open Taste DNA' }}>
      <ul>
        <li>{plural(d.sample.assessments, 'assessment')} across {plural(d.sample.coffees, 'coffee')}; {d.sample.coffees_scored} with a rating.</li>
        {freq.length > 0 && <li>Most often noted: {freq.join(', ')}.</li>}
        <li>{loved.length > 0 ? `Noted when you loved it: ${loved.join(', ')}.` : 'Not enough rated assessments to say which flavours go with high enjoyment.'}</li>
      </ul>
    </Strip>
  )
}
