/**
 * The five sections of the app and the URLs that belong to each. Routes kept
 * their old addresses, so the current section is worked out from the path, not
 * from the link's own target.
 */
export const SECTIONS = [
  { to: '/', label: 'Shelf', roots: ['', 'inventory', 'bags'] },
  { to: '/library', label: 'Coffees', roots: ['library', 'coffees', 'roasters', 'wishlist'] },
  { to: '/lab', label: 'Brew', roots: ['lab'] },
  { to: '/journal', label: 'Taste', roots: ['journal', 'explore'] },
  { to: '/intelligence', label: 'Insights', roots: ['intelligence'] },
] as const

export type Section = (typeof SECTIONS)[number]

/**
 * Takes the matched route's pattern, never the raw URL. Search, account and
 * the not-found route ('*') belong to no section.
 */
export function sectionFor(routePath: string): Section | undefined {
  const root = routePath.split('/')[1]
  if (root === undefined) return undefined
  return SECTIONS.find((section) => (section.roots as readonly string[]).includes(root))
}

/** Secondary pages stay in the header of the section's own list page. */
export const SHELF_PAGES = {
  label: 'Shelf pages',
  links: [
    { to: '/', label: 'Overview' },
    { to: '/inventory', label: 'Inventory' },
  ],
} as const

export const COFFEE_PAGES = {
  label: 'Coffee pages',
  links: [
    { to: '/library', label: 'Library' },
    { to: '/roasters', label: 'Roasters' },
    { to: '/wishlist', label: 'Wishlist' },
  ],
} as const
