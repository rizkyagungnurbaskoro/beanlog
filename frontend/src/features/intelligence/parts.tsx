import type { ReactNode } from 'react'
import { Link, NavLink } from 'react-router'
import type { Action, EvidenceLink, Insight } from '../../api/intelligence'
import { Field } from '../../components/Field'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { monthLabel, PRESETS, type useRange } from './intelState'

// --- navigation --------------------------------------------------------------------

export function IntelNav() {
  return (
    <nav className="sub-nav page-header__links" aria-label="Intelligence">
      <NavLink to="/intelligence" end>Overview</NavLink>
      <NavLink to="/intelligence/taste">Taste DNA</NavLink>
      <NavLink to="/intelligence/recommendations">Recommendations</NavLink>
      <NavLink to="/intelligence/brewing">Brewing</NavLink>
      <NavLink to="/intelligence/spending">Spending</NavLink>
      <NavLink to="/intelligence/inventory">Inventory</NavLink>
      <NavLink to="/intelligence/exploration">Exploration</NavLink>
    </nav>
  )
}

// --- date range (URL-backed, local calendar days) ------------------------------------

export function RangeFilter({ state }: { state: ReturnType<typeof useRange> }) {
  const { preset, from, to, invalid, set } = state
  return (
    <form className="ix-range" aria-label="Date range" onSubmit={(e) => e.preventDefault()}>
      <Field label="Period">
        <select className="select" value={preset} onChange={(e) => set({ range: e.target.value === 'all' ? '' : e.target.value, from: '', to: '' })}>
          {PRESETS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </select>
      </Field>
      {preset === 'custom' && (
        <>
          <Field label="From"><input className="input" type="date" value={from} max={to || undefined} onChange={(e) => set({ from: e.target.value })} /></Field>
          <Field label="To" error={invalid ? 'The end date is before the start date.' : undefined}>
            <input className="input" type="date" value={to} min={from || undefined} onChange={(e) => set({ to: e.target.value })} />
          </Field>
        </>
      )}
    </form>
  )
}

export function PeriodNote({ period }: { period: { date_from: string | null; date_to: string | null } }) {
  const text = period.date_from || period.date_to ? `${period.date_from ?? 'the start'} to ${period.date_to ?? 'today'}` : 'all recorded time'
  return <p className="ix-period">Showing {text}, in your local timezone.</p>
}

// --- query wrapper -------------------------------------------------------------------

export function Loaded<T>({ query, children, empty }: {
  query: { isPending: boolean; isError: boolean; error: unknown; data: T | undefined; refetch: () => unknown }
  children: (data: T) => ReactNode
  empty?: (data: T) => ReactNode
}) {
  if (query.isPending) return <LoadingRows rows={4} label="Loading insights" />
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} title="Could not load these insights" />
  return <>{empty?.(query.data as T) ?? children(query.data as T)}</>
}

// --- building blocks -------------------------------------------------------------------

export function Section({ title, note, children, id }: { title: string; note?: ReactNode; children: ReactNode; id?: string }) {
  const hid = `${id ?? title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-h`
  return (
    <section className="ix-section" aria-labelledby={hid}>
      <h2 id={hid} className="ix-section__title">{title}</h2>
      {note && <p className="ix-section__note">{note}</p>}
      {children}
    </section>
  )
}

export function Figures({ items }: { items: { label: string; value: ReactNode; hint?: string }[] }) {
  const visible = items.filter((f) => f.value !== null && f.value !== undefined && (typeof f.value !== 'number' || Number.isFinite(f.value)))
  if (visible.length === 0) return null
  return (
    <dl className="figures figures--intel">
      {visible.map((f) => (
        <div key={f.label} className="ix-figure">
          <dd className="ix-figure__value num">{f.value}</dd>
          <dt className="ix-figure__label">{f.label}</dt>
          {f.hint && <dd className="ix-figure__hint">{f.hint}</dd>}
        </div>
      ))}
    </dl>
  )
}

export function Basis({ kind }: { kind: 'evidence' | 'hypothesis' }) {
  return kind === 'evidence'
    ? <span className="ix-tag ix-tag--evidence" title="Rests on your recorded assessments">Evidence-based</span>
    : <span className="ix-tag ix-tag--hypothesis" title="Something to try; nothing recorded supports it yet">Hypothesis</span>
}

export function Sample({ n, unit, children }: { n: number; unit: string; children?: ReactNode }) {
  return <span className="ix-sample num">n = {n} {unit}{n === 1 ? '' : 's'}{children}</span>
}

export function Sparse({ children }: { children: ReactNode }) {
  return <p className="ix-sparse" role="note">{children}</p>
}

export function ActionLink({ action, variant = 'link' }: { action: Action; variant?: 'link' | 'button' }) {
  return <Link className={variant === 'button' ? 'btn btn--secondary btn--sm' : 'link'} to={action.href}>{action.label}</Link>
}

export function Evidence({ items }: { items: EvidenceLink[] }) {
  if (items.length === 0) return null
  return (
    <ul className="ix-evidence" aria-label="Evidence">
      {items.map((e) => <li key={e.href + e.label}><Link className="link" to={e.href}>{e.label}</Link></li>)}
    </ul>
  )
}

export function InsightList({ insights }: { insights: Insight[] }) {
  return (
    <ul className="ix-insights">
      {insights.map((i) => (
        <li key={i.id} className={`ix-insight ix-insight--${i.severity}`}>
          <h3>{i.severity === 'attention' && <span className="visually-hidden">Needs attention: </span>}{i.title}</h3>
          <p>{i.text}</p>
          <Evidence items={i.evidence} />
          <ActionLink action={i.action} />
        </li>
      ))}
    </ul>
  )
}

export function NoRecords({ title, children, to, label }: { title: string; children: ReactNode; to?: string; label?: string }) {
  return (
    <EmptyState title={title} action={to ? <Link className="btn btn--secondary btn--sm" to={to}>{label}</Link> : undefined}>
      {children}
    </EmptyState>
  )
}

// --- charts: restrained, with the numbers always in text -----------------------------------

export interface BarRow { key: string; label: ReactNode; value: number; text: string; note?: ReactNode }

/** Horizontal bars. The value is always printed, so nothing depends on bar length or colour. */
export function BarList({ rows, max, label }: { rows: BarRow[]; max?: number; label: string }) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="ix-bars" aria-label={label}>
      {rows.map((r) => (
        <li key={r.key} className="ix-bar">
          <span className="ix-bar__label">{r.label}</span>
          <span className="ix-bar__track" aria-hidden="true"><span className="ix-bar__fill" style={{ width: `${Math.max(2, (r.value / top) * 100)}%` }} /></span>
          <span className="ix-bar__value num">{r.text}</span>
          {r.note && <span className="ix-bar__note">{r.note}</span>}
        </li>
      ))}
    </ul>
  )
}

export interface Series { name: string; points: { x: string; y: number | null; n?: number }[] }

/** A small line chart over month buckets with gaps for missing values, plus the same data as a table. */
export function TrendChart({ title, series, unit, domain }: { title: string; series: Series[]; unit: string; domain?: [number, number] }) {
  const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p.x)))].sort()
  const ys = series.flatMap((s) => s.points.map((p) => p.y)).filter((v): v is number => v !== null)
  if (xs.length === 0 || ys.length === 0) return <Sparse>Not enough dated records to draw {title.toLowerCase()}.</Sparse>
  const [lo, hi] = domain ?? [Math.min(0, ...ys), Math.max(...ys) * 1.1 || 1]
  const W = 560, H = 190, L = 34, R = 10, T = 10, B = 26
  const px = (i: number) => (xs.length === 1 ? (L + W - R) / 2 : L + (i * (W - L - R)) / (xs.length - 1))
  const py = (v: number) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B)
  const dashes = ['', '6 4', '2 3']
  const strokes = ['var(--color-crema-ink)', 'var(--color-text)', 'var(--color-text-muted)']
  const summary = series.map((s) => `${s.name}: ${s.points.filter((p) => p.y !== null).length} points`).join('; ')
  return (
    <figure className="ix-chart">
      <figcaption>{title}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}. ${summary}. A data table follows.`} className="ix-chart__svg">
        {[lo, (lo + hi) / 2, hi].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={py(t)} y2={py(t)} className="ix-chart__grid" />
            <text x={L - 6} y={py(t) + 4} textAnchor="end" className="ix-chart__tick">{Number.isInteger(t) ? t : t.toFixed(1)}</text>
          </g>
        ))}
        {xs.map((x, i) => (i % Math.ceil(xs.length / 6) === 0 ? <text key={x} x={px(i)} y={H - 8} textAnchor="middle" className="ix-chart__tick">{monthLabel(x)}</text> : null))}
        {series.map((s, si) => {
          const pts = xs.map((x, i) => ({ i, p: s.points.find((q) => q.x === x) })).filter((q) => q.p && q.p.y !== null)
          const path = pts.map((q, k) => `${k === 0 || pts[k - 1].i !== q.i - 1 ? 'M' : 'L'}${px(q.i)},${py(q.p!.y as number)}`).join(' ')
          return (
            <g key={s.name} stroke={strokes[si % 3]} fill={strokes[si % 3]}>
              <path d={path} fill="none" strokeWidth="2" strokeDasharray={dashes[si % 3]} />
              {pts.map((q) => <circle key={q.i} cx={px(q.i)} cy={py(q.p!.y as number)} r="3.5" stroke="var(--color-surface)" strokeWidth="1.5" />)}
            </g>
          )
        })}
      </svg>
      {series.length > 1 && (
        <p className="ix-legend" aria-hidden="true">
          {series.map((s, si) => <span key={s.name}><svg width="26" height="8" aria-hidden="true"><line x1="0" x2="26" y1="4" y2="4" stroke={strokes[si % 3]} strokeWidth="2" strokeDasharray={dashes[si % 3]} /></svg> {s.name}</span>)}
        </p>
      )}
      <details className="ix-chart__table">
        <summary>Show the data as a table</summary>
        <div className="table-scroll">
          <table className="table ix-table">
            <caption className="visually-hidden">{title}, as a table</caption>
            <thead><tr><th scope="col">Month</th>{series.map((s) => <th key={s.name} scope="col">{s.name} ({unit})</th>)}</tr></thead>
            <tbody>
              {xs.map((x) => (
                <tr key={x}>
                  <th scope="row">{monthLabel(x)}</th>
                  {series.map((s) => { const p = s.points.find((q) => q.x === x); return <td key={s.name} className="num">{p && p.y !== null ? `${p.y}${p.n ? ` (n = ${p.n})` : ''}` : '—'}</td> })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}

