import { useQuery } from '@tanstack/react-query'
import { recipes, type Version } from '../../api/brewing'
import { ErrorState } from '../../components/States'
import { clock, pourLabels, pourPath, recipeLine, stepLine } from './pour'

function Schedule({ version }: { version: Version }) {
  const path = pourPath(version.steps, version.target_time_s)
  // Without a chart it is the saved target, or a later saved step: never a finish before one.
  const target = version.target_time_s
  const finish = path ? path.finish : target === null ? null : Math.max(target, ...version.steps.map((s) => s.start_s ?? 0))
  const labels = path && pourLabels(version.steps, path.end, path.top, path.finish)
  const edge = (name: string, end: boolean) => (end ? `${name} ${name}--end` : name)
  return (
    <>
      {path && labels && (
        // Focusable so a keyboard can scroll it where it does not fit. What it draws is
        // hidden from screen readers: the list below says the same in words.
        <div className="pour" role="group" aria-label="Pour chart" tabIndex={0}>
          <div className="pour__plot" aria-hidden="true">
            <svg className="pour-chart" viewBox={`0 0 ${path.end} ${path.top}`} preserveAspectRatio="none">
              <polygon points={path.points} />
            </svg>
            {labels.weights.map((w) => (
              <span key={w.key} className={edge('pour__weight', w.end)} style={{ left: `${w.left}%`, bottom: `${w.bottom}%` }}>
                {w.text}
              </span>
            ))}
            {labels.times.map((t) => (
              <span key={t.text} className={`${edge('pour__time', t.end)}${t.row ? ' pour__time--low' : ''}`} style={{ left: `${t.left}%` }}>
                {t.text}
              </span>
            ))}
          </div>
        </div>
      )}
      {path?.approximate && <p className="muted">A pour with no saved time is placed roughly on the chart.</p>}
      {version.steps.length > 0 && (
        <ol className="pour-steps" aria-label="Pour schedule">
          {version.steps.map((step) => (
            <li key={step.position}>{stepLine(step)}</li>
          ))}
        </ol>
      )}
      {finish !== null && <p className="muted">Finish at {clock(finish)}.</p>}
      <p className="next-brew__recipe">{recipeLine(version)}</p>
    </>
  )
}

/** The suggested recipe: its pours over time and what to weigh, heat and grind. */
export function PourSchedule({ versionId, label }: { versionId: number; label: string }) {
  const q = useQuery({
    queryKey: ['recipe-version', versionId],
    queryFn: () => recipes.version(versionId),
    networkMode: 'always',
  })
  return (
    <>
      <p className="muted">Recipe: {label}</p>
      {q.data ? (
        <Schedule version={q.data} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} title="The pour schedule didn’t load" />
      ) : null}
    </>
  )
}
