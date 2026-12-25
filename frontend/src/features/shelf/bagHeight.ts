/** Full-size bag by purchased weight: [grams, height, width] in px. */
const SIZES = [
  [100, 160, 80],
  [200, 215, 96],
  [250, 240, 102],
  [340, 255, 106],
  [500, 300, 114],
  [1000, 370, 120],
] as const

/** Used when the purchased weight is missing or zero. */
const DEFAULT_GRAMS = 250

/** Full height and width of a bag; in-between weights are interpolated, others clamped. */
export function bagSize(purchasedMg: number | null | undefined): { height: number; width: number } {
  const grams = isWeight(purchasedMg) ? purchasedMg / 1000 : DEFAULT_GRAMS
  const above = SIZES.findIndex(([g]) => g >= grams)
  if (above === 0) return { height: SIZES[0][1], width: SIZES[0][2] }
  if (above === -1) return { height: SIZES[SIZES.length - 1][1], width: SIZES[SIZES.length - 1][2] }
  const [g0, h0, w0] = SIZES[above - 1]
  const [g1, h1, w1] = SIZES[above]
  const t = (grams - g0) / (g1 - g0)
  return { height: Math.round(h0 + t * (h1 - h0)), width: Math.round(w0 + t * (w1 - w0)) }
}

function isWeight(mg: number | null | undefined): mg is number {
  return typeof mg === 'number' && Number.isFinite(mg) && mg > 0
}

/**
 * A bag is as tall as what is left in it: full × (0.24 + 0.76 × left / bought).
 * The ratio is held to 0..1. Without a purchased weight there is no ratio, so
 * the bag is drawn full rather than claimed to be empty.
 */
export function bagHeight(
  fullHeight: number,
  leftMg: number | null | undefined,
  boughtMg: number | null | undefined,
): number {
  let ratio = 1
  if (isWeight(boughtMg)) ratio = isWeight(leftMg) ? Math.min(1, leftMg / boughtMg) : 0
  return Math.round(fullHeight * (0.24 + 0.76 * ratio))
}

/** The height of the whole bag in a coffee page's header. */
export const PORTRAIT_HEIGHT = 360

/** Its width there, in the proportions of its drawn size. */
export function portraitWidth(purchasedMg: number | null | undefined): number {
  const size = bagSize(purchasedMg)
  return Math.round((PORTRAIT_HEIGHT * size.width) / size.height)
}
