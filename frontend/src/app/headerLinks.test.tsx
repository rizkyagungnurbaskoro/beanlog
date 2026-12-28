import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { createStaticHandler, createStaticRouter, StaticRouterProvider } from 'react-router'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from '../auth/auth-context'
import { ToastProvider } from '../components/Toast'
import { cssRules, declared } from '../features/shelf/cssRules.testutil'
import { routes } from './routes'

const auth = {
  state: { account: { display_name: 'Sample', email: 'sample@example.invalid' }, workspace: { name: 'Sample' } },
} as AuthContextValue

async function render(url: string): Promise<string> {
  const handler = createStaticHandler(routes)
  const context = await handler.query(new Request(`http://localhost${url}`))
  if (context instanceof Response) throw new Error(`${url} redirected`)
  const router = createStaticRouter(handler.dataRoutes, context)
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <AuthContext.Provider value={auth}>
        <ToastProvider>
          <StaticRouterProvider router={router} context={context} hydrate={false} />
        </ToastProvider>
      </AuthContext.Provider>
    </QueryClientProvider>,
  )
}

function pageHeader(html: string, className: string) {
  const start = html.indexOf(`<header class="${className}">`)
  expect(start, `header.${className}`).toBeGreaterThanOrEqual(0)
  const end = html.indexOf('</header>', start)
  return { markup: html.slice(start, end), after: html.slice(end + '</header>'.length) }
}

function navLinks(nav: string) {
  return [...nav.matchAll(/<a ([^>]*)>([^<]*)<\/a>/g)].map(([, attributes, label]) => ({
    label,
    href: attributes.match(/href="([^"]*)"/)?.[1],
    current: attributes.includes('aria-current="page"'),
  }))
}

const SHELF_LINKS = [['Overview', '/'], ['Inventory', '/inventory']] as const
const CASES = [
  { url: '/', header: 'shelf-band__head', label: 'Shelf pages', links: SHELF_LINKS, current: 'Overview' },
  { url: '/inventory', header: 'shelf-band__head', label: 'Shelf pages', links: SHELF_LINKS, current: 'Inventory' },
  {
    url: '/library', header: 'coffees__head', label: 'Coffee pages', current: 'Library',
    links: [['Library', '/library'], ['Roasters', '/roasters'], ['Wishlist', '/wishlist']] as const,
  },
  {
    url: '/journal', header: 'taste-band__head', label: 'Sensory Journal', current: 'Journal',
    links: [['Journal', '/journal'], ['Add tasting', '/journal/new'], ['Cupping', '/journal/cupping'], ['Compare', '/journal/compare'], ['Exploration', '/explore']] as const,
  },
  {
    url: '/intelligence', header: 'page-header', label: 'Intelligence', current: 'Overview',
    links: [['Overview', '/intelligence'], ['Taste DNA', '/intelligence/taste'], ['Recommendations', '/intelligence/recommendations'], ['Brewing', '/intelligence/brewing'], ['Spending', '/intelligence/spending'], ['Inventory', '/intelligence/inventory'], ['Exploration', '/intelligence/exploration']] as const,
  },
]

beforeAll(() => {
  // The shell reads the applied theme from <html>; this test has no DOM.
  vi.stubGlobal('document', { documentElement: { getAttribute: () => null } })
})
afterAll(() => {
  vi.unstubAllGlobals()
})

describe('headerLinks', () => {
  it.each(CASES)('$url keeps every secondary link in the page header', async ({ url, header, label, links, current }) => {
    const html = await render(url)
    const head = pageHeader(html, header)
    const nav = head.markup.match(new RegExp(`<nav[^>]*aria-label="${label}"[^>]*>[\\s\\S]*?</nav>`))?.[0]
    expect(nav).toBeDefined()
    expect(html.match(new RegExp(`aria-label="${label}"`, 'g'))).toHaveLength(1)
    expect(head.after).not.toMatch(/^<nav class="sub-nav/)
    expect(html).not.toContain('class="sub-nav section-pages"')

    const actual = navLinks(nav!)
    expect(actual.map(({ label, href }) => [label, href])).toEqual(links)
    expect(actual.filter((link) => link.current).map((link) => link.label)).toEqual([current])
  })

  it.each([
    { url: '/roasters', current: 'Roasters' },
    { url: '/wishlist', current: 'Wishlist' },
  ])('$url keeps the Coffees links and marks itself', async ({ url, current }) => {
    const html = await render(url)
    const nav = html.match(/<nav[^>]*aria-label="Coffee pages"[^>]*>[\s\S]*?<\/nav>/)?.[0]
    expect(nav).toBeDefined()
    const actual = navLinks(nav!)
    expect(actual.map((link) => link.href)).toEqual(['/library', '/roasters', '/wishlist'])
    expect(actual.filter((link) => link.current).map((link) => link.label)).toEqual([current])
    expect(declared(await cssRules('../../app/shell.css'), '.section-pages a')).toContain('min-height: var(--tap);')
  })

  it.each([
    { file: '../../app/shell.css', header: '.page-header:has(.page-header__links)' },
    { file: 'shelf.css', header: '.shelf-band__head' },
    { file: '../sensory/sensory.css', header: '.taste-band__head' },
  ])('$header keeps its links beside the headline on desktop', async ({ file, header }) => {
    expect(declared(await cssRules(file), header)).toContain('flex-wrap: nowrap;')
  })

  it('drops the Insights divider and second gap', async () => {
    const rule = declared(await cssRules('../../app/shell.css'), '.page-header:has(.page-header__links)')
    expect(rule).toContain('border-bottom: 0;')
    expect(rule).toContain('padding-bottom: 0;')
  })

  it('keeps every header link at least 44px high, including when it wraps at phone width', async () => {
    const shell = await cssRules('../../app/shell.css')
    const linkRule = declared(shell, '.page-header__links a')
    expect(linkRule).toContain('min-height: var(--tap);')
    expect(declared(shell, '.page-header__links')).toContain('max-width: 100%;')
    const tokens = await cssRules('../../styles/tokens.css')
    expect(tokens.some((rule) => rule.selectors.includes(':root') && rule.body.includes('--tap: 44px;'))).toBe(true)
  })
})
