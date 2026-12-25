import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Coffee } from '../../api/types'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { IntelOverviewPage } from './Pages'
import { roastScores, scoredCoffeesQuery } from './roastScores'

let next = 0
function coffee(roast: string | null, score: number | null, ...notes: string[]): Coffee {
  const id = ++next
  return {
    id,
    name: `Coffee ${id}`,
    roast_level: roast,
    enjoyment_rating: score,
    tasting_notes: notes.map((note, position) => ({ id: position, note, position })),
  } as Coffee
}
const three = (roast: string, scores: number[], ...notes: string[]) => scores.map((s) => coffee(roast, s, ...notes))

const PICTURE = [
  ...three('light', [10, 9, 8], 'jasmine'),
  ...three('Medium light', [9, 8, 7], 'honey'),
  ...three('medium', [7, 7, 6], 'cocoa'),
]

function page(list: Coffee[]): string {
  const client = new QueryClient()
  client.setQueryData(scoredCoffeesQuery.queryKey, list)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/intelligence']}>
        <IntelOverviewPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('scores by roast', () => {
  it('states the lean and calls the sample small at three coffees per roast', () => {
    const html = page(PICTURE)
    expect(html).toContain('<h1>You score lighter roasts higher</h1>')
    expect(html).toContain('Three per roast is a small sample, so read it as a lean.')
    for (const average of ['9.0', '8.0', '6.7']) expect(html).toContain(`average ${average}`)
    expect(html).toContain('var(--roast-medium-light)')
    expect(html).toContain('Among coffees you scored, floral notes only appear at 8 or higher')
    expect(html).not.toContain('page-header__eyebrow')
  })

  it('limits the notes headline to scored coffees when an unscored one shares the family', () => {
    const model = roastScores([...PICTURE, coffee('light', null, 'hibiscus')])
    expect(model.notes.title).toBe('Among coffees you scored, floral notes only appear at 8 or higher')
  })

  it.each([
    ['falling by less than a point', [...three('light', [9, 9, 8]), ...three('medium-light', [9, 8, 8]), ...three('medium', [8, 8, 8])], 'less than one point apart', 'steady difference'],
    ['a zigzag', [...three('light', [9, 9, 9]), ...three('medium-light', [6, 6, 6]), ...three('medium', [7, 7, 7])], 'do not show a steady difference', 'less than one point'],
  ])('explains why there is no lean for averages %s', (_, list, said, unsaid) => {
    const { title, lede } = roastScores(list)
    expect(title).toBe('Scores by roast')
    expect(lede).toContain(said)
    expect(lede).not.toContain(unsaid)
  })

  it('claims nothing about an empty roast and draws no column for it', () => {
    const model = roastScores(PICTURE)
    expect(model.groups.map((g) => g.label)).toEqual(['Light', 'Medium-light', 'Medium'])
    expect(model.gaps).toContain('No scored coffee is medium-dark or dark roast, so nothing is said about them.')
    expect(page(PICTURE)).not.toContain('var(--roast-dark)')
  })

  it('claims no pattern from one coffee', () => {
    const html = page([coffee('light', 9, 'jasmine')])
    expect(html).toContain('<h1>Scores by roast</h1>')
    expect(html).toContain('One coffee is too few to show a pattern.')
    expect(html).not.toContain('higher</h1>')
    expect(html).toContain('Roaster notes by score')
  })

  it('names only the roasts it compared when another is too thin', () => {
    const model = roastScores([...PICTURE, coffee('dark', 10)])
    expect(model.title).toBe('You score light roasts higher than medium roasts')
    expect(model.lede).toContain('drawn but not compared')
  })

  it.each([
    ['close averages', [...three('light', [8, 8, 8]), ...three('medium', [8, 8, 7])]],
    ['a zigzag', [...three('light', [9, 9, 9]), ...three('medium-light', [6, 6, 6]), ...three('medium', [7, 7, 7])]],
    ['two coffees per roast', [coffee('light', 10), coffee('light', 10), coffee('dark', 4), coffee('dark', 4)]],
  ])('keeps the plain name for %s', (_, list) => {
    expect(roastScores(list).title).toBe('Scores by roast')
  })

  it('says darker when darker roasts score higher', () => {
    expect(roastScores([...three('light', [5, 5, 5]), ...three('dark', [8, 8, 8])]).title).toBe('You score dark roasts higher than light roasts')
  })

  it('compares the averages as printed', () => {
    // 167 / 20 = 8.35 prints as 8.3, which is 0.9 above 7.4: under a point, so no lean.
    const many = three('light', [...Array(7).fill(9), ...Array(13).fill(8)])
    const fewer = three('medium', [8, 8, 7, 7, 7])
    expect(roastScores([...many, ...fewer]).title).toBe('Scores by roast')
  })

  it('does not single out a family a low-scored coffee shares', () => {
    const model = roastScores([...PICTURE, coffee('medium', 6, 'rose')])
    expect(model.notes.title).toBe('Roaster notes by score')
  })

  it('counts an unscored wishlist coffee whose bags are all finished', () => {
    const finished = { ...coffee('light', null), is_wishlisted: true, purchased_weight_mg: 0 }
    expect(roastScores([...PICTURE, finished]).gaps).toContain('One coffee has no score yet.')
  })

  it('draws a light-medium roast with medium-light', () => {
    const model = roastScores([...PICTURE, coffee('Light-medium', 8)])
    expect(model.groups[1].coffees).toHaveLength(4)
    expect(model.gaps.join(' ')).not.toContain('no recognised roast level')
  })

  it('rules nothing out when a low-scored note is not recognised', () => {
    const model = roastScores([...PICTURE, coffee('medium', 7, 'magnolia')])
    expect(model.notes.title).toBe('Roaster notes by score')
  })

  it.each(['jasmine and lemon', 'lemon, jasmine', 'Jasmine-lime'])('counts every family in a low-scored note like %s', (note) => {
    const model = roastScores([...PICTURE, coffee('medium', 7, note)])
    expect(model.notes.title).toBe('Roaster notes by score')
  })

  it.each(['passion fruit and lime', 'stone fruit and honey', 'Passion-fruit, lime'])('finds a two-word fruit in a low-scored note like %s', (note) => {
    const liked = [...three('light', [10, 9, 8], 'peach'), ...three('medium', [7, 7, 6], 'cocoa')]
    expect(roastScores(liked).notes.title).toContain('orchard and stone fruit notes only appear')
    expect(roastScores([...liked, coffee('medium', 6, note)]).notes.title).toBe('Roaster notes by score')
  })

  it.each(['chocolate and magnolia', 'Cocoa & magnolia', 'magnolia/cocoa', 'cocoa with magnolia', 'cocoa, magnolia'])(
    'rules nothing out when part of a low-scored note is not recognised: %s', (note) => {
      expect(roastScores([...PICTURE, coffee('medium', 6, note)]).notes.title).toBe('Roaster notes by score')
    })

  it.each(['lemony caramel', 'Citrusy and cocoa'])('reads the "y" form in a low-scored note: %s', (note) => {
    const liked = [...three('light', [10, 9, 8], 'lemon'), ...three('medium', [7, 7, 6], 'cocoa')]
    expect(roastScores(liked).notes.title).toContain('citrus notes only appear')
    expect(roastScores([...liked, coffee('medium', 6, note)]).notes.title).toBe('Roaster notes by score')
  })

  it('claims no roast is empty while a scored coffee has a roast it does not recognise', () => {
    const model = roastScores([...PICTURE, coffee('Dark roast', 6)])
    expect(model.gaps).toEqual(['One scored coffee has no recognised roast level and is left off the chart.'])
  })

  it.each([
    ['jasmine', 'rosy honey'],
    ['peach', 'plummy cocoa'],
    ['toffee', 'caramelly chocolate'],
  ])('reads other "-y" spellings: liked %s, low-scored %s', (liked, low) => {
    const list = [...three('light', [10, 9, 8], liked), ...three('medium', [7, 7, 6], 'cocoa')]
    expect(roastScores(list).notes.title).toContain('notes only appear')
    expect(roastScores([...list, coffee('medium', 6, low)]).notes.title).toBe('Roaster notes by score')
  })

  it.each(['cocoa; magnolia', 'cocoa + magnolia', 'magnolia honey'])('rules nothing out for an unknown word in %s', (note) => {
    expect(roastScores([...PICTURE, coffee('medium', 6, note)]).notes.title).toBe('Roaster notes by score')
  })

  it('still finds the family when low-scored notes only add plain modifiers', () => {
    const model = roastScores([...PICTURE, coffee('medium', 6, 'dark chocolate', 'brown sugar', 'red apple', 'cacao nib')])
    expect(model.notes.title).toContain('floral notes only appear')
  })

  it.each([
    ['Dark roast', 10],
    ['Light roast', 2],
  ])('states no lean while scored "%s" coffees are left off, whatever they score', (roast, score) => {
    const model = roastScores([...PICTURE, ...three(roast, [score, score, score])])
    expect(model.title).toBe('Scores by roast')
    expect(model.lede).toContain('No lean is stated while a scored coffee has no recognised roast level.')
    expect(model.lede).not.toContain('steady difference')
    expect(model.lede).not.toContain('read it as a lean')
  })

  it.each(['cocoa, 茉莉', 'cocoa 茉莉', 'cocoa, pêche', '茉莉', 'cocoa and jam', 'dark, cocoa', 'honey / black', 'cocoa & 🌹', 'cocoa 🌹', '🌹', 'cocoa, 100'])(
    'rules nothing out for %s', (note) => {
      expect(roastScores([...PICTURE, coffee('medium', 6, note)]).notes.title).toBe('Roaster notes by score')
    })

  it('keeps the finding when a modifier sits beside its flavour', () => {
    const model = roastScores([...PICTURE, coffee('medium', 6, 'strawberry jam', '70% dark chocolate, honey')])
    expect(model.notes.title).toContain('floral notes only appear')
  })

  it('gives the Taste DNA link a 44 px target', async () => {
    const link = declared(await cssRules('../intelligence/roastScores.css'), '.rs-gap .link')
    expect(link).toContain('min-height: 44px')
    expect(link).toContain('display: inline-flex')
  })

  it('names the flavour family beside its notes', () => {
    const html = page(PICTURE)
    expect(html).toMatch(/<dt>Floral<\/dt><dd><ul class="rs-chips"><li[^>]*>jasmine</)
  })

  it('keeps the chart but drops the finding when a refresh fails', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    client.setQueryData(scoredCoffeesQuery.queryKey, PICTURE)
    await client.prefetchQuery({ ...scoredCoffeesQuery, queryFn: () => Promise.reject(new Error('offline')) })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/intelligence']}><IntelOverviewPage /></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain('<h1>Scores by roast</h1>')
    expect(html).toContain('Showing your scores as last loaded')
    // The finding is gone, so nothing may still refer to it.
    expect(html).not.toContain('read it as a lean')
    expect(html).toContain('Three per roast is a small sample, so the averages may still move.')
    expect(html).not.toContain('Could not load your scores')
    expect(html).toContain('class="rs-table"')
  })

  it('shows loading, then an error with a retry, without claiming anything', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
    const draw = () => renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/intelligence']}><IntelOverviewPage /></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(draw()).toContain('Loading scores')
    await client.prefetchQuery({ ...scoredCoffeesQuery, queryFn: () => Promise.reject(new Error('offline')) })
    const html = draw()
    expect(html).toContain('Could not load your scores')
    expect(html).toContain('<h1>Scores by roast</h1>')
  })

  it('leaves unscored and unrecognised roasts out, and says so', () => {
    const model = roastScores([coffee('omni', 8), coffee(null, 7), coffee('light', null)])
    expect(model.groups).toEqual([])
    expect(model.gaps).toEqual([
      'Two scored coffees have no recognised roast level and are left off the chart.',
      'One coffee has no score yet.',
    ])
    expect(page([coffee('light', null)])).toContain('No coffee has a score yet')
  })
})
