export type RoastToken =
  | '--roast-light'
  | '--roast-medium-light'
  | '--roast-medium'
  | '--roast-medium-dark'
  | '--roast-dark'

/** Map recorded roast vocabulary to an artwork field token, never guessing unknown roasts. */
export function roastTone(roastLevel: string | null | undefined): RoastToken | null {
  const normalized = roastLevel?.trim().toLowerCase().replace(/[\s-]+/g, '-')
  switch (normalized) {
    case 'light':
      return '--roast-light'
    case 'medium-light':
      return '--roast-medium-light'
    case 'medium':
      return '--roast-medium'
    case 'medium-dark':
      return '--roast-medium-dark'
    case 'dark':
      return '--roast-dark'
    default:
      return null
  }
}
