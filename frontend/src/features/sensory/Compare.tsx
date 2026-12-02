import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import type { Coffee } from '../../api/types'
import { journal, type CompareColumn, type Evidence, type JournalContext, type ProfileKey } from '../../api/sensory'
import { Button, ButtonLink } from '../../components/Button'
import { Field } from '../../components/Field'
import { PageHeader } from '../../components/Layout'
import { EmptyState, ErrorState, LoadingRows } from '../../components/States'
import { formatDate } from '../../lib/format'
import { useCoffeeOptions } from '../brewing/params'
import { Notes, ProfileBars, SensoryNav } from './parts'
import { CONTEXT_LABELS, entryHref } from './sensoryFormat'

const EVIDENCE_LABELS: Record<Evidence['kind'], string> = { brew: 'Your brews', tasting: 'Tastings', cupping: 'Cupping samples' }

function ids(params: URLSearchParams, key: string): number[] {
  return [...new Set(params.getAll(key).flatMap((v) => v.split(',')).map(Number).filter((n) => Number.isInteger(n) && n > 0))]
}

export function SensoryComparePage() {
  const [params, setParams] = useSearchParams()
  const coffeeIds = ids(params, 'coffee')
  const tastingIds = ids(params, 'tasting')
  const total = coffeeIds.length + tastingIds.length
  const options = useCoffeeOptions()
  const [pick, setPick] = useState('')
  const cmp = useQuery({ queryKey: ['compare', coffeeIds, tastingIds], queryFn: () => journal.compare(coffeeIds, tastingIds), enabled: total >= 2 && total <= 4 })
  const write = (c: number[], t: number[]) => {
    const next = new URLSearchParams()
    c.forEach((id) => next.append('coffee', String(id)))
    t.forEach((id) => next.append('tasting', String(id)))
    setParams(next)
  }
  const available = (options.data?.items ?? []).filter((c: Coffee) => !coffeeIds.includes(c.id))
  return (
    <>
      <PageHeader eyebrow="Sensory Journal" title="Compare coffees">
        Two to four coffees (or single tastings) side by side: what the roaster says, what you noticed, and how you rated them — kept apart by kind of record.
      </PageHeader>
      <SensoryNav />
      <form className="cmp-pick" onSubmit={(e) => { e.preventDefault(); if (pick) { write([...coffeeIds, Number(pick)], tastingIds); setPick('') } }}>
        <Field label="Add a coffee">
          <select className="select" value={pick} onChange={(e) => setPick(e.target.value)} disabled={total >= 4}>
            <option value="">Choose…</option>
            {available.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
        <Button type="submit" disabled={!pick || total >= 4}>Add</Button>
        {total > 0 && <Button variant="quiet" onClick={() => write([], [])}>Clear</Button>}
        <span className="muted" style={{ fontSize: 'var(--text-sm)' }}>{total}/4 selected{total >= 4 && ' — the maximum'}</span>
      </form>
      {total < 2 ? (
        <EmptyState title="Choose at least two">Pick coffees above, or use “Compare” on a tasting to bring it here.</EmptyState>
      ) : total > 4 ? (
        <EmptyState title="Too many to compare" action={<Button onClick={() => write(coffeeIds.slice(0, 4), tastingIds.slice(0, Math.max(0, 4 - coffeeIds.length)))}>Keep the first four</Button>}>Compare at most four at a time.</EmptyState>
      ) : cmp.isPending ? <LoadingRows rows={6} label="Loading comparison" /> : cmp.isError ? <ErrorState error={cmp.error} onRetry={() => void cmp.refetch()} /> : (
        <>
          <p className="sx-hint" style={{ marginBottom: 16 }}>{cmp.data.caution}</p>
          <div className="cmp-grid" style={{ ['--cols' as string]: cmp.data.columns.length }}>
            {cmp.data.columns.map((col) => (
              <Column key={`${col.kind}-${col.id}`} col={col} onRemove={() => col.kind === 'coffee' ? write(coffeeIds.filter((i) => i !== col.id), tastingIds) : write(coffeeIds, tastingIds.filter((i) => i !== col.id))} />
            ))}
          </div>
        </>
      )}
    </>
  )
}

function fact(label: string, value: string | null) {
  return <><dt>{label}</dt><dd>{value ?? <span className="muted">unknown</span>}</dd></>
}

function Column({ col, onRemove }: { col: CompareColumn; onRemove: () => void }) {
  return (
    <section className="cmp-col" aria-labelledby={`cmp-${col.kind}-${col.id}`}>
      <header>
        <p className="muted" style={{ fontSize: 'var(--text-xs)' }}>{col.kind === 'coffee' ? 'Coffee' : 'Single tasting'}</p>
        <h2 id={`cmp-${col.kind}-${col.id}`}>
          {col.kind === 'coffee' ? <Link className="link-plain" to={`/coffees/${col.id}`}>{col.name}</Link> : <Link className="link-plain" to={entryHref({ source: 'tasting', id: col.id })}>{col.name}</Link>}
        </h2>
        <Button size="sm" variant="quiet" onClick={onRemove}>Remove<span className="visually-hidden"> {col.name}</span></Button>
      </header>
      <dl className="sx-facts">
        {fact('Roaster', col.roaster)}
        {fact('Origin', [col.country, col.region].filter(Boolean).join(', ') || null)}
        {fact('Variety', col.variety)}
        {fact('Process', col.process)}
        {fact('Roast', col.roast_level)}
      </dl>
      <div>
        <h3>Roaster's notes</h3>
        {col.roaster_notes.length ? <Notes notes={col.roaster_notes} roaster label="Roaster notes" /> : <p className="muted">None recorded</p>}
      </div>
      <div>
        <h3>What you noticed <span className="muted" style={{ fontWeight: 400 }}>· in how many entries</span></h3>
        {col.observed_notes.length ? (
          <ul className="sx-notes" aria-label="Observed notes">{col.observed_notes.slice(0, 12).map((n) => <li key={n.label} className="sx-note">{n.label} <span className="muted num">{n.count}</span></li>)}</ul>
        ) : <p className="muted">No observed notes yet</p>}
      </div>
      <p className="muted" style={{ fontSize: 'var(--text-sm)' }}>
        {col.entries} {col.entries === 1 ? 'entry' : 'entries'}{col.contexts.length > 0 && ` · ${col.contexts.map((c) => `${CONTEXT_LABELS[c.label as JournalContext] ?? c.label} ${c.count}`).join(', ')}`}
      </p>
      {col.evidence.length === 0 && <p className="muted">No tastings or reviewed brews yet — nothing to describe.</p>}
      {col.evidence.map((ev) => (
        <div key={ev.kind} className="cmp-evidence">
          <h3>{EVIDENCE_LABELS[ev.kind]} <span className="muted" style={{ fontWeight: 400 }}>· {ev.count} {ev.count === 1 ? 'record' : 'records'}{ev.first && `, ${formatDate(ev.first)}${ev.last && ev.last !== ev.first ? ` – ${formatDate(ev.last)}` : ''}`}</span></h3>
          <p style={{ fontSize: 'var(--text-sm)', margin: '4px 0 8px' }}>
            Enjoyment: {ev.mean_enjoyment ? <><strong className="num">{ev.mean_enjoyment}</strong> / 10 <span className="muted">mean of {ev.rated}</span></> : <span className="muted">not rated</span>}
          </p>
          <ProfileBars
            values={Object.fromEntries(ev.profile.map((p) => [p.dimension, p.mean])) as Record<ProfileKey, string | null>}
            means={Object.fromEntries(ev.profile.map((p) => [p.dimension, p.n])) as Record<ProfileKey, number>}
          />
        </div>
      ))}
      <ButtonLink size="sm" variant="quiet" to={col.kind === 'coffee' ? `/journal?coffee=${col.id}` : entryHref({ source: 'tasting', id: col.id })}>See the entries</ButtonLink>
    </section>
  )
}

