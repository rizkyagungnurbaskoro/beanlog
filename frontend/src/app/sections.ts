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

/**
 * List pages that nothing else links to reliably. The shell offers them on the
 * section's own list pages; Brew, Taste and Insights have their own sub-nav.
 */
export const SECTION_PAGES = [
  {
    label: 'Shelf pages',
    links: [
      { to: '/', label: 'Overview' },
      { to: '/inventory', label: 'Inventory' },
    ],
  },
  {
    label: 'Coffee pages',
    links: [
      { to: '/library', label: 'Library' },
      { to: '/roasters', label: 'Roasters' },
      { to: '/wishlist', label: 'Wishlist' },
    ],
  },
] as const
