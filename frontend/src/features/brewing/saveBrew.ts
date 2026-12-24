// Saving a brew is two requests: complete it (takes the coffee off the bag), then keep the
// tasting. Either response can be lost, so the whole save can be run again safely.
import type { ReviewInput, SessionComplete, SessionResult, brews } from '../../api/brewing'
import { ApiError } from '../../api/client'
import { KEY_MISMATCH, OperationKey } from '../../lib/idempotency'

export type SaveApi = Pick<typeof brews, 'complete' | 'get' | 'update' | 'review'>

/** What has been achieved so far; lives as long as the form does. */
export interface SaveProgress {
  key: OperationKey
  completed: SessionResult | null
  /** Set when an earlier attempt had recorded a different dose than the one now typed. */
  earlierDoseMg: number | null
}

export const newSaveProgress = (): SaveProgress => ({ key: new OperationKey(), completed: null, earlierDoseMg: null })

/** A refusal is definite. Anything else may have been recorded, or can be sent again. */
export function isUnresolved(error: unknown): boolean {
  return !(error instanceof ApiError) || ['network', 'busy', 'server', 'rate_limited'].includes(error.kind)
}

export async function saveBrew(
  api: SaveApi, progress: SaveProgress, sessionId: number, body: SessionComplete, review: ReviewInput | null,
): Promise<SessionResult> {
  // True when the brew was recorded by an earlier attempt, so what is typed now may be newer.
  let stale = progress.completed !== null
  if (!progress.completed) {
    try {
      // The same key on every attempt: the server replays instead of recording twice.
      progress.completed = await api.complete(sessionId, body, progress.key.current())
    } catch (error) {
      // The form was edited after an attempt that did reach the server.
      if (!(error instanceof ApiError) || error.code !== KEY_MISMATCH) throw error
      const session = await api.get(sessionId)
      if (session.status !== 'completed') {
        progress.key.abandon()
        throw error
      }
      progress.completed = { session, bag_remaining_weight_mg: session.bag.remaining_weight_mg, inventory_event_ids: [], warnings: [] }
      progress.earlierDoseMg = session.dose_mg === body.dose_mg ? null : session.dose_mg
      stale = true
    }
  }
  const done = progress.completed
  if (stale) {
    // The dose is in the ledger and only "Correct dose" changes it.
    const { dose_mg: _dose, ...actuals } = body
    void _dose
    done.session = await api.update(sessionId, actuals)
  }
  if (review) done.session = { ...done.session, review: await api.review(sessionId, review) }
  return done
}
