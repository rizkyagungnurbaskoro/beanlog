import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Review, Session } from '../../api/brewing'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import { compareBrews, comparedQuery } from './brewComparison'
import { BrewComparison } from './ComparedBrews'

type Rating = Partial<Pick<Review, 'sweetness' | 'acidity' | 'enjoyment' | 'observed_notes'>>

function brew(id: number, grind: string | null, rating: Rating | null, more: Partial<Session> = {}): Session {
  return {
    id,
    method: 'pour_over',
    brewer_name: 'V60',
    grinder_id: 1,
    dose_mg: 15_000,
    water_mg: 250_000,
    water_temp_c: 93,
    grind_setting: grind,
    brew_time_s: 175 + id,
    brewed_at: `2026-11-${20 + id}T05:00:00Z`,
    review: rating && { sweetness: null, acidity: null, enjoyment: null, observed_notes: [], ...rating },
    ...more,
  } as Session
}

const four = [
  brew(1, '24 clicks', { sweetness: 2, acidity: 4, enjoyment: 6, observed_notes: ['lemon', 'black tea'] }, { water_temp_c: 92 }),
  brew(2, '23 clicks', { sweetness: 3, acidity: 3, enjoyment: 8 }),
  brew(3, '23 clicks', { sweetness: 3, acidity: 3, enjoyment: 7 }),
  brew(4, '21 clicks', { sweetness: 4, acidity: 3, enjoyment: 8, observed_notes: ['peach', 'honey'] }),
]

/** `newestFirst` mirrors the API order. */
function render(sessions: Session[], total = sessions.length): string {
  const client = new QueryClient()
  client.setQueryData(comparedQuery(7).queryKey, { items: [...sessions].reverse(), total, limit: 4, offset: 0 })
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BrewComparison coffeeId={7} brewHref="/lab/brew?coffee=7" />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('brew comparison on the coffee page', () => {
  it('shows four brews side by side, oldest first, and states what changed', () => {
    const html = render(four)
    expect(html).toContain('>Sweetness rose as the grind got finer</h2>')
    expect(html).toContain('Four V60 brews, 15 g to 250 g.')
    expect(html).toContain('The temperature also changed, so read this as a pattern, not proof.')
    expect(html.match(/role="columnheader"/g)).toHaveLength(5)
    for (const row of ['Grind', 'Sweetness', 'Acidity', 'Time', 'You tasted', 'Enjoyment']) {
      expect(html).toContain(`scope="row" class="compare__label">${row}</th>`)
    }
    expect(html.indexOf('21 Nov')).toBeLessThan(html.indexOf('24 Nov'))
    expect(html).toContain('lemon, black tea')
    expect(html).toContain('2:56')
    expect(html).toContain('Your last grind setting was 21 clicks')
    expect(html).toContain('href="/lab/brew?coffee=7"')
    expect(html).toContain('href="/lab/brews/4"')
  })

  it('claims no trend from one brew', () => {
    const html = render([four[0]])
    expect(html).toContain('>One brew so far</h2>')
    expect(html).not.toMatch(/rose|fell|finer|coarser|pattern, not proof/)
    expect(html).toContain('2 of 5')
    expect(html).toContain('Brew this')
  })

  it('claims no trend with no brews and still offers to brew', () => {
    const html = render([])
    expect(html).toContain('>No brews yet</h2>')
    expect(html).not.toMatch(/rose|fell|finer|coarser|varied/)
    expect(html).not.toContain('<table')
    expect(html).toContain('href="/lab/brew?coffee=7"')
  })

  it('says how many brews are left out', () => {
    const html = render(four, 37)
    expect(html).toContain('The latest 4 of 37 brews.')
    expect(html).toContain('href="/lab/brews?coffee=7"')
  })

  it('marks missing values and leaves them out of the headline', () => {
    const gaps = [four[0], brew(2, null, null, { brew_time_s: null }), four[2], four[3]]
    expect(render(gaps)).toContain('Not recorded')
    expect(compareBrews(gaps).headline).not.toMatch(/rose|fell|finer|coarser/)
  })

  it('needs three brews for a pattern', () => {
    expect(compareBrews([four[0], four[3]]).headline).toBe('Two brews side by side')
    expect(compareBrews([four[0], four[1], four[3]]).headline).toBe('Sweetness rose as the grind got finer')
  })

  it('claims no pattern across methods or when values go up and down', () => {
    const mixed = [...four.slice(0, 3), brew(4, '21 clicks', { sweetness: 4 }, { method: 'espresso' })]
    expect(compareBrews(mixed).headline).toBe('Four brews side by side')
    const zigzag = [2, 4, 1, 3].map((sweetness, i) => brew(i + 1, `${[22, 24, 21, 23][i]} clicks`, { sweetness }))
    expect(compareBrews(zigzag).headline).toBe('Sweetness and grind varied over four brews')
  })

  it('links a rating to the grind only when both changed between the same brews', () => {
    const apart = [2, 3, 3, 3].map((sweetness, i) => brew(i + 1, `${[24, 24, 24, 21][i]} clicks`, { sweetness }))
    expect(compareBrews(apart).headline).toBe('Sweetness rose over four brews')
  })

  it('leaves the hero below a notice shown above the page', async () => {
    const rules = await cssRules('../library/coffee-page.css')
    expect(declared(rules, '.main > div:first-child > .coffee-hero:first-child')).toContain('margin-top')
    expect(declared(rules, '.coffee-page > .coffee-hero:first-child')).toBe('')
  })

  it('calls a grind finer only for clicks on one grinder', () => {
    const dial = four.map((s, i) => ({ ...s, grind_setting: ['8', '7', '7', '5'][i] }))
    expect(compareBrews(dial).headline).toBe('Sweetness rose as the grind setting went down')
    const swapped = four.map((s, i) => ({ ...s, grinder_id: i === 3 ? 2 : 1 }))
    expect(compareBrews(swapped).headline).toBe('Sweetness rose over four brews')
  })

  it('keeps four brews side by side on a phone, with row names above the values', async () => {
    const rules = await cssRules('../library/coffee-page.css')
    expect(declared(rules, '.compare__table tr')).toContain('repeat(var(--brews), minmax(0, 1fr))')
    expect(declared(rules, '.compare__table .compare__label')).toContain('grid-column: 1 / -1')
  })
})
