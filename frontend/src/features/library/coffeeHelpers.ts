import { useMutation, useQueryClient } from '@tanstack/react-query'
import { errorMessage } from '../../api/client'
import { coffees } from '../../api/endpoints'
import type { Coffee } from '../../api/types'
import { useToast } from '../../components/toast-context'
import { formatGrams, plural } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'

export function useFavoriteToggle() {
  const qc = useQueryClient()
  const { notify } = useToast()
  return useMutation({
    mutationFn: (c: Pick<Coffee, 'id' | 'is_favorite'>) => coffees.update(c.id, { is_favorite: !c.is_favorite }),
    onSuccess: () => invalidateCatalog(qc),
    onError: (error) => notify(`Could not update favorite: ${errorMessage(error)}`, 'error'),
  })
}

export function stockLine(c: Pick<Coffee, 'remaining_weight_mg' | 'active_bag_count'>): string {
  if (c.active_bag_count === 0) return 'No bags on hand'
  if (c.remaining_weight_mg === 0) return `${plural(c.active_bag_count, 'bag')} · empty`
  return `${formatGrams(c.remaining_weight_mg)} · ${plural(c.active_bag_count, 'bag')}`
}

/** Matches the backend LOW_STOCK_FRACTION used by the card styling. */
export const LOW_STOCK_FRACTION = 0.25

export function stockFraction(
  c: Pick<Coffee, 'remaining_weight_mg'> & Partial<Pick<Coffee, 'purchased_weight_mg'>>,
): number | null {
  if (c.purchased_weight_mg === undefined || c.purchased_weight_mg <= 0) return null
  return Math.max(0, Math.min(1, c.remaining_weight_mg / c.purchased_weight_mg))
}
