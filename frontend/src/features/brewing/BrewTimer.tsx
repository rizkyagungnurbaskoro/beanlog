// The espresso surface a draft brew runs on: one large clock, what to pour, and the steps.
import type { CSSProperties, ReactNode } from 'react'
import { Link } from 'react-router'
import type { Session } from '../../api/brewing'
import type { Freshness } from '../../api/types'
import { Button } from '../../components/Button'
import { FreshnessMark } from '../../components/Inventory'
import { formatDateTime } from '../../lib/format'
import { freshnessSummary } from '../../lib/freshness'
import { METHOD_LABELS, objectiveLabel, stepClock, ticketParams } from './brewFormat'
import { PourChart } from './PourChart'
import { currentStep, figureEm, pourCallout, startAtTop, stepTitle } from './timerSteps'

/** What a draft belongs to, under the title on the timer surface. */
export function DraftMeta({ s }: { s: Session }) {
  return (
    <>
      <p>Draft brew #{s.id}, {formatDateTime(s.brewed_at)}</p>
      {s.recipe_name && <p>Recipe <Link to={`/lab/recipes/${s.recipe_id}`}>{s.recipe_name}</Link> version {s.recipe_version_number}</p>}
      {s.experiment_id && <p>Experiment <Link to={`/lab/experiments/${s.experiment_id}`}>{s.experiment_title}</Link> ({s.arm_label})</p>}
      {s.objective && <p>Aiming for {objectiveLabel(s.objective, s.objective_text)}</p>}
    </>
  )
}

/** The bag's rest state on the draft page. The shared wording joins with a middle dot. */
export function BagRest({ freshness, roastDate }: { freshness: Freshness; roastDate: string | null }) {
  return (
    <p className="bag-context__facts">
      <FreshnessMark freshness={freshness} roastDate={roastDate} />
      <span>{freshnessSummary(freshness, roastDate).detail.replaceAll(' · ', ', ')}</span>
    </p>
  )
}

export function BrewTimer({ session: s, seconds, running, onStart, onPause, onReset, onUse, children }: {
  session: Session
  seconds: number
  running: boolean
  onStart: () => void
  onPause: () => void
  onReset: () => void
  onUse: () => void
  children?: ReactNode
}) {
  const steps = s.steps
  const current = currentStep(steps, seconds, running)
  // Before the start, the first step is what comes up.
  const shown = current >= 0 ? current : 0
  const step = steps[shown]
  const next = current >= 0 ? steps[current + 1] : undefined
  const callout = pourCallout(step, s.planned_water_mg, seconds)
  const clock = stepClock(seconds)
  const target = s.planned_time_s
  // Saved actual values first, the plan filling the gaps, as on the brew ticket.
  const grind = s.grind_setting ?? s.planned_grind_setting
  const params = [...ticketParams(s), ...(grind ? [{ label: 'Grind', value: grind, planned: s.grind_setting === null }] : [])]

  return (
    <section className="brew-stage" aria-label="Brew timer">
      <header className="brew-stage__head">
        <div>
          <h1 className="brew-stage__title">{s.coffee_name}, {s.recipe_name ?? METHOD_LABELS[s.method]}</h1>
          <div className="brew-stage__meta">{children}</div>
        </div>
        {params.length > 0 && (
          <dl className="brew-stage__params">
            {params.map((p) => (
              <div key={p.label}>
                <dt>{p.label}</dt>
                <dd>{p.value}{p.planned && <span> planned</span>}</dd>
              </div>
            ))}
          </dl>
        )}
        {/* Close the timer view at the save form, keeping its stopwatch and unsaved edits mounted. */}
        <a href="#actual-h" className="brew-stage__close">Close</a>
      </header>

      <div className="brew-stage__main">
        <div className="brew-stage__readout">
          <p className={`timer__clock${clock.length > 4 ? ' timer__clock--long' : ''}`} role="timer" aria-live="off"
            style={{ '--em': figureEm(clock), '--em-narrow': figureEm(clock, 62) } as CSSProperties}>{clock}</p>
          {callout && (
            <div className="brew-stage__pour">
              <p className="brew-stage__lead">
                <span className="brew-stage__action">{callout.lead}</span>
                {step?.instruction && <span className="brew-stage__instruction">{step.instruction}</span>}
              </p>
              {callout.grams && <p className="brew-stage__grams figure-type" style={{ '--em': figureEm(callout.grams) } as CSSProperties}>{callout.grams}</p>}
            </div>
          )}
        </div>
        <PourChart steps={steps} plannedTimeS={target} seconds={seconds} />
        <p className="brew-stage__time">{target === null ? 'No planned time' : `Planned ${stepClock(target)}${seconds === 0 ? '' : seconds <= target ? `, ${stepClock(target - seconds)} to go` : `, ${stepClock(seconds - target)} over`}`}</p>

        {/* Phone only: the next step is in the flow, after the chart. The current step stays
            available to assistive technology without repeating the large pour callout. */}
        {(running || seconds > 0) && current >= 0 && (
          <div ref={(box) => startAtTop(box, current)} className="brew-now" role="region" aria-label="Current step" tabIndex={0}>
            <span className="brew-now__clock figure-type visually-hidden">{clock}</span>
            <span className="brew-now__step visually-hidden">
              <strong>{stepTitle(steps[current])}</strong>
              {steps[current].instruction && <span>{steps[current].instruction}</span>}
            </span>
            {next && (
              <span className="brew-now__next">
                <span className="brew-now__at">{next.start_s === null ? '' : stepClock(next.start_s)}</span>
                <span className="brew-now__step">
                  <span className="visually-hidden">Next step: </span>
                  <strong>{stepTitle(next)}</strong>
                  {next.instruction && <span>{next.instruction}</span>}
                </span>
              </span>
            )}
          </div>
        )}
        <div className="brew-stage__buttons">
          {running
            ? <Button className="brew-stage__go" onClick={onPause}>Pause</Button>
            : <Button className="brew-stage__go" onClick={onStart}>{seconds ? 'Resume' : 'Start'}</Button>}
          <Button onClick={onReset} disabled={seconds === 0 && !running}>Start over</Button>
        </div>
        <button type="button" className="brew-stage__use link" onClick={onUse} disabled={seconds === 0}>Use as brew time</button>
        <p className="brew-stage__note">The timer is optional. You can record a brew without it.</p>
      </div>

      <p className="visually-hidden" aria-live="polite">
        {current >= 0 ? `Now: step ${current + 1}, ${stepTitle(steps[current])}. ${steps[current].instruction ?? ''}` : ''}
      </p>
      {steps.length > 0 && (
        <ol className="brew-stage__steps" aria-label="Steps">
          {steps.map((x, i) => (
            <li key={i} className={i === current ? 'is-current' : undefined} aria-current={i === current ? 'step' : undefined}>
              <span className="brew-stage__at">{x.start_s === null ? '' : stepClock(x.start_s)}</span>
              <span className="brew-stage__step">{stepTitle(x)}</span>
              {x.instruction && <span className="brew-stage__how">{x.instruction}</span>}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
