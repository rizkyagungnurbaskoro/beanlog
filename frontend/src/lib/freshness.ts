import type { Bag, Freshness } from '../api/types'
import { formatDate } from './format'

export type RestState = 'resting' | 'ready' | 'unknown'

export function restState(f: Freshness): RestState {
  if (f.rest_period_reached === null) return 'unknown'
  return f.rest_period_reached ? 'ready' : 'resting'
}

/** Freshness copy: the owner's own preference, never a rule about quality. */
export function freshnessSummary(f: Freshness, roastDate: string | null): { label: string; detail: string } {
  const state = restState(f)
  const pref = f.effective_rest_days === null ? null : `your ${f.effective_rest_days}-day preference`
  if (state === 'resting') {
    return { label: 'Resting', detail: `Ready from ${formatDate(f.ready_from, { year: false })} (${pref})` }
  }
  if (state === 'ready') {
    return {
      label: 'Rest period reached',
      detail: `Day ${f.days_since_roast} since roast · ${pref}`,
    }
  }
  if (roastDate === null) return { label: 'Freshness unknown', detail: 'No roast date recorded' }
  return {
    label: 'No resting preference',
    detail: `Day ${f.days_since_roast} since roast · set rest days to track readiness`,
  }
}

export function lifecycleLabel(bag: Pick<Bag, 'status'>): string {
  return bag.status === 'active' ? 'Active' : bag.status === 'finished' ? 'Finished' : 'Cancelled'
}

export function packagingLabel(bag: Pick<Bag, 'opening_state' | 'opened_on'>): string {
  if (bag.opening_state === 'opened') return `Opened ${formatDate(bag.opened_on, { year: false })}`
  if (bag.opening_state === 'opened_date_unknown') return 'Opened (date not recorded)'
  return 'Unopened'
}

/** Fraction of the bag still left, 0..1. */
export function remainingFraction(bag: Pick<Bag, 'remaining_weight_mg' | 'purchased_weight_mg'>): number {
  if (bag.purchased_weight_mg <= 0) return 0
  return Math.max(0, Math.min(1, bag.remaining_weight_mg / bag.purchased_weight_mg))
}
