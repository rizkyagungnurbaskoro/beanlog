import { bagFieldErrors, type BagFields, type Errors } from '../inventory/bagFields'
import { flavourFamily, type FlavourFamily } from '../shelf/flavourFamily'
import { validateCoffee, type CoffeeErrors, type CoffeeValues } from './coffeeValues'

/**
 * There is no "I bought a bag" switch: filling in anything about a bag means there is one.
 * The purchase date starts as today, so only a changed date counts.
 */
export function wantsBag(v: BagFields, startingPurchaseDate: string): boolean {
  return [v.weight, v.roast_date, v.opened_on, v.rest_days, v.price, v.currency, v.notes].some((x) => x.trim() !== '')
    || (v.purchased_on !== '' && v.purchased_on !== startingPurchaseDate)
}

export function bagProblems(v: BagFields): Errors {
  const e = bagFieldErrors(v, { requireWeight: true })
  const weight = v.weight.trim()
  if (!weight) e.weight = 'Enter the grams in the bag, such as 200.'
  // Numbers the shared message can explain (a decimal comma, too many digits) keep it.
  else if (Number.isNaN(Number(weight)) && !weight.includes(',')) e.weight = 'Enter grams as a number, such as 200.'
  return e
}

export function coffeeProblems(v: CoffeeValues, newRoasterName: string): CoffeeErrors {
  const e = validateCoffee(v)
  if (!v.name.trim()) e.name = 'Enter the name printed on the bag.'
  if (v.roaster_id === 'new' && !newRoasterName.trim()) e.new_roaster_name = 'Name the new roaster, or choose an existing one.'
  return e
}

const COUNTS = ['One thing', 'Two things', 'Three things', 'Four things', 'Five things']

export function headline(problems: number): string {
  if (problems === 0) return 'Write the bag label'
  return `${COUNTS[problems - 1] ?? `${problems} things`} to fix`
}

const FAMILY_WORDS: Record<Exclude<FlavourFamily, 'none'>, string> = {
  floral: 'floral', citrus: 'citrus', orchard: 'orchard fruit', berry: 'berry', dried: 'dried fruit',
  sugar: 'sugary', cocoa: 'cocoa', spice: 'spiced',
}

/** The notes as they will be saved, counting one still being typed. */
export function previewNotes(notes: string[], draft: string): string[] {
  if (notes.length) return notes
  const typing = draft.split(',')[0].trim().replace(/\s+/g, ' ')
  return typing ? [typing] : []
}

export function noteCaption(first: string | undefined): string {
  const rule = 'The first note decides the bag colour.'
  if (!first) return rule
  const family = flavourFamily(first)
  const name = first.charAt(0).toUpperCase() + first.slice(1)
  return family === 'none'
    ? `${rule} ${name} has no colour yet, so this one stays plain.`
    : `${rule} ${name} makes this one ${FAMILY_WORDS[family]}.`
}
