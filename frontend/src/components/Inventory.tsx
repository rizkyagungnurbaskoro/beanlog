import type { Bag, Freshness } from '../api/types'
import { formatGrams } from '../lib/format'
import { freshnessSummary, lifecycleLabel, packagingLabel, remainingFraction, restState } from '../lib/freshness'

export type StatusKind = 'resting' | 'ready' | 'unknown' | 'active' | 'finished' | 'cancelled' | 'neutral'

export function StatusMark({ kind, children }: { kind: StatusKind; children: string }) {
  return <span className={`status status--${kind}`}>{children}</span>
}

export function LifecycleMark({ bag }: { bag: Pick<Bag, 'status'> }) {
  return <StatusMark kind={bag.status}>{lifecycleLabel(bag)}</StatusMark>
}

export function PackagingText({ bag }: { bag: Pick<Bag, 'opening_state' | 'opened_on'> }) {
  return <span className="muted">{packagingLabel(bag)}</span>
}

export function FreshnessMark({ freshness, roastDate }: { freshness: Freshness; roastDate: string | null }) {
  const state = restState(freshness)
  const { label } = freshnessSummary(freshness, roastDate)
  return <StatusMark kind={state === 'unknown' ? 'unknown' : state}>{label}</StatusMark>
}

/** Days since roast against the owner's preferred rest. Text is always present; the line is decoration. */
export function RestLine({ freshness, roastDate }: { freshness: Freshness; roastDate: string | null }) {
  const state = restState(freshness)
  const { detail } = freshnessSummary(freshness, roastDate)
  const rest = freshness.effective_rest_days
  const days = freshness.days_since_roast
  const showLine = state !== 'unknown' && rest !== null && days !== null
  const span = showLine ? Math.max(rest * 2, days, 1) : 1
  return (
    <div className="restline" data-state={state}>
      <div className="restline__text">
        <FreshnessMark freshness={freshness} roastDate={roastDate} />
        <span>{detail.replaceAll(' · ', ', ')}</span>
      </div>
      {showLine && (
        <div className="restline__track" aria-hidden="true">
          <div className="restline__fill" style={{ width: `${Math.min(100, (days / span) * 100)}%` }} />
          <div className="restline__tick" style={{ left: `${(rest / span) * 100}%` }} />
        </div>
      )}
    </div>
  )
}

export function StockMeter({ bag, lowFraction = 0.25 }: { bag: Pick<Bag, 'remaining_weight_mg' | 'purchased_weight_mg'>; lowFraction?: number }) {
  const fraction = remainingFraction(bag)
  return (
    <div className="meter" data-low={fraction > 0 && fraction <= lowFraction} aria-hidden="true">
      <div className="meter__fill" style={{ width: `${fraction * 100}%` }} />
    </div>
  )
}

export function Remaining({ bag }: { bag: Pick<Bag, 'remaining_weight_mg' | 'purchased_weight_mg'> }) {
  return (
    <span className="num">
      <strong>{formatGrams(bag.remaining_weight_mg)}</strong>
      <span className="muted"> of {formatGrams(bag.purchased_weight_mg)}</span>
    </span>
  )
}
