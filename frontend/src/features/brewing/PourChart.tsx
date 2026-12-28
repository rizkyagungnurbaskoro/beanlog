// The running brew's cumulative water on the scale, with the same data written as text.
import type { StepRead } from '../../api/brewing'
import { formatGrams } from '../../lib/format'
import { CHART, pourLabels, pourPath } from '../shelf/pour'
import { stepClock } from './brewFormat'
import { stepTitle } from './timerSteps'

type PourPath = NonNullable<ReturnType<typeof pourPath>>

/** The shelf scheduler needs one timed pour. Seed an all-untimed schedule approximately,
    after any timed step that precedes it, and keep the original steps for the text. */
function schedule(steps: StepRead[], plannedTimeS: number | null) {
  const path = pourPath(steps, plannedTimeS)
  if (path) return { path, steps }
  const first = steps.findIndex((step) => step.water_target_mg !== null && step.start_s === null)
  if (first < 0) return { path: null, steps }
  const at = Math.max(0, ...steps.slice(0, first).map((step) => step.start_s ?? 0))
  const approximateSteps = steps.map((step, i) => i === first ? { ...step, start_s: at } : step)
  const approximatePath = pourPath(approximateSteps, plannedTimeS)
  return { path: approximatePath ? { ...approximatePath, approximate: true } : null, steps: approximateSteps }
}

/** The shelf label geometry, used here only after saved pour labels have their rows. */
function placed(left: number, text: string) {
  const width = text.length * CHART.char + CHART.pad
  const x = (left / 100) * CHART.width
  const end = x + width > CHART.width
  return { left, text, end, from: end ? x - width : x, to: end ? x : x + width }
}

/** Cut the planned area at elapsed time, interpolating the pour in progress. */
function elapsedArea(path: PourPath, seconds: number) {
  const at = Math.max(0, Math.min(seconds, path.end))
  const profile = path.points.split(' ').slice(1, -1).map((pair) => {
    const [x, y] = pair.split(',').map(Number)
    return { x, y }
  })
  const elapsed: typeof profile = []
  let y = path.top
  for (const [i, point] of profile.entries()) {
    if (point.x > at) break
    elapsed.push(point)
    y = point.y
    const next = profile[i + 1]
    if (next && at <= next.x) {
      const progress = next.x === point.x ? 1 : (at - point.x) / (next.x - point.x)
      y = point.y + (next.y - point.y) * progress
      break
    }
  }
  const points = [{ x: 0, y: path.top }, ...elapsed, { x: at, y }, { x: at, y: path.top }]
    .map((p) => `${Number(p.x.toFixed(2))},${Number(p.y.toFixed(2))}`).join(' ')
  return { at, points, waterMg: Math.max(0, Math.round(path.top - y)) }
}

export function PourChart({ steps, plannedTimeS, seconds }: {
  steps: StepRead[]
  plannedTimeS: number | null
  seconds: number
}) {
  const scheduled = schedule(steps, plannedTimeS)
  const path = scheduled.path
  if (!path) return null
  const elapsed = elapsedArea(path, seconds)
  const now = formatGrams(elapsed.waterMg)
  const ordinaryLabels = pourLabels(scheduled.steps, path.end, path.top, path.finish)
  const labels = ordinaryLabels.times.map((label) => ({ ...label, detail: false }))
  // Saved pours and the finish keep their rows. Untargeted details use only space left
  // over, and never change the phone labels that are shown without them.
  for (const step of steps) {
    if (step.start_s === null || step.water_target_mg !== null) continue
    const text = stepClock(step.start_s)
    if (labels.some((label) => label.text === text)) continue
    const candidate = placed((step.start_s / path.end) * 100, text)
    const row = [0, 1].find((candidateRow) => !labels.some((label) => label.row === candidateRow && candidate.from < label.to && label.from < candidate.to))
    if (row !== undefined) labels.push({ ...candidate, row, detail: true })
  }
  labels.sort((a, b) => a.left - b.left)
  const marker = (elapsed.at / path.end) * 100

  return (
    <div className="brew-pour" role="group" aria-label="Cumulative pour chart">
      <div className="brew-pour__plot" aria-hidden="true">
        <svg className="brew-pour__chart" viewBox={`0 0 ${path.end} ${path.top}`} preserveAspectRatio="none" focusable="false">
          <polygon className="brew-pour__plan" points={path.points} />
          <polygon className="brew-pour__elapsed" points={elapsed.points} />
        </svg>
        <span className={`brew-pour__marker${marker > 85 ? ' brew-pour__marker--end' : ''}`} style={{ left: `${marker}%` }}>
          <span className="brew-pour__now">{`${now} ${path.approximate ? 'estimated' : 'by now'}`}</span>
        </span>
        {labels.map((label) => (
          <span key={label.text} style={{ left: `${label.left}%` }}
            className={`brew-pour__time${label.end ? ' brew-pour__time--end' : ''}${label.row ? ' brew-pour__time--low' : ''}${label.detail ? ' brew-pour__time--detail' : ''}`}>
            {label.text}
          </span>
        ))}
      </div>
      <div className="visually-hidden">
        <p>{`At ${stepClock(seconds)}, ${path.approximate ? 'approximately ' : ''}${now} cumulative water${path.approximate ? ' on the estimated schedule' : ''}.`}</p>
        <ol aria-label="Pour schedule as text">
          {steps.map((step) => (
            <li key={step.position}>
              {`${step.start_s === null ? 'Untimed' : stepClock(step.start_s)} ${stepTitle(step)}${step.instruction ? `. ${step.instruction}` : ''}`}
            </li>
          ))}
        </ol>
      </div>
      {path.approximate && <p className="brew-pour__approximate">Approximate schedule: untimed pours do not advance the target or confirm grams.</p>}
    </div>
  )
}
