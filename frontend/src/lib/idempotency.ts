// Idempotency keys for ledger-changing requests.
//
// One key = one logical user operation. The key is created on the first attempt
// and reused for every retry of that same operation (network failure, 503), so
// the server replays instead of recording twice. It is discarded only when the
// operation succeeds or the user abandons it; the next operation gets a new key.
// If the user edits the payload after an attempt whose outcome is unknown, the
// server answers 422 `idempotency_key_mismatch` when the earlier attempt was in
// fact recorded — which is exactly the duplicate we must not create.

export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

export class OperationKey {
  private key: string | null = null
  private readonly generate: () => string

  constructor(generate: () => string = newIdempotencyKey) {
    this.generate = generate
  }

  /** Key for the current attempt; the same value until `complete()` or `abandon()`. */
  current(): string {
    if (this.key === null) this.key = this.generate()
    return this.key
  }

  /** The operation was recorded (or replayed): the next operation is distinct. */
  complete(): void {
    this.key = null
  }

  /** The user closed or cancelled the operation. */
  abandon(): void {
    this.key = null
  }

  get pending(): boolean {
    return this.key !== null
  }
}

export const KEY_MISMATCH = 'idempotency_key_mismatch'
