/**
 * An upload cut off by a sign-out. Signing out drops the whole app, so the chosen
 * photo waits here, in memory only, until the same account signs in again.
 */
import { useSyncExternalStore } from 'react'
import type { PhotoKind } from '../../api/types'
import type { Point } from './photoOutline'

export interface PendingUpload {
  account: string
  coffeeId: number
  file: File
  outline: Point[] | null
  kind: PhotoKind
  bagId: string
}

let held: PendingUpload | null = null
const listeners = new Set<() => void>()

export function holdUpload(next: PendingUpload | null) {
  held = next
  for (const listener of listeners) listener()
}

export const pendingUpload = () => held

/** Hands the upload to its coffee, once, and only to the account that chose it. */
export function takeUpload(account: string, coffeeId: number): PendingUpload | null {
  if (!held) return null
  if (held.account !== account) {
    holdUpload(null)
    return null
  }
  if (held.coffeeId !== coffeeId) return null
  const taken = held
  holdUpload(null)
  return taken
}

const subscribe = (listener: () => void) => {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

export const usePendingUpload = () => useSyncExternalStore(subscribe, pendingUpload, pendingUpload)
