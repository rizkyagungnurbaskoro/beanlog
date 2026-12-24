import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { cssRules, declared } from '../shelf/cssRules.testutil'
import type { Cupping, JournalEntry, Summary, Tasting } from '../../api/sensory'
import { CupList } from './Cup'
import { JournalPage } from './Journal'
import { cuppingHeadline, journalCup, sampleCup, tableOf, tasteHeadline } from './cups'
import { CuppingOnTable, CuppingResult } from './LastCupping'

const SECRET = 'Sekret Geisha'
const ROASTER = 'Hidden Roastery'

const UNASSESSED = {
  aroma: null, sweetness: null, acidity: null, body: null, clarity: null, bitterness: null,
  astringency: null, aftertaste: null, balance: null, enjoyment: null, observed_notes: [], notes: null,
}

/** A record that wrongly still carries its identity: the screen must not use it. */
const IDENTITY = {
  coffee: { id: 7, name: SECRET }, coffee_label: SECRET,
  roaster: { id: 8, name: ROASTER }, roaster_label: ROASTER,
}

function entry(over: Partial<JournalEntry> = {}): JournalEntry {
  return {
    ...UNASSESSED, source: 'tasting', id: 1, origin: 'tasting', tasted_at: '2026-11-25T05:00:00Z', time_known: true,
    context: 'home', coffee: null, roaster: null, coffee_label: 'Guji Hambela', roaster_label: null,
    identity_hidden: false, detail: null, visit: null, cupping: null, is_archived: false, ...over,
  }
}

function sample(id: number, label: string, over: Partial<Tasting> = {}): Tasting {
  return {
    ...UNASSESSED, ...IDENTITY, id, sample_label: label, identity_hidden: true, is_preferred: false, is_archived: false,
    cupping: { id: 3, title: 'Blind naturals', blind: true, revealed: false, status: 'draft' },
    ...over,
  } as Tasting
}

function session(samples: Tasting[]): Cupping {
  return {
    id: 3, title: 'Blind naturals', purpose: null, conclusion: null, identity_hidden: true, held_at: '2026-11-25T05:00:00Z',
    dose_mg: 11_000, water_mg: 200_000, water_temp_c: 93, samples,
  } as Cupping
}

const render = (node: ReactNode) => renderToStaticMarkup(
  <QueryClientProvider client={new QueryClient()}><MemoryRouter>{node}</MemoryRouter></QueryClientProvider>,
)
const renderCups = (...entries: JournalEntry[]) => render(<CupList cups={entries.map(journalCup)} label="Cups" />)

/** Text, attributes and URLs alike. */
function expectNoIdentity(html: string) {
  for (const word of [SECRET, ROASTER, 'Sekret', 'Geisha', '/coffees/7', '/roasters/8']) expect(html).not.toContain(word)
}

describe('tasting cup', () => {
  it('keeps a blind sample nameless in text, labels and links', () => {
    const html = renderCups(entry({
      ...IDENTITY, origin: 'cupping', context: 'cupping', identity_hidden: true,
      detail: 'Sample A · Blind naturals', enjoyment: 7, observed_notes: ['strawberry', 'winey'],
    }))
    expectNoIdentity(html)
    expect(html).toContain('Blind sample A')
    expect(html).toContain('Enjoyment 7 of 10')
    expect(html).toContain('strawberry, winey')
    expect(html).toContain('--flavour-berry')
    expect(html).toContain('href="/journal/tastings/1"')
  })

  it('keeps blind samples nameless on the cupping blocks and visit cups', () => {
    const samples = [sample(1, 'A', { enjoyment: 7, sweetness: 3, is_preferred: true }), sample(2, 'B')]
    const html = render(
      <>
        <CuppingOnTable c={session(samples)} />
        <CuppingResult c={session(samples)} />
        <CupList cups={samples.map(sampleCup)} label="Coffees tasted here" />
      </>,
    )
    expectNoIdentity(html)
    expect(html).toContain('You preferred Blind sample A')
    expect(html).toContain('Taste sample B')
    expect(html).toContain('href="/journal/tastings/2/edit"')
    expect(cuppingHeadline('t', [sample(1, 'A', { enjoyment: 9 }), sample(2, 'B', { enjoyment: 5 })])).toBe('Blind sample A scored highest')
  })

  it('lays the whole journal page out as three tables without naming a blind sample', () => {
    const client = new QueryClient()
    const items = [
      entry({ ...IDENTITY, id: 1, origin: 'cupping', context: 'cupping', identity_hidden: true, detail: 'Sample A · Blind naturals', enjoyment: 7 }),
      entry({ id: 2, context: 'cafe', enjoyment: 8 }),
    ]
    client.setQueryData(['journal', { limit: 24, offset: 0 }], { items, total: 2 })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}><MemoryRouter><JournalPage /></MemoryRouter></QueryClientProvider>,
    )
    expectNoIdentity(html)
    for (const text of ['At home', 'At the cupping table', 'Out', 'Blind sample A', 'Guji Hambela', 'No cups here.']) expect(html).toContain(text)
  })

  it('keeps the hidden text of a wide cupping table inside its own scroller', async () => {
    const body = declared(await cssRules('../sensory/sensory.css'), '.taste-result__scroll')
    expect(body).toContain('position: relative')
    expect(body).toContain('overflow-x: auto')
  })

  it('says when there is no note, in the colour for none', () => {
    const html = renderCups(entry({ coffee_label: 'Hotel filter', enjoyment: 3 }))
    expect(html).toContain('Hotel filter')
    expect(html).toContain('No notes')
    expect(html).toContain('--flavour-none')
    expect(html).toContain('Enjoyment 3 of 10')
    expect(html).not.toContain('cup--empty')
  })

  it('draws a dashed ring for a sample not tasted yet', () => {
    const html = renderCups(entry({ origin: 'cupping', context: 'cupping', identity_hidden: true, coffee_label: null, detail: 'Sample B · Blind naturals' }))
    expect(html).toContain('cup--empty')
    expect(html).toContain('Blind sample B')
    expect(html).toContain('Not tasted yet')
    expect(html).not.toContain('Enjoyment')
    expect(html).not.toContain('--flavour-')
  })

  it('fills the cup of an unrated tasting and of a sample with only a comment', () => {
    for (const e of [entry(), entry({ origin: 'cupping', notes: 'thin' })]) {
      const html = renderCups(e)
      expect(html).not.toContain('cup--empty')
      expect(html).toContain('Enjoyment not rated')
    }
  })

  it('puts each context on one table', () => {
    expect(['home', 'brew', 'cupping', 'cafe', 'roastery', 'event', 'other'].map((c) => tableOf(c as JournalEntry['context'])))
      .toEqual(['home', 'home', 'cupping', 'out', 'out', 'out', 'out'])
  })

  it('states a finding only when one note leads', () => {
    const summary = (top: [string, number][], basis: number) =>
      ({ descriptors_basis: basis, top_descriptors: top.map(([label, count]) => ({ label, count })) }) as Summary
    expect(tasteHeadline(summary([['Peach', 5], ['jasmine', 3]], 14))).toEqual({
      title: 'You find peach more than any other note', basis: 'In 5 of the 14 tastings where you wrote notes.',
    })
    for (const s of [undefined, summary([], 0), summary([['peach', 2], ['lime', 2]], 6), summary([['peach', 2]], 2)]) {
      expect(tasteHeadline(s).title).toBe('Taste')
    }
  })
})
