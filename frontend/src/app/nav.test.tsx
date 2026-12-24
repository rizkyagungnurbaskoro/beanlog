import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { createStaticHandler, createStaticRouter, matchRoutes, StaticRouterProvider } from 'react-router'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from '../auth/auth-context'
import { ToastProvider } from '../components/Toast'
import { routes } from './routes'

const auth = {
  state: { account: { display_name: 'Sample', email: 'sample@example.invalid' }, workspace: { name: 'Sample' } },
} as AuthContextValue

/** Renders the real route table at a URL, lazy pages included. */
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

/** The links of each "Sections" nav (header and bottom bar), as [label, is current]. */
function sectionNavs(html: string): [string, boolean][][] {
  return [...html.matchAll(/<nav[^>]*aria-label="Sections"[^>]*>(.*?)<\/nav>/g)].map(([, inner]) =>
    [...inner.matchAll(/<a ([^>]*)>([^<]*)<\/a>/g)].map(([, attributes, label]) => [label, attributes.includes('aria-current=')]),
  )
}

const CASES: [url: string, section: string][] = [
  ['/', 'Shelf'],
  ['/inventory', 'Shelf'],
  ['/inventory?sort=remaining_weight_mg', 'Shelf'],
  ['/bags/1', 'Shelf'],
  ['/library', 'Coffees'],
  ['/library/new', 'Coffees'],
  ['/coffees/1', 'Coffees'],
  ['/coffees/1/edit', 'Coffees'],
  ['/roasters', 'Coffees'],
  ['/roasters/1', 'Coffees'],
  ['/wishlist', 'Coffees'],
  ['/lab', 'Brew'],
  ['/lab/brews/1', 'Brew'],
  ['/lab/recipes/1/version', 'Brew'],
  ['/journal', 'Taste'],
  ['/journal/cupping/1', 'Taste'],
  ['/explore', 'Taste'],
  ['/explore/1/edit', 'Taste'],
  ['/intelligence', 'Insights'],
  ['/intelligence/spending', 'Insights'],
  // Other spellings the router accepts.
  ['/%69nventory', 'Shelf'],
  ['/Inventory', 'Shelf'],
  ['/library/', 'Coffees'],
  ['/JOURNAL/', 'Taste'],
]

beforeAll(() => {
  // The shell reads the applied theme from <html>; this test has no DOM.
  vi.stubGlobal('document', { documentElement: { getAttribute: () => null } })
})
afterAll(() => {
  vi.unstubAllGlobals()
})

describe('five-section navigation', () => {
  it.each(CASES)('%s renders its page with %s current', async (url, section) => {
    expect(matchRoutes(routes, url)?.at(-1)?.route.path).not.toBe('*')
    const html = await render(url)
    expect(html).not.toContain('This page does not exist')
    expect(html).not.toContain('Something went wrong')

    const navs = sectionNavs(html)
    expect(navs).toHaveLength(2)
    for (const links of navs) {
      expect(links.map(([label]) => label)).toEqual(['Shelf', 'Coffees', 'Brew', 'Taste', 'Insights'])
      expect(links.filter(([, current]) => current).map(([label]) => label)).toEqual([section])
    }
  })

  it.each(['/search', '/account', '/feedback', '/nowhere', '/laboratory', '/inventory/nope', '/library/1/nope'])(
    '%s belongs to no section',
    async (url) => {
      const navs = sectionNavs(await render(url))
      expect(navs).toHaveLength(2)
      for (const links of navs) {
        expect(links).toHaveLength(5)
        expect(links.filter(([, current]) => current)).toEqual([])
      }
    },
  )

  it('keeps search, theme, account and Add coffee in the header', async () => {
    const header = (await render('/library')).match(/<header.*?<\/header>/)?.[0] ?? ''
    for (const name of ['aria-label="Search"', 'aria-label="Theme"', 'aria-label="Account: Sample"', 'aria-label="Add coffee"']) {
      expect(header).toContain(name)
    }
  })

  const searchPanel = (html: string) => html.match(/<div id="search-panel"[^>]*>.*?<\/div>/)?.[0] ?? ''

  it.each(['/search?q=kenya', '/search/?q=kenya', '/SEARCH?q=kenya'])('%s shows the search field with the query', async (url) => {
    const html = await render(url)
    const panel = searchPanel(html)
    expect(html).toContain('aria-expanded="true"')
    expect(panel).not.toContain('hidden=""')
    expect(panel).toContain('value="kenya"')
  })

  it('keeps the closed search field mounted, between its button and the theme', async () => {
    const html = await render('/library')
    expect(searchPanel(html)).toContain('hidden=""')
    expect(html).toContain('aria-expanded="false"')
    const order = ['id="search-toggle"', 'id="search-panel"', 'aria-label="Theme"'].map((part) => html.indexOf(part))
    expect(order).toEqual([...order].sort((a, b) => a - b))
  })

  it.each([
    ['/', ['/inventory']],
    ['/library', ['/roasters', '/wishlist']],
    ['/library/', ['/roasters', '/wishlist']],
    ['/Library', ['/roasters', '/wishlist']],
  ])('%s links to the pages that left the main navigation', async (url, targets) => {
    const html = await render(url)
    for (const target of targets) expect(html).toContain(`href="${target}"`)
  })
})
