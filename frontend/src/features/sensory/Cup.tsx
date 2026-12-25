import type { CSSProperties } from 'react'
import { Link } from 'react-router'
import { cupScoreText, type CupData } from './cups'
import './sensory.css'

/** The drawing only. Whatever it shows is also written beside it. */
export function CupCircle({ cup }: { cup: CupData }) {
  if (!cup.tasted && cup.lookup) return <span className="cup cup--waiting" aria-hidden="true" />
  if (!cup.tasted) return <span className="cup cup--empty" aria-hidden="true" />
  const colours = { '--cup': `var(--flavour-${cup.family})`, '--cup-ink': `var(--flavour-${cup.family}-ink)` } as CSSProperties
  return <span className="cup figure-type" style={colours} aria-hidden="true">{cup.score ?? '–'}</span>
}

function notesText(cup: CupData): string {
  if (cup.lookup) return cup.lookup === 'loading' ? 'Loading note' : 'Note not loaded'
  return cup.tasted ? cup.notes.slice(0, 3).join(', ') || 'No notes' : 'Not tasted yet'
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
            <span className="cup-link__notes">{notesText(cup)}</span>
            {cup.archived && <span className="cup-link__notes">Archived</span>}
          </Link>
        </li>
      ))}
    </ul>
  )
}
