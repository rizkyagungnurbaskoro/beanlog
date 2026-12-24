// What a brew leaves in the bag. Integer milligrams, as the API sends them.

export type BrewRemaining =
  /** The bag's weight is missing: nothing can be said. */
  | { kind: 'unknown' }
  /** No usable dose yet. */
  | { kind: 'no-dose'; nowMg: number }
  /** The dose is larger than what is left. Never shown as a negative weight. */
  | { kind: 'short'; nowMg: number; shortMg: number }
  | { kind: 'ok'; nowMg: number; afterMg: number; brewsLeft: number }

const isMg = (v: number | null | undefined): v is number => typeof v === 'number' && Number.isFinite(v) && v >= 0

export function brewRemaining(leftMg: number | null | undefined, doseMg: number | null | undefined): BrewRemaining {
  if (!isMg(leftMg)) return { kind: 'unknown' }
  if (!isMg(doseMg) || doseMg === 0) return { kind: 'no-dose', nowMg: leftMg }
  if (doseMg > leftMg) return { kind: 'short', nowMg: leftMg, shortMg: doseMg - leftMg }
  const afterMg = leftMg - doseMg
  return { kind: 'ok', nowMg: leftMg, afterMg, brewsLeft: Math.floor(afterMg / doseMg) }
}

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve']

export function brewsLeftLine(brewsLeft: number, dose: string): string {
  if (brewsLeft === 0) return `Not enough for another brew at ${dose}.`
  return `Enough for ${WORDS[brewsLeft] ?? brewsLeft} more ${brewsLeft === 1 ? 'brew' : 'brews'} at ${dose}.`
}
