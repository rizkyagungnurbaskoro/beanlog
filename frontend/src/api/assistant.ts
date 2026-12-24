// Taste DNA explanation (backend/app/assistant). Read-only; one buffered GET, called only on demand.
import { request } from './client'

export type ExplanationStatus = 'ok' | 'uncertain' | 'insufficient_history'
export interface ExplanationSource { kind: string; ref: string; label?: string | null }
export interface ExplanationEvidence { rated_coffees: number; coffee_brews: number; coffee_assessments: number }

export interface TasteDnaExplanation {
  coffee_id: number
  status: ExplanationStatus
  uncertain: boolean
  explanation: string | null
  notice: string | null
  sources: ExplanationSource[]
  evidence: ExplanationEvidence
}

export const assistant = {
  explainTasteDna: (coffeeId: number, signal?: AbortSignal) =>
    request<TasteDnaExplanation>(`/api/v1/coffees/${coffeeId}/taste-dna`, { signal }),
}
