import { Link } from 'react-router'
import { FAMILIES } from '../library/coffeeFilters'
import { HIGH_SCORE, type NoteChip, type RoastScoresModel } from './roastScores'
import './roastScores.css'

const flavour = (family: string) => ({ background: `var(--flavour-${family})`, color: `var(--flavour-${family}-ink)` })

/** Family terms stay with the notes for screen readers; one visual legend names their colours below both fields. */
function Chips({ title, chips, none }: { title: string; chips: NoteChip[]; none: string }) {
  return (
    <div>
      <h3>{title}</h3>
      {chips.length === 0 ? <p className="ix-section__note">{none}</p> : (
        <dl className="rs-families">
          {FAMILIES.map((f) => ({ ...f, notes: chips.filter((c) => c.family === f.value) })).filter((f) => f.notes.length > 0).map((f) => (
            <div key={f.value}>
              <dt>{f.value === 'none' ? 'Other' : f.label}</dt>
              <dd>
                <ul className="rs-chips">
                  {f.notes.map((c) => <li key={c.key} style={flavour(c.family)} aria-label={`${c.note}, ${f.value === 'none' ? 'Other' : f.label}`}>{c.note}</li>)}
                </ul>
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}

export function RoastScores({ model }: { model: RoastScoresModel }) {
  const { groups, rows, gaps, notes } = model
  const notedFamilies = new Set([...notes.high, ...notes.low].map((c) => c.family))
  return (
    <>
      <section className="rs" aria-label="Scores by roast">
        {groups.length > 0 && (
          // Focusable so the keyboard can scroll it when the roasts don't all fit.
          <div className="rs-scroll" role="group" aria-label="Scores by roast, chart" tabIndex={0}>
            <table className="rs-table" style={{ minWidth: `${2.5 + groups.length * 14}rem` }}>
              <caption className="visually-hidden">Coffees by roast level and the score you gave each, out of 10</caption>
              <thead>
                <tr>
                  <th scope="col" className="rs-score"><span className="visually-hidden">Score</span></th>
                  {groups.map((g) => (
                    <th key={g.tone} scope="col">
                      <span className="rs-roast" style={{ background: `var(${g.tone})`, color: `var(${g.tone}-ink)` }}>
                        <strong>{g.label}</strong>
                        <span className="num">average {g.average.toFixed(1)}</span>
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((score) => (
                  <tr key={score}>
                    <th scope="row" className="rs-score num">{score}</th>
                    {groups.map((g) => (
                      <td key={g.tone}>
                        {g.coffees.filter((c) => c.score === score).map((c) => (
                          <Link key={c.id} className="rs-coffee" to={`/coffees/${c.id}`}>
                            <span className="rs-bag" style={flavour(c.family)} aria-hidden="true" />
                            <span className="rs-coffee__text">
                              <strong>{c.name}</strong>
                              <span>{c.note ?? 'no tasting notes'}</span>
                            </span>
                          </Link>
                        ))}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {gaps.map((text) => <p key={text} className="rs-gap">{text}</p>)}
        <p className="rs-gap">These are the scores saved on each coffee, for all time. Brew reviews and tastings are summarised in <Link className="link" to="/intelligence/taste">Taste DNA</Link>.</p>
      </section>

      {notes.coffees > 0 && (
        <section className="rs-notes" aria-labelledby="rs-notes-h">
          <h2 id="rs-notes-h">{notes.title}</h2>
          <p className="ix-section__note">
            {notes.coffees === 1 ? 'Every roaster note on your one scored coffee that has notes' : `Every roaster note on your ${notes.coffees} scored coffees that have notes`}, coloured by flavour family.
          </p>
          <div className="ix-cols">
            <Chips title={`Scored ${HIGH_SCORE} or higher`} chips={notes.high} none={`No notes on coffees you scored ${HIGH_SCORE} or higher.`} />
            <Chips title={`Scored ${HIGH_SCORE - 1} or lower`} chips={notes.low} none={`No notes on coffees you scored ${HIGH_SCORE - 1} or lower.`} />
          </div>
          <ul className="rs-legend" aria-label="Flavour family legend">
            {FAMILIES.filter((f) => notedFamilies.has(f.value)).map((f) => (
              <li key={f.value}>
                <span className="rs-legend__swatch" style={flavour(f.value)} aria-hidden="true" />
                {f.value === 'none' ? 'Other' : f.label}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
