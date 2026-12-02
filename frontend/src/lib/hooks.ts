import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { ApiError, errorMessage } from '../api/client'
import { KEY_MISMATCH, OperationKey } from './idempotency'

/** Everything a stock change can affect. */
export function invalidateInventory(qc: QueryClient) {
  for (const key of ['bags', 'bag', 'events', 'coffees', 'coffee', 'summary', 'intel']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
}

export function invalidateCatalog(qc: QueryClient) {
  for (const key of ['coffees', 'coffee', 'roasters', 'roaster', 'summary', 'bags', 'bag', 'intel']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
}

/**
 * A ledger-changing mutation bound to one logical operation.
 * - The same Idempotency-Key is sent for every retry until success or `abandon()`.
 * - Mutations never retry automatically; the user decides to retry.
 */
export function useLedgerMutation<TVars, TResult>(
  run: (vars: TVars, key: string) => Promise<TResult>,
  onDone?: (result: TResult) => void,
) {
  const qc = useQueryClient()
  const op = useRef(new OperationKey())
  const mutation = useMutation({
    mutationFn: (vars: TVars) => run(vars, op.current.current()),
    retry: false,
    onSuccess: (result) => {
      op.current.complete()
      invalidateInventory(qc)
      onDone?.(result)
    },
    onError: (error) => {
      // A mismatch means an earlier attempt WAS recorded: show the real state.
      if (error instanceof ApiError && error.code === KEY_MISMATCH) {
        op.current.complete() // that operation is done; anything sent next is a new one
        invalidateInventory(qc)
      }
    },
  })
  return {
    ...mutation,
    abandon: () => {
      const unknownOutcome = mutation.error instanceof ApiError && mutation.error.retryable
      op.current.abandon()
      mutation.reset()
      if (unknownOutcome) invalidateInventory(qc)
    },
  }
}

export function ledgerErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === KEY_MISMATCH) {
      return 'An earlier attempt of this operation was already recorded. The bag has been refreshed; check it before trying again.'
    }
    if (error.kind === 'busy') return 'The database is busy. Retry — the same request is resent, so nothing is recorded twice.'
    if (error.kind === 'network') {
      return 'No response from the server. Retry safely: the same request is resent and will not be recorded twice.'
    }
  }
  return errorMessage(error)
}

export function fieldError(error: unknown, field: string): string | undefined {
  return error instanceof ApiError ? error.fieldMessage(field) : undefined
}
