import { useState } from 'react'
import type { BagInput } from '../../api/types'
import { formatGrams, parseGramsToMg, priceProblem, todayISO } from '../../lib/format'

export const MAX_G = 50_000
export type Errors = Record<string, string | undefined>

export function hasErrors(errors: Errors): boolean {
  return Object.values(errors).some(Boolean)
}

export function gramsError(raw: string, { allowZero = false, max = MAX_G * 1000 } = {}): string | undefined {
  if (!raw.trim()) return 'Enter an amount in grams.'
  const mg = parseGramsToMg(raw)
  if (mg === null) return raw.includes(',') ? 'Use a dot for decimals and no thousands separator, e.g. 1000 or 18.5.' : 'Use grams, e.g. 18 or 18.5 (up to 3 decimals).'
  if (!allowZero && mg === 0) return 'Must be more than 0 g.'
  if (mg > max) return `At most ${formatGrams(max)}.`
  return undefined
}

export interface BagFields {
  weight: string
  purchased_on: string
  roast_date: string
  opened_on: string
  rest_days: string
  price: string
  currency: string
  notes: string
}

export function bagFieldErrors(v: BagFields, { requireWeight }: { requireWeight: boolean }): Errors {
  const today = todayISO()
  const e: Errors = {}
  if (requireWeight) e.weight = gramsError(v.weight)
  if (v.roast_date && v.roast_date > today) e.roast_date = 'The roast date cannot be in the future.'
  if (v.purchased_on && v.purchased_on > today) e.purchased_on = 'The purchase date cannot be in the future.'
  if (v.opened_on && v.roast_date && v.opened_on < v.roast_date) e.opened_on = 'A bag cannot be opened before it was roasted.'
  if (v.rest_days && !/^\d{1,3}$/.test(v.rest_days)) e.rest_days = 'Whole days, 0–365.'
  else if (v.rest_days && Number(v.rest_days) > 365) e.rest_days = 'Whole days, 0–365.'
  if (v.price && !v.currency) e.currency = 'Choose the currency of the price.'
  if (v.currency && !v.price) e.price = 'Enter the price, or clear the currency.'
  if (v.price && v.currency) e.price = priceProblem(v.price.trim(), v.currency) ?? undefined
  return e
}

export const opt = (s: string) => (s.trim() ? s.trim() : null)

export function bagInputFrom(v: BagFields): BagInput {
  return {
    purchased_on: v.purchased_on || null,
    roast_date: v.roast_date || null,
    opened_on: v.opened_on || null,
    rest_days: v.rest_days ? Number(v.rest_days) : null,
    price: opt(v.price),
    currency: v.currency || null,
    notes: opt(v.notes),
  }
}

export const emptyBagFields = (): BagFields => ({
  weight: '', purchased_on: todayISO(), roast_date: '', opened_on: '', rest_days: '', price: '', currency: '', notes: '',
})

/** Shared by the bag dialog and coffee registration. */
export function useBagFields(initial: BagFields = emptyBagFields()) {
  const [values, setValues] = useState(initial)
  return { values, set: (patch: Partial<BagFields>) => setValues((v) => ({ ...v, ...patch })), reset: () => setValues(initial) }
}
