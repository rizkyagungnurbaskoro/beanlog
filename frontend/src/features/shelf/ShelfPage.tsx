import type { ReactNode } from 'react'
import { Shelf } from './Shelf'

/** The shelf, with what belongs under it at each address. */
export function ShelfPage({ children }: { children: ReactNode }) {
  return (
    <div className="shelf-page">
      <Shelf />
      {children}
    </div>
  )
}
