import { queryOptions } from '@tanstack/react-query'
import { bags } from '../../api/endpoints'

/** `networkMode: 'always'`: offline the request fails and the page says so, instead of waiting. */
export const bagQuery = (id: number) =>
  queryOptions({ queryKey: ['bag', id], queryFn: () => bags.get(id), networkMode: 'always' })
