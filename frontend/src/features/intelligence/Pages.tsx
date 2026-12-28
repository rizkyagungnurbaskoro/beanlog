import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { intelligence, type BagRow, type DnaRow, type Money, type Recommendations, type SpendRow } from '../../api/intelligence'
import { PageHeader } from '../../components/Layout'
import { ErrorState, LoadingRows, StaleNotice } from '../../components/States'
import { formatDate, formatGrams, plural } from '../../lib/format'
import {
  ActionLink, BarList, Basis, Evidence, Figures, InsightList, IntelNav, Loaded, NoRecords, PeriodNote,
  RangeFilter, Sample, Section, Sparse, TrendChart,
} from './parts'
import { mean1, monthLabel, useIntel, useRange } from './intelState'
import { RoastScores } from './RoastChart'
import { roastScores, scoredCoffeesQuery } from './roastScores'
import './intelligence.css'

const kg = (mg: number) => (mg >= 1_000_000 ? `${(mg / 1_000_000).toFixed(2).replace(/\.?0+$/, '')} kg` : formatGrams(mg))
const METHOD: Record<string, string> = { pour_over: 'Pour over', immersion: 'Immersion', aeropress: 'AeroPress', espresso: 'Espresso', cold_brew: 'Cold brew', other: 'Other' }
const KIND: Record<string, string> = { brew: 'Brew reviews', tasting: 'Tastings', cupping: 'Cupping samples' }
const OBJECTIVE: Record<string, string> = { less_bitterness: 'less bitterness', less_astringency: 'less astringency', sweetness: 'more sweetness', clarity: 'more clarity' }
const money = (m: Money) => `${m.display} ${m.currency}`

function Shell({ title, lede, children, range }: { title: string; lede: string; children: React.ReactNode; range?: ReturnType<typeof useRange> }) {
  return (
    <>
      <PageHeader title={title} actions={<IntelNav />}>{lede}</PageHeader>
      <div className="ix-page">
        {range && <RangeFilter state={range} />}
        {children}
      </div>
    </>
  )
}

// --- Overview ---------------------------------------------------------------------------

export function IntelOverviewPage() {
  const r = useRange()
  const q = useIntel(['overview', r.range], () => intelligence.overview(r.range))
  const coffees = useQuery(scoredCoffeesQuery)
  const byRoast = coffees.data && roastScores(coffees.data)
  return (
    <Shell title={(!coffees.isError && byRoast?.title) || 'Scores by roast'} lede={(coffees.isError ? byRoast?.staleLede : byRoast?.lede) ?? 'Your coffees by roast level, each on the score you gave it.'}>
      {coffees.isPending && <LoadingRows rows={4} label="Loading scores" />}
      {coffees.isError && (byRoast
        ? <StaleNotice title="Showing your scores as last loaded" error={coffees.error} onRetry={() => void coffees.refetch()} />
        : <ErrorState error={coffees.error} onRetry={() => void coffees.refetch()} title="Could not load your scores" />)}
      {byRoast && (byRoast.scored === 0
        ? <NoRecords title="No coffee has a score yet" to="/library" label="Open your coffees">Give a coffee your enjoyment score and it appears here under its roast.</NoRecords>
        : <RoastScores model={byRoast} />)}
      <h2 className="ix-section__title">What your records say</h2>
      <p className="ix-section__note">Counts, trends and next steps drawn only from what you have recorded. Nothing is guessed.</p>
      <RangeFilter state={r} />
      <Loaded query={q}>
        {(d) => {
          const empty = d.explored.coffees === 0 && d.tasting.rated === 0 && d.consumption.events === 0
          if (empty) return <NoRecords title="No records in this period" to="/library" label="Open the library">Add coffees, brew or taste something, and this page fills itself in. Try a wider period if you expected records here.</NoRecords>
          const series = (['brew', 'tasting', 'cupping'] as const).map((k) => ({
            name: KIND[k], points: d.enjoyment_trend.filter((t) => t.kind === k).map((t) => ({ x: t.month, y: t.mean, n: t.n })),
          })).filter((s) => s.points.length > 0)
          return (
            <>
              <PeriodNote period={d.period} />
              <Figures items={[
                { label: 'Coffees explored', value: d.explored.coffees, hint: `${d.explored.countries} origins, ${d.explored.processes} processes, ${d.explored.roasters} roasters` },
                { label: 'Brews completed', value: d.brewing.completed, hint: `${d.brewing.reviewed} reviewed${d.brewing.voided_excluded ? `, ${d.brewing.voided_excluded} voided and not counted` : ''}` },
                { label: 'Assessments', value: d.tasting.brew_reviews + d.tasting.tastings + d.tasting.cupping_samples, hint: `${d.tasting.brew_reviews} brew reviews, ${d.tasting.tastings} tastings, ${d.tasting.cupping_samples} cupping` },
                { label: 'Coffee consumed', value: formatGrams(d.consumption.total_mg), hint: `${plural(d.consumption.events, 'event')}, net of corrections` },
              ]} />
              <Section title="What deserves attention" note="Each item links to the records behind it and to the place to act. Nothing changes until you do.">
                {d.insights.length === 0 ? <Sparse>Nothing needs attention right now.</Sparse> : <InsightList insights={d.insights} />}
              </Section>
              <Section title="Enjoyment over time" note="Monthly mean of your own 1–10 enjoyment ratings. Brews, tastings and cupping are different situations, so they are drawn separately.">
                <TrendChart title="Mean enjoyment by month" series={series} unit="/ 10" domain={[1, 10]} />
              </Section>
              <p className="ix-foot">{d.consumption.note}
                {d.data_notes.cancelled_purchases_excluded > 0 && ` ${plural(d.data_notes.cancelled_purchases_excluded, 'cancelled purchase')} excluded.`}
                {d.data_notes.hidden_blind_samples > 0 && ` ${plural(d.data_notes.hidden_blind_samples, 'blind cupping sample')} counted without identity until revealed.`}
              </p>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Taste DNA --------------------------------------------------------------------------------

function DnaTable({ title, rows, label }: { title: string; rows: DnaRow[]; label: string }) {
  return (
    <Section title={title} id={label}>
      {rows.length === 0 ? <Sparse>No coffees with a recorded enjoyment and this attribute yet.</Sparse> : (
        <div className="table-scroll">
          <table className="table ix-table">
            <caption className="visually-hidden">{title}</caption>
            <thead><tr><th scope="col">{label}</th><th scope="col" className="num">Coffees</th><th scope="col" className="num">Assessments</th><th scope="col" className="num">Mean / 10</th><th scope="col" className="num">Loved (8+)</th><th scope="col">Examples</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.label}>
                  <th scope="row">{r.label} {r.sparse && <span className="ix-tag ix-tag--sparse">single coffee</span>}</th>
                  <td className="num">{r.coffees}</td><td className="num">{r.assessments}</td><td className="num">{mean1(r.mean_score)}</td><td className="num">{r.highly_enjoyed}</td>
                  <td>{r.evidence.map((e, i) => <span key={e.coffee_id}>{i > 0 && ', '}<Link className="link" to={`/coffees/${e.coffee_id}`}>{e.name}</Link> <span className="num">({e.score})</span></span>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  )
}

export function TastePage() {
  const r = useRange()
  const q = useIntel(['taste', r.range], () => intelligence.tasteDna(r.range))
  return (
    <Shell title="Personal Taste DNA" lede="A description of what you have recorded and enjoyed — never a prediction." range={r}>
      <Loaded query={q}>
        {(d) => {
          if (d.sample.assessments === 0) return <NoRecords title="No assessments in this period" to="/journal/new" label="Add a tasting">Taste DNA is built from brew reviews, tastings and cupping samples.</NoRecords>
          return (
            <>
              <PeriodNote period={d.period} />
              <p className="ix-caution">{d.caution}</p>
              <Figures items={[
                { label: 'Assessments', value: d.sample.assessments, hint: `${d.sample.by_kind.brew ?? 0} brew · ${d.sample.by_kind.tasting ?? 0} tasting · ${d.sample.by_kind.cupping ?? 0} cupping` },
                { label: 'Coffees with a rating', value: d.sample.coffees_scored, hint: `${d.sample.highly_enjoyed_coffees} rated 8 or more` },
                { label: 'Unidentified samples', value: d.sample.hidden_blind_samples, hint: 'blind, not yet revealed' },
              ]} />
              {d.sparse_note && <Sparse>{d.sparse_note}</Sparse>}
              <Section title="Coffees you rate highest" note="Coffee-level: each coffee counts once, however many times you brewed it.">
                {d.top_coffees.length === 0 ? <Sparse>No coffee has a recorded enjoyment yet.</Sparse> : (
                  <div className="table-scroll"><table className="table ix-table">
                    <caption className="visually-hidden">Highest rated coffees</caption>
                    <thead><tr><th scope="col">Coffee</th><th scope="col" className="num">Score / 10</th><th scope="col" className="num">Brews</th><th scope="col" className="num">Tastings</th><th scope="col" className="num">Cupping</th><th scope="col" className="num">Catalogue rating</th></tr></thead>
                    <tbody>{d.top_coffees.map((c) => (
                      <tr key={c.coffee_id}><th scope="row"><Link className="link" to={`/coffees/${c.coffee_id}`}>{c.name}</Link></th><td className="num">{mean1(c.score)}</td><td className="num">{c.brews}</td><td className="num">{c.tastings}</td><td className="num">{c.cupping}</td><td className="num">{c.catalogue_rating ?? '—'}</td></tr>
                    ))}</tbody>
                  </table></div>
                )}
              </Section>
              <DnaTable title="Origins" rows={d.origins} label="Origin" />
              <DnaTable title="Processes" rows={d.processes} label="Process" />
              <DnaTable title="Varieties" rows={d.varieties} label="Variety" />
              <DnaTable title="Roast levels" rows={d.roast_levels} label="Roast level" />
              <DnaTable title="Roasters" rows={d.roasters} label="Roaster" />
              <Section title="Flavours you note" note={`Assessment-level: ${d.descriptors.assessments_with_notes} assessments have flavour notes. “Frequently noted” counts mentions; “noted when you loved it” needs at least ${d.descriptors.min_rated} rated assessments and two rated 8+.`}>
                <div className="ix-cols">
                  <div>
                    <h3>Frequently noted</h3>
                    {d.descriptors.frequent.length === 0 ? <Sparse>No flavour notes recorded.</Sparse> : <BarList label="Most frequently noted flavours" rows={d.descriptors.frequent.map((x) => ({ key: x.label, label: x.label, value: x.mentions, text: `${x.mentions}×`, note: `${plural(x.coffees, 'coffee')}` }))} />}
                  </div>
                  <div>
                    <h3>Noted when you loved it</h3>
                    {d.descriptors.enjoyed.length === 0 ? <Sparse>Not enough rated assessments with the same note yet.</Sparse> : <BarList label="Flavours most associated with high enjoyment" max={10} rows={d.descriptors.enjoyed.map((x) => ({ key: x.label, label: x.label, value: x.mean_enjoyment ?? 0, text: `${mean1(x.mean_enjoyment)} / 10`, note: <Sample n={x.rated} unit="rating" /> }))} />}
                  </div>
                </div>
              </Section>
              <Section title="Sensory characteristics of your best experiences" note="Mean intensity (0–5) in assessments you rated 8+ against the rest. A difference is shown only with at least 3 on each side. It describes; it does not say what causes enjoyment.">
                <div className="table-scroll"><table className="table ix-table">
                  <caption className="visually-hidden">Characteristics compared between highly enjoyed and other assessments</caption>
                  <thead><tr><th scope="col">Characteristic</th><th scope="col" className="num">Rated 8+</th><th scope="col" className="num">Others</th><th scope="col" className="num">Difference</th></tr></thead>
                  <tbody>{d.characteristics.map((c) => (
                    <tr key={c.dimension}><th scope="row">{c.dimension}</th>
                      <td className="num">{mean1(c.high_mean)} <Sample n={c.high_n} unit="assessment" /></td>
                      <td className="num">{mean1(c.other_mean)} <Sample n={c.other_n} unit="assessment" /></td>
                      <td className="num">{c.comparable && c.difference !== null ? `${c.difference > 0 ? '+' : ''}${c.difference.toFixed(1)}` : 'too few to compare'}</td></tr>
                  ))}</tbody>
                </table></div>
              </Section>
              <Section title="How widely you explore" note={d.diversity.evenness_note}>
                <Figures items={([['Origins', d.diversity.countries], ['Processes', d.diversity.processes], ['Varieties', d.diversity.varieties], ['Roasters', d.diversity.roasters]] as const).map(([label, s]) => ({
                  label, value: s.distinct, hint: `${s.evenness === null ? 'evenness needs 2+' : `evenness ${s.evenness}`}${s.unknown ? ` · ${s.unknown} unknown` : ''}`,
                }))} />
              </Section>
              <details className="ix-method"><summary>How this is calculated</summary>
                <ul><li>{d.method.coffee_score}</li><li>{d.method.highly_enjoyed}</li><li>{d.method.min_sample}</li><li>Catalogue ratings from the coffee record are shown separately and never mixed into these scores.</li></ul>
              </details>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Recommendations ---------------------------------------------------------------------------------

export function Reasons({ reasons }: { reasons: Recommendations['brew_next']['items'][number]['reasons'] }) {
  return (
    <ul className="ix-reasons">
      {reasons.map((x) => <li key={x.component}><span className="num ix-reasons__pts">{x.points}/{x.max}</span> <strong>{x.component}</strong> — {x.text}</li>)}
    </ul>
  )
}

export function BrewNextCards({ items, limit }: { items: Recommendations['brew_next']['items']; limit?: number }) {
  return (
    <ol className="ix-cards">
      {items.slice(0, limit).map((i, idx) => (
        <li key={i.coffee.coffee_id} className="ix-card">
          <div className="ix-card__head">
            <h3><span className="num">{idx + 1}.</span> <Link className="link-plain" to={`/coffees/${i.coffee.coffee_id}`}>{i.coffee.name}</Link></h3>
            <Basis kind={i.kind} /><span className="num ix-card__score">{i.score} / 100</span>
          </div>
          <p className="ix-card__meta">{i.coffee.roaster ?? 'No roaster'} · {formatGrams(i.remaining_mg)} left{i.resting ? ' · still resting' : ''}</p>
          <details><summary>Why this ranks here</summary><Reasons reasons={i.reasons} /></details>
          <p className="ix-card__recipe">{i.recipe ? <>Recipe: {i.recipe.label} ({i.recipe.source === 'preferred' ? 'your preferred' : 'best reviewed'}{i.recipe.mean !== null ? `, ${i.recipe.mean} / 10 over ${plural(i.recipe.reviewed, 'review')}` : ''})</> : 'No recipe recorded for this coffee yet.'}</p>
          <ActionLink action={i.action} variant="button" />
        </li>
      ))}
    </ol>
  )
}

export function RecommendationsPage() {
  const q = useIntel(['recommendations'], () => intelligence.recommendations())
  return (
    <Shell title="Recommendations" lede="Suggestions from fixed, readable rules over your own records. Evidence-based items rest on what you recorded; hypotheses are things to try.">
      <Loaded query={q}>
        {(d) => {
          const nothing = d.brew_next.items.length === 0 && d.repeat.length === 0 && d.wishlist.items.length === 0 && d.underexplored.length === 0 && d.experiments.length === 0
          if (nothing) return <NoRecords title="Nothing to recommend yet" to="/library/new" label="Add a coffee">Recommendations need coffees in stock, a wishlist, or reviewed brews. Resting coffee still counts; it is never hidden.</NoRecords>
          return (
            <>
              <p className="ix-caution">{d.method}</p>
              <Section title="What to brew next" note={`From ${plural(d.brew_next.candidates, 'coffee')} in stock, ranked by the score below.`}>
                {d.brew_next.items.length === 0 ? <Sparse>No coffee with stock left.</Sparse> : <BrewNextCards items={d.brew_next.items} />}
              </Section>
              <Section title="Worth brewing again" note="Coffees whose own assessments average 8 or more.">
                {d.repeat.length === 0 ? <Sparse>No coffee averages 8 or more yet.</Sparse> : (
                  <ul className="ix-cards">{d.repeat.map((x) => (
                    <li key={x.coffee.coffee_id} className="ix-card"><div className="ix-card__head"><h3><Link className="link-plain" to={`/coffees/${x.coffee.coffee_id}`}>{x.coffee.name}</Link></h3><Basis kind="evidence" /></div>
                      <p>{x.text}</p><p className="ix-card__meta">{x.in_stock ? 'In stock' : 'Not in stock'}</p><ActionLink action={x.action} variant="button" /></li>
                  ))}</ul>
                )}
              </Section>
              <Section title="Wishlist coffees that match what you enjoy" note="Matches use only attributes where you have at least two rated coffees averaging 7 or more.">
                {d.wishlist.items.length === 0 ? <Sparse>{d.wishlist.wishlisted === 0 ? 'Your wishlist is empty.' : `None of your ${plural(d.wishlist.wishlisted, 'wishlisted coffee')} matches a recorded preference yet.`}</Sparse> : (
                  <ul className="ix-cards">{d.wishlist.items.map((x) => (
                    <li key={x.coffee.coffee_id} className="ix-card"><div className="ix-card__head"><h3><Link className="link-plain" to={`/coffees/${x.coffee.coffee_id}`}>{x.coffee.name}</Link></h3><Basis kind="evidence" /><span className="num ix-card__score">{x.score} pts</span></div>
                      <ul className="ix-reasons">{x.matches.map((m) => <li key={m.attribute + m.label}><strong>{m.attribute}</strong>: {m.label} — {plural(m.coffees, 'coffee')}{m.mean_score !== null ? `, mean ${m.mean_score}` : ''}</li>)}</ul>
                      <ActionLink action={x.action} variant="button" /></li>
                  ))}</ul>
                )}
              </Section>
              <Section title="Worth exploring" note="Hypotheses: you have little or no assessment history for these. They are not predictions that you will like them.">
                {d.underexplored.length === 0 ? <Sparse>Everything in stock or on your wishlist is already covered by at least two assessed coffees.</Sparse> : (
                  <ul className="ix-cards">{d.underexplored.map((x) => (
                    <li key={x.dimension + x.label} className="ix-card"><div className="ix-card__head"><h3>{x.label} <span className="ix-card__meta">({x.dimension})</span></h3><Basis kind="hypothesis" /></div>
                      <p>{x.text}</p><p className="ix-card__meta">{x.examples.map((e, i) => <span key={e.coffee_id}>{i > 0 && ', '}<Link className="link" to={`/coffees/${e.coffee_id}`}>{e.name}</Link></span>)}</p></li>
                  ))}</ul>
                )}
              </Section>
              <Section title="Brewing experiments to consider" note="Single-variable ideas from your reviewed brews. They test a guess; they do not promise an improvement.">
                {d.experiments.length === 0 ? <Sparse>No reviewed recipe shows a clear signal yet. Experiment ideas need at least two reviews of one recipe with a notable profile.</Sparse> : (
                  <ul className="ix-cards">{d.experiments.map((x) => (
                    <li key={x.version_id} className="ix-card"><div className="ix-card__head"><h3>{x.coffee.name} · {x.recipe}</h3><Basis kind="hypothesis" /></div>
                      <p>Aim: {OBJECTIVE[x.objective] ?? x.objective}. {x.text}</p><ActionLink action={x.action} variant="button" /></li>
                  ))}</ul>
                )}
              </Section>
              <details className="ix-method"><summary>How recommendations are scored</summary>
                <ul>{d.scoring.brew_next.map((s) => <li key={s}>{s}</li>)}<li>Ties: {d.scoring.tie_break}.</li><li>Missing data: {d.scoring.missing_data}</li></ul>
              </details>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Brewing -----------------------------------------------------------------------------------------

export function BrewingIntelPage() {
  const r = useRange()
  const q = useIntel(['brewing', r.range], () => intelligence.brewing(r.range))
  return (
    <Shell title="Brewing intelligence" lede="What your own reviewed brews show about coffees, recipes and routine." range={r}>
      <Loaded query={q}>
        {(d) => {
          if (d.frequency.brews === 0) return <NoRecords title="No completed brews in this period" to="/lab/brew" label="Start a brew">Voided and unfinished brews are not counted.</NoRecords>
          const byMethod = [...new Set(d.dose_ratio.map((x) => x.method))]
          return (
            <>
              <PeriodNote period={d.period} />
              <p className="ix-caution">{d.caution}</p>
              <Figures items={[
                { label: 'Brews', value: d.frequency.brews, hint: d.frequency.per_week !== null ? `about ${d.frequency.per_week} a week` : 'period shorter than a week' },
                { label: 'Reviewed', value: d.frequency.reviewed, hint: `${d.frequency.brews - d.frequency.reviewed} without a review` },
                { label: 'Experiments', value: d.experiments.active, hint: `${d.experiments.concluded_total} concluded` },
              ]} />
              <Section title="Most enjoyed coffees" note="Mean enjoyment of your brew reviews, per coffee. Repeats of one coffee are one row.">
                {d.most_enjoyed.length === 0 ? <Sparse>No brew has an enjoyment rating yet.</Sparse> : <BarList label="Most enjoyed coffees" max={10} rows={d.most_enjoyed.map((c) => ({ key: String(c.coffee_id), label: <Link className="link" to={`/coffees/${c.coffee_id}`}>{c.name}</Link>, value: c.mean ?? 0, text: `${mean1(c.mean)} / 10`, note: <Sample n={c.reviewed} unit="review">{c.provisional ? ' · provisional' : ''}</Sample> }))} />}
              </Section>
              <Section title="Best-reviewed recipe versions" note={`A recipe version with fewer than ${d.min_reviews} reviews is provisional. Recipes of different coffees are never pooled.`}>
                {d.best_recipes.length === 0 ? <Sparse>No reviewed brew used a saved recipe.</Sparse> : (
                  <div className="table-scroll"><table className="table ix-table"><caption className="visually-hidden">Best-reviewed recipe versions</caption>
                    <thead><tr><th scope="col">Recipe</th><th scope="col">Coffee</th><th scope="col" className="num">Mean / 10</th><th scope="col" className="num">Range</th><th scope="col" className="num">Reviews</th><th scope="col" className="num">Would repeat</th></tr></thead>
                    <tbody>{d.best_recipes.map((x) => (
                      <tr key={x.coffee_id + '-' + x.version_id}><th scope="row">{x.recipe} {x.provisional && <span className="ix-tag ix-tag--sparse">provisional</span>}</th><td><Link className="link" to={`/coffees/${x.coffee_id}`}>{x.coffee}</Link></td><td className="num">{mean1(x.mean)}</td><td className="num">{x.min === x.max ? x.min : `${x.min}–${x.max}`}</td><td className="num">{x.reviewed}</td><td className="num">{x.would_repeat}</td></tr>
                    ))}</tbody></table></div>
                )}
              </Section>
              <Section title="Repeatability" note="How much ratings vary when the same recipe version is brewed again (needs 3+ reviews). Variation can come from the coffee, water or you, not only the recipe.">
                {d.repeatability.length === 0 ? <Sparse>No recipe has {d.min_reviews} reviews yet.</Sparse> : (
                  <ul className="ix-plain">{d.repeatability.map((x) => <li key={x.coffee_id + '-' + x.version_id}><strong>{x.recipe}</strong> on {x.coffee}: <span className="ix-tag">{x.label}</span> — ratings {x.min}–{x.max}, sd {x.sd ?? '—'} <Sample n={x.reviewed} unit="review" /></li>)}</ul>
                )}
              </Section>
              <Section title="Brewing frequency" note={`${d.frequency.days} days in view.`}>
                <TrendChart title="Brews per month" series={[{ name: 'Brews', points: d.frequency.monthly.map((m) => ({ x: m.month, y: m.brews })) }]} unit="brews" />
                <p className="ix-foot">{d.frequency.methods.map((m) => `${METHOD[m.method] ?? m.method}: ${m.brews}`).join(' · ')}</p>
              </Section>
              <Section title="Effective dose and brew ratio" note="Doses are the corrected, effective doses. Methods are shown separately because their ratios are not comparable.">
                {byMethod.length === 0 ? <Sparse>No dose recorded.</Sparse> : byMethod.map((m) => (
                  <TrendChart key={m} title={`${METHOD[m] ?? m}: mean dose (g)`} unit="g" series={[{ name: 'Dose', points: d.dose_ratio.filter((x) => x.method === m).map((x) => ({ x: x.month, y: x.mean_dose_g, n: x.dose_n })) }]} />
                ))}
                <div className="table-scroll"><table className="table ix-table"><caption className="visually-hidden">Brew ratio by month and method</caption>
                  <thead><tr><th scope="col">Month</th><th scope="col">Method</th><th scope="col" className="num">Mean ratio (water : 1 coffee)</th><th scope="col" className="num">Brews with both weights</th></tr></thead>
                  <tbody>{d.dose_ratio.map((x) => <tr key={x.month + x.method}><th scope="row">{monthLabel(x.month)}</th><td>{METHOD[x.method] ?? x.method}</td><td className="num">{x.mean_ratio === null ? '—' : `1:${x.mean_ratio}`}</td><td className="num">{x.ratio_n}</td></tr>)}</tbody></table></div>
              </Section>
              <Section title="Grinder settings" note={`Compared only inside one grinder and one method, as the exact text you recorded. A setting on one grinder says nothing about another. ${d.grinder_unassigned} brews have no grinder and setting recorded.`}>
                {d.grinders.length === 0 ? <Sparse>No brew has both a grinder and a grind setting.</Sparse> : d.grinders.map((g) => (
                  <div key={g.grinder + g.method} className="ix-block">
                    <h3>{g.grinder} · {METHOD[g.method] ?? g.method}</h3>
                    {!g.comparable && <Sparse>Only one rated setting so far — nothing to compare.</Sparse>}
                    <BarList label={`Settings on ${g.grinder}`} max={10} rows={g.settings.map((s) => ({ key: s.setting, label: `Setting ${s.setting}`, value: s.mean ?? 0, text: s.mean === null ? 'not rated' : `${mean1(s.mean)} / 10`, note: <Sample n={s.reviewed} unit="review" /> }))} />
                  </div>
                ))}
              </Section>
              <Section title="Experiment outcomes">
                {d.experiments.concluded.length === 0 ? <Sparse>{d.experiments.active ? `${plural(d.experiments.active, 'experiment')} still running.` : 'No experiment has been concluded.'}</Sparse> : (
                  <ul className="ix-cards">{d.experiments.concluded.map((e) => (
                    <li key={e.id} className="ix-card"><h3><Link className="link-plain" to={`/lab/experiments/${e.id}`}>{e.title}</Link></h3>
                      <p className="ix-card__meta">{e.coffee} · {plural(e.brews, 'brew')}{e.concluded_at ? ` · concluded ${formatDate(e.concluded_at)}` : ''}</p>
                      <ul className="ix-plain">{e.arms.map((a) => <li key={a.label}>{a.label}{a.preferred && ' (kept)'}: {a.mean_enjoyment ?? '—'} / 10 over {plural(a.reviewed, 'review')}{a.changed.length ? `, changed ${a.changed.join(', ')}` : ''}</li>)}</ul>
                      {e.conclusion && <p>{e.conclusion}</p>}</li>
                  ))}</ul>
                )}
                <p className="ix-foot"><Link className="link" to="/intelligence/recommendations">See experiment ideas</Link></p>
              </Section>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Spending ---------------------------------------------------------------------------------------

function SpendTable({ rows, label }: { rows: SpendRow[]; label: string }) {
  return (
    <div className="table-scroll"><table className="table ix-table"><caption className="visually-hidden">Spending by {label.toLowerCase()}</caption>
      <thead><tr><th scope="col">{label}</th><th scope="col">Currency</th><th scope="col" className="num">Purchases</th><th scope="col" className="num">Spent</th><th scope="col" className="num">Weight</th><th scope="col" className="num">Per gram</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={`${r.id}-${r.currency}`}><th scope="row">{r.label}</th><td>{r.currency}</td><td className="num">{r.purchases}</td><td className="num">{r.total.display}</td><td className="num">{kg(r.weight_mg)}</td><td className="num">{r.cost_per_gram ?? '—'}</td></tr>)}</tbody></table></div>
  )
}

export function SpendingPage() {
  const r = useRange()
  const q = useIntel(['spending', r.range], () => intelligence.spending(r.range))
  return (
    <Shell title="Spending" lede="What you paid for coffee, by the currency you paid in. Currencies are never added together." range={r}>
      <Loaded query={q}>
        {(d) => {
          if (d.purchases.valid === 0) return <NoRecords title="No purchases in this period" to="/inventory" label="Open inventory">Cancelled purchases never count.</NoRecords>
          const currencies = d.by_currency.map((c) => c.currency)
          return (
            <>
              <PeriodNote period={d.period} />
              <p className="ix-caution">{d.method}</p>
              <Figures items={[
                { label: 'Valid purchases', value: d.purchases.valid, hint: `${kg(d.purchases.weight_mg)} purchased${d.purchases.cancelled_excluded ? ` · ${d.purchases.cancelled_excluded} cancelled, excluded` : ''}` },
                { label: 'Price recorded', value: d.coverage.price_share === null ? '—' : `${Math.round(d.coverage.price_share * 100)}%`, hint: `${d.purchases.priced} of ${d.purchases.valid} purchases` },
                { label: 'Price unknown', value: d.purchases.unknown_price, hint: 'counted as unknown, not free' },
              ]} />
              {d.by_currency.length === 0 ? <Sparse>No purchase in this period has a price, so there is nothing to total.</Sparse> : (
                <Section title="Totals by currency">
                  <ul className="ix-cards">{d.by_currency.map((c) => (
                    <li key={c.currency} className="ix-card"><h3 className="figure-type">{c.total.display} <span>{c.currency}</span></h3>
                      <p className="ix-card__meta">{plural(c.purchases, 'priced purchase')} · {kg(c.weight_mg)} · {c.cost_per_gram ?? '—'} {c.currency} per gram</p></li>
                  ))}</ul>
                </Section>
              )}
              {currencies.map((cur) => (
                <Section key={cur} title={`Monthly spending (${cur})`}>
                  <TrendChart title={`Monthly spending in ${cur}`} unit={cur} series={[{ name: cur, points: d.monthly.filter((m) => m.currency === cur).map((m) => ({ x: m.month, y: Number(m.total.display.replace(/,/g, '')), n: m.purchases })) }]} />
                </Section>
              ))}
              {d.by_coffee.length > 0 && <Section title="By coffee"><SpendTable rows={d.by_coffee} label="Coffee" /></Section>}
              {d.by_roaster.length > 0 && <Section title="By roaster"><SpendTable rows={d.by_roaster} label="Roaster" /></Section>}
              <Section title="Estimated bean cost per brew" note={d.brew_cost_method}>
                {d.brew_cost.by_currency.length === 0 ? <Sparse>No brew in this period came from a priced bag.</Sparse> : (
                  <ul className="ix-cards">{d.brew_cost.by_currency.map((c) => (
                    <li key={c.currency} className="ix-card"><h3 className="figure-type">{c.average.display} <span>{c.currency} per brew</span></h3>
                      <p className="ix-card__meta">{plural(c.brews, 'brew')} · {money(c.total)} of beans in total</p></li>
                  ))}</ul>
                )}
                <p className="ix-foot">{d.brew_cost.brews_without_cost} of {d.brew_cost.brews_in_range} brews have no price to estimate from.</p>
                {d.brew_cost.by_coffee.length > 0 && (
                  <div className="table-scroll"><table className="table ix-table"><caption className="visually-hidden">Average bean cost per brew by coffee</caption>
                    <thead><tr><th scope="col">Coffee</th><th scope="col">Currency</th><th scope="col" className="num">Brews</th><th scope="col" className="num">Average per brew</th></tr></thead>
                    <tbody>{d.brew_cost.by_coffee.map((c) => <tr key={c.coffee_id + c.currency}><th scope="row"><Link className="link" to={`/coffees/${c.coffee_id}`}>{c.label}</Link></th><td>{c.currency}</td><td className="num">{c.brews}</td><td className="num">{c.average.display}</td></tr>)}</tbody></table></div>
                )}
              </Section>
              {d.unknown_price_bags.length > 0 && (
                <Section title="Purchases without a price" note="Add the price on the bag to include it.">
                  <Evidence items={d.unknown_price_bags.map((b) => ({ label: `${b.coffee}${b.purchased_on ? ` · ${formatDate(b.purchased_on)}` : ''}`, href: `/bags/${b.bag_id}` }))} />
                </Section>
              )}
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Inventory ---------------------------------------------------------------------------------------

function BagList({ rows, label }: { rows: BagRow[]; label: string }) {
  if (rows.length === 0) return <Sparse>None.</Sparse>
  return (
    <ul className="ix-plain" aria-label={label}>{rows.map((b) => (
      <li key={b.bag_id}><Link className="link" to={`/bags/${b.bag_id}`}>{b.coffee}</Link> — <span className="num">{formatGrams(b.remaining_mg)}</span> of {formatGrams(b.purchased_mg)}
        {b.ready_from && b.rest_period_reached === false ? `, ready ${formatDate(b.ready_from)}` : ''}{b.days_since_roast !== null ? `, roasted ${b.days_since_roast} d ago` : ''}</li>
    ))}</ul>
  )
}

export function StockIntelPage() {
  const r = useRange()
  const q = useIntel(['inventory', r.range], () => intelligence.inventory(r.range))
  return (
    <Shell title="Inventory intelligence" lede="Stock, freshness and how fast you use coffee. Read-only: nothing here changes a bag." range={r}>
      <Loaded query={q}>
        {(d) => {
          if (d.totals.active_bags === 0 && d.consumption.events === 0 && d.repurchase.length === 0) return <NoRecords title="No stock or consumption recorded" to="/inventory" label="Open inventory">Record a bag to see low-stock alerts and usage trends.</NoRecords>
          const cons = d.consumption
          return (
            <>
              <Figures items={[
                { label: 'Active bags', value: d.totals.active_bags, hint: `${kg(d.totals.remaining_mg)} left` },
                { label: 'Low stock', value: d.totals.low, hint: `${Math.round(d.low_stock_fraction * 100)}% of purchase or less (provisional default)` },
                { label: 'Resting / ready', value: `${d.totals.resting} / ${d.totals.ready}`, hint: `${d.totals.unknown_freshness} unknown` },
                { label: 'Consumed in period', value: formatGrams(cons.total_mg), hint: `${plural(cons.events, 'event')}` },
              ]} />
              <Section title="Running low"><BagList rows={d.low_stock} label="Low-stock bags" /></Section>
              <Section title="Resting and ready" note="Resting coffee can still be brewed; this only shows what is ready when.">
                <div className="ix-cols"><div><h3>Resting</h3><BagList rows={d.resting} label="Resting bags" /></div><div><h3>Ready to brew</h3><BagList rows={d.ready} label="Ready bags" /></div></div>
                {d.unknown_freshness.length > 0 && <><h3>Freshness unknown</h3><BagList rows={d.unknown_freshness} label="Bags without roast date or rest period" /></>}
              </Section>
              <Section title="Effective consumption" note="Net of corrections; voided brews net to zero. Discarded and adjusted coffee is not consumption.">
                <TrendChart title="Coffee consumed per month" unit="g" series={[{ name: 'Consumed', points: cons.monthly.map((m) => ({ x: m.month, y: Math.round(m.mg / 100) / 10 })) }]} />
                <p className="ix-foot">In this period: {formatGrams(cons.discard_mg)} discarded · {formatGrams(cons.adjustment_mg)} adjusted · {plural(cons.corrections, 'correction event')}.</p>
              </Section>
              <Section title="Estimated time left" note={d.depletion_method}>
                {d.depletion.length === 0 ? <Sparse>No coffee in stock.</Sparse> : (
                  <ul className="ix-plain">{d.depletion.map((x) => (
                    <li key={x.coffee_id}><Link className="link" to={`/coffees/${x.coffee_id}`}>{x.coffee}</Link> ({formatGrams(x.remaining_mg)}): {x.status === 'estimated' ? <strong>about {x.days_early}–{x.days_late} days</strong> : <span>no estimate</span>} <span className="ix-card__meta">{x.note}</span></li>
                  ))}</ul>
                )}
              </Section>
              <Section title="In stock but not used lately" note={`No brew or consumption for ${d.unused_days}+ days. Coffee still resting is not listed.`}>
                {d.unused.length === 0 ? <Sparse>Everything in stock has been used recently.</Sparse> : <ul className="ix-plain">{d.unused.map((u) => <li key={u.coffee_id}><Link className="link" to={`/coffees/${u.coffee_id}`}>{u.coffee}</Link> — {u.last_used ? `last used ${formatDate(u.last_used)} (${u.days_idle} days ago)` : 'never brewed or consumed'}</li>)}</ul>}
              </Section>
              <Section title="Consider buying again" note="Suggestions only; nothing is ordered or recorded.">
                {d.repurchase.length === 0 ? <Sparse>No finished coffee is marked as one to buy again, or rates 8+.</Sparse> : <ul className="ix-plain">{d.repurchase.map((x) => <li key={x.coffee_id}><Link className="link" to={`/coffees/${x.coffee_id}`}>{x.coffee}</Link>{x.roaster ? ` (${x.roaster})` : ''} — {x.reasons.join(' ')} Last bought {formatDate(x.last_purchased)}.</li>)}</ul>}
              </Section>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}

// --- Exploration ---------------------------------------------------------------------------------------

export function ExplorationIntelPage() {
  const r = useRange()
  const q = useIntel(['exploration', r.range], () => intelligence.exploration(r.range))
  return (
    <Shell title="Exploration" lede="Places and discoveries you have recorded." range={r}>
      <Loaded query={q}>
        {(d) => {
          if (d.totals.visits === 0 && d.totals.tastings === 0 && d.discoveries.length === 0) return <NoRecords title="No visits or discoveries in this period" to="/explore/new" label="Record a visit">{d.note}</NoRecords>
          return (
            <>
              <PeriodNote period={d.period} />
              <p className="ix-caution">{d.note}</p>
              <Figures items={[
                { label: 'Visits', value: d.totals.visits, hint: `${d.totals.venues} venues` },
                { label: 'Cities / countries', value: `${d.totals.cities} / ${d.totals.countries}` },
                { label: 'Tastings', value: d.totals.tastings, hint: `${d.totals.cupping_sessions} cupping sessions overall` },
                { label: 'Would return', value: `${d.would_return.yes} yes · ${d.would_return.no} no`, hint: `${d.would_return.unanswered} not answered` },
              ]} />
              <Section title="Countries">
                {d.countries.length === 0 ? <Sparse>No visit has a country.</Sparse> : <BarList label="Visits by country" rows={d.countries.map((c) => ({ key: c.label ?? '', label: c.label ?? 'Unknown', value: c.visits, text: `${c.visits}`, note: `${plural(c.venues, 'venue')}${c.mean_enjoyment !== null ? ` · mean ${c.mean_enjoyment} / 10 (n = ${c.rated})` : ''}` }))} />}
              </Section>
              <Section title="Cities">
                {d.cities.length === 0 ? <Sparse>No visit has a city.</Sparse> : <ul className="ix-plain">{d.cities.map((c) => <li key={`${c.label}-${c.country}`}>{c.label ?? 'Unknown city'}{c.country ? `, ${c.country}` : ''} — {plural(c.visits, 'visit')}, {plural(c.venues, 'venue')}</li>)}</ul>}
              </Section>
              <Section title="Venues">
                <div className="table-scroll"><table className="table ix-table"><caption className="visually-hidden">Venues visited</caption>
                  <thead><tr><th scope="col">Venue</th><th scope="col">Place</th><th scope="col" className="num">Visits</th><th scope="col">Last</th><th scope="col" className="num">Mean / 10</th><th scope="col">Would return</th></tr></thead>
                  <tbody>{d.venues.map((v) => <tr key={v.label}><th scope="row"><Link className="link" to={`/explore/${v.visit_id}`}>{v.label}</Link></th><td>{[v.city, v.country].filter(Boolean).join(', ') || '—'}</td><td className="num">{v.visits}</td><td>{formatDate(v.last_visited)}</td><td className="num">{mean1(v.mean_enjoyment)}</td><td>{v.would_return === null ? 'not answered' : v.would_return ? 'yes' : 'no'}</td></tr>)}</tbody></table></div>
              </Section>
              <Section title="Discoveries" note="Coffees whose first recorded assessment falls in this period.">
                {d.discoveries.length === 0 ? <Sparse>No new coffee was assessed for the first time in this period.</Sparse> : <ul className="ix-plain">{d.discoveries.map((x) => <li key={x.coffee_id}><Link className="link" to={`/coffees/${x.coffee_id}`}>{x.name}</Link>{x.roaster ? ` · ${x.roaster}` : ''}{x.country ? ` · ${x.country}` : ''} — first assessed {formatDate(x.first_assessed)}</li>)}</ul>}
              </Section>
            </>
          )
        }}
      </Loaded>
    </Shell>
  )
}
