import type { CSSProperties } from 'react'
import { Link } from 'react-router'
import { cupScoreText, type CupData } from './cups'
import './sensory.css'

/** The drawing only. Whatever it shows is also written beside it. */
export function CupCircle({ cup }: { cup: CupData }) {
  if (!cup.tasted) return <span className="cup cup--empty" aria-hidden="true" />
  const colours = { '--cup': `var(--flavour-${cup.family})`, '--cup-ink': `var(--flavour-${cup.family}-ink)` } as CSSProperties
  return <span className="cup figure-type" style={colours} aria-hidden="true">{cup.score ?? '–'}</span>
}

export function CupList({ cups, label }: { cups: CupData[]; label: string }) {
  return (
    <ul className="cups" aria-label={label}>
      {cups.map((cup) => (
        <li key={cup.key}>
          <Link className="cup-link" to={cup.href}>
            <CupCircle cup={cup} />
            <span className="cup-link__name">{cup.name}</span>
            {cup.tasted && <span className="visually-hidden">{cupScoreText(cup)}. </span>}
            <span className="cup-link__notes">{cup.tasted ? cup.notes.slice(0, 3).join(', ') || 'No notes' : 'Not tasted yet'}</span>
            {cup.archived && <span className="cup-link__notes">Archived</span>}
          </Link>
        </li>
      ))}
    </ul>
  )
}
