import { queryOptions, useQueries, useQuery } from '@tanstack/react-query'
import { bags, coffees } from '../../api/endpoints'
import { intelligence } from '../../api/intelligence'
import { allPages, shelfItems } from './shelfItems'

// `networkMode: 'always'`: offline, TanStack Query would otherwise pause the request and
// leave the shelf loading for ever. Sent anyway, it fails and the shelf says what to do.
export const stockQuery = queryOptions({
  queryKey: ['bags', { shelf: true }],
  queryFn: () => allPages((offset) => bags.list({ status: 'active', limit: 200, offset })),
  networkMode: 'always',
})
export const catalogQuery = queryOptions({
  queryKey: ['coffees', { shelf: true }],
  queryFn: () => allPages((offset) => coffees.list({ in_stock: true, status: 'all', limit: 200, offset })),
  networkMode: 'always',
})
/** Only asks whether there has ever been a bag, finished ones included. */
export const historyQuery = queryOptions({
  queryKey: ['bags', { any: true }],
  queryFn: () => bags.list({ status: 'all', limit: 1 }),
  networkMode: 'always',
})

/** The same cached suggestion as the intelligence page; offline it fails with a retry instead of pausing. */
export const recommendationQuery = queryOptions({
  queryKey: ['intel', 'recommendations'],
  queryFn: () => intelligence.recommendations(),
  staleTime: 0,
  networkMode: 'always',
})

/** Bags in stock joined with their coffee's first tasting note. */
export function useShelf() {
  const stock = useQuery(stockQuery)
  const catalog = useQuery(catalogQuery)
  const inStock = shelfItems(stock.data ?? [], [])
  // The two lists are read separately, so a coffee registered between them is missing from
  // the catalogue. It is read by id rather than shown as having no tasting notes.
  const known = new Set(catalog.data?.map((c) => c.id))
  const missing = catalog.data ? [...new Set(inStock.map((item) => item.bag.coffee.id).filter((id) => !known.has(id)))] : []
  const extra = useQueries({
    queries: missing.map((id) => ({ queryKey: ['coffee', id], queryFn: () => coffees.get(id), networkMode: 'always' as const })),
  })
  // Nothing in stock needs no notes, so a failed catalogue must not hide the empty shelf.
  const ready = stock.data && (inStock.length === 0 || (catalog.data && extra.every((q) => !q.isPending)))
  const items = ready
    ? shelfItems(stock.data, [...(catalog.data ?? []), ...extra.flatMap((q) => q.data ?? [])])
    : undefined
  const extraError = extra.find((q) => q.error)?.error
  return {
    items,
    /** Set when what is on the shelf is saved data that failed to refresh, or is missing notes. */
    stale: items ? stock.error ?? (items.length > 0 ? catalog.error ?? extraError ?? null : null) : null,
    error: stock.error ?? catalog.error,
    retry: () => {
      void stock.refetch()
      void catalog.refetch()
      for (const q of extra) void q.refetch()
    },
  }
}
