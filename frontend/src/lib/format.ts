// Display and input conversion. Exact: weights are integer milligrams and prices
// decimal strings; no floating-point arithmetic is used for either.

const MG_PER_G = 1000

function groupThousands(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
}

/** 212350 → "212.35 g"; 250000 → "250 g"; 1250000 → "1,250 g". */
export function formatGrams(mg: number, { unit = true }: { unit?: boolean } = {}): string {
  const sign = mg < 0 ? '−' : ''
  const abs = Math.abs(Math.trunc(mg))
  const whole = Math.floor(abs / MG_PER_G)
  const frac = abs % MG_PER_G
  const fraction = frac === 0 ? '' : '.' + String(frac).padStart(3, '0').replace(/0+$/, '')
  return `${sign}${groupThousands(String(whole))}${fraction}${unit ? ' g' : ''}`
}

/** Signed ledger delta: "+250 g", "−18 g". */
export function formatDelta(mg: number): string {
  return mg > 0 ? `+${formatGrams(mg)}` : formatGrams(mg)
}

// A dot is the only decimal separator: "1,000" is ambiguous (1 g or 1 kg) and is rejected.
const GRAMS_INPUT = /^\s*(\d{1,6})(?:\.(\d{1,3}))?\s*$/

/** Parse a gram amount typed by the user ("18", "18.5") to exact milligrams. */
export function parseGramsToMg(input: string): number | null {
  const match = GRAMS_INPUT.exec(input)
  if (!match) return null
  const whole = Number(match[1])
  const frac = Number((match[2] ?? '').padEnd(3, '0') || '0')
  return whole * MG_PER_G + frac
}

/** Signed variant for adjustments and corrections: "-12.5", "+3". */
export function parseSignedGramsToMg(input: string): number | null {
  const trimmed = input.trim().replace('−', '-')
  const negative = trimmed.startsWith('-')
  const body = trimmed.replace(/^[+-]/, '')
  const mg = parseGramsToMg(body)
  if (mg === null) return null
  return negative ? -mg : mg
}

export function mgToGramsInput(mg: number): string {
  return formatGrams(mg, { unit: false }).replace(/,/g, '')
}

// --- money ---------------------------------------------------------------------

/** ISO 4217 exponents accepted by the backend (backend/app/inventory/money.py). */
export const CURRENCY_EXPONENTS: Record<string, number> = {
  USD: 2, EUR: 2, GBP: 2, MYR: 2, IDR: 2, SGD: 2, THB: 2, AUD: 2, CAD: 2, NZD: 2, CHF: 2,
  CNY: 2, HKD: 2, TWD: 2, INR: 2, PHP: 2, AED: 2, SAR: 2,
  JPY: 0, KRW: 0, VND: 0,
  KWD: 3, BHD: 3, OMR: 3, JOD: 3, TND: 3,
}
export const CURRENCIES = Object.keys(CURRENCY_EXPONENTS).sort()

/** "150000.00" + "IDR" → "IDR 150,000.00" (exactly the stored precision). */
export function formatMoney(price: string | null, currency: string | null): string | null {
  if (price === null || currency === null) return null
  const [whole, fraction] = price.split('.')
  return `${currency} ${groupThousands(whole)}${fraction ? '.' + fraction : ''}`
}

/** Client-side check mirroring the backend: plain decimal, at most the currency's decimals. */
export function priceProblem(price: string, currency: string): string | null {
  if (!(currency in CURRENCY_EXPONENTS)) return 'Choose a supported currency.'
  if (!/^\d{1,15}(\.\d{1,3})?$/.test(price)) return 'Use a plain number such as 18.50 (no symbols or separators).'
  const decimals = price.split('.')[1]?.length ?? 0
  const allowed = CURRENCY_EXPONENTS[currency]
  if (decimals > allowed) {
    return allowed === 0 ? `${currency} has no decimal places.` : `${currency} allows at most ${allowed} decimal places.`
  }
  return null
}

// --- dates ---------------------------------------------------------------------

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** Calendar date without timezone conversion: "2026-11-05" → "5 Nov 2026". */
export function formatDate(iso: string | null, { year = true }: { year?: boolean } = {}): string {
  if (!iso) return '—'
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  if (!y || !m || !d) return iso
  return year ? `${d} ${MONTHS[m - 1]} ${y}` : `${d} ${MONTHS[m - 1]}`
}

/** Timestamp in the viewer's local time: "29 Nov 2026, 14:05". */
export function formatDateTime(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(date)
}

/** Compact timestamp for tables: "29 Nov, 14:05" (year shown only if not the current year). */
export function formatShortDateTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
    hour: '2-digit', minute: '2-digit',
  }).format(date)
}

/** Today's date in the browser's timezone as YYYY-MM-DD. */
export function todayISO(now: Date = new Date()): string {
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

// --- catalogue -------------------------------------------------------------------

export function catalogueNumber(id: number): string {
  return `No. ${String(id).padStart(3, '0')}`
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

export function origin(c: { country: string | null; region: string | null }): string | null {
  return [c.country, c.region].filter(Boolean).join(' · ') || null
}

export function altitude(min: number | null, max: number | null): string | null {
  if (min === null && max === null) return null
  if (min !== null && max !== null && min !== max) return `${groupThousands(String(min))}–${groupThousands(String(max))} m`
  return `${groupThousands(String(min ?? max))} m`
}
