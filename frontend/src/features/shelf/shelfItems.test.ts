import { describe, expect, it } from 'vitest'
import { allPages } from './shelfItems'

/** Serves `list` three at a time, as it is at the moment of each request. */
const pages = (list: (request: number) => number[]) => {
  let request = 0
  return async (offset: number) => {
    const now = list(request++)
    return { items: now.slice(offset, offset + 3).map((id) => ({ id })), total: now.length, limit: 3, offset }
  }
}

describe('allPages', () => {
  it('merges overlapping pages into unique ids', async () => {
    const all = await allPages(pages(() => [1, 2, 3, 4, 5, 6, 7]))
    expect(all.map((item) => item.id)).toEqual([1, 2, 3, 4, 5, 6, 7])
  })

  it.each([
    ['one is added at the front', [9, 1, 2, 3, 4, 5]],
    ['one is removed', [2, 3, 4, 5]],
    ['one is swapped for another', [2, 3, 4, 5, 9]],
    ['a later page repeats an earlier item', [1, 2, 3, 1, 5]],
    ['one is replaced while the total and the page boundary stay the same', [9, 2, 3, 4, 5]],
  ])('never repeats or misses an item when %s between pages', async (_, changed) => {
    const settled = [...new Set(changed)]
    const all = await allPages(pages((request) => (request === 0 ? [1, 2, 3, 4, 5] : request === 1 ? changed : settled)))
    const ids = all.map((item) => item.id)
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids).toEqual(settled)
  })

  it('shows each item of a list that never settles once, rather than failing', async () => {
    // Every other request has one more item at the front, so pages always overlap.
    const all = await allPages(pages((request) => (request % 2 ? [9, 1, 2, 3, 4] : [1, 2, 3, 4, 5])))
    const ids = all.map((item) => item.id)
    expect(new Set(ids).size).toBe(ids.length)
    expect(ids).toEqual(expect.arrayContaining([1, 2, 3, 4]))
  })
})
