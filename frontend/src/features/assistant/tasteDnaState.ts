// Pure rules for the Taste DNA explainer: how each backend status is presented, which follow-up
// questions are offered and where a source may link. Kept free of React so it can be tested alone.
import { ApiError } from '../../api/client'
import type { ExplanationEvidence, ExplanationSource, TasteDnaExplanation } from '../../api/assistant'

export type Treatment = 'confident' | 'tentative' | 'none'

export interface View {
  treatment: Treatment
  /** Label of the tag shown beside the text; wording, not colour, carries the distinction. */
  tag: string
  /** Text to show as the assistant's reading; null when there is none. */
  text: string | null
  /** Honest framing sentence shown with the result. */
  framing: string
  notice: string | null
}

const FALLBACK_NOTICE = 'Not enough history yet to say anything specific.'

export function viewOf(result: TasteDnaExplanation): View {
  // Anything that is not an explicit, certain "ok" is never shown as confident.
  if (result.status === 'ok' && !result.uncertain && result.explanation) {
    return {
      treatment: 'confident', tag: 'Assistant’s interpretation', text: result.explanation, notice: null,
      framing: 'An interpretation of your records, not a recorded fact. The records it rests on are listed below.',
    }
  }
  if (result.status === 'insufficient_history' || !result.explanation) {
    return { treatment: 'none', tag: 'Not enough history', text: null, notice: result.notice ?? FALLBACK_NOTICE, framing: '' }
  }
  return {
    treatment: 'tentative', tag: 'Tentative guess', text: result.explanation,
    notice: result.notice ?? 'The assistant is not sure about this one. Treat it as a guess.',
    framing: 'A guess from limited history. Do not read it as something your records show.',
  }
}

export function errorCopy(error: unknown): { message: string; retry: boolean } {
  // Fixed copy only: backend text is never shown.
  if (error instanceof ApiError && error.code === 'assistant_not_configured') {
    return { message: 'The assistant is not set up on this BeanLog yet.', retry: false }
  }
  if (error instanceof ApiError && error.kind === 'not_found') {
    return { message: 'This coffee could not be found.', retry: false }
  }
  return { message: 'The assistant could not answer just now. Nothing was changed. Try again in a moment.', retry: true }
}

export function isAbort(error: unknown): boolean {
  return typeof error === 'object' && error !== null && (error as { name?: unknown }).name === 'AbortError'
}

/** Static questions for this milestone (no chat backend): chosen from what the records hold. */
export function followUps(status: TasteDnaExplanation['status'], evidence: ExplanationEvidence, sources: ExplanationSource[]): string[] {
  if (status === 'insufficient_history') {
    return ['Which of my coffees should I rate first?', 'What does Taste DNA need before it can say more?']
  }
  const out = ['What roast level suits this origin?', 'How does this compare with my favourites?']
  out.push(evidence.coffee_brews > 0 ? 'Which recipe has worked best for this coffee?' : 'How should I approach my first brew of it?')
  if (status === 'uncertain') out.push('What would make this explanation more certain?')
  else if (sources.some((s) => s.kind === 'brew_observations')) out.push('What did my own brews of this coffee show?')
  return out
}

export interface SourceView { key: string; text: string; to: string | null }

// Destinations are chosen by the source KIND. The reference is an opaque, short-lived handle
// minted for one request and never maps to a record, so it is never used in a URL or shown.
const KIND_ROUTE: Record<string, { text: string; to: string }> = {
  taste_profile: { text: 'Your Taste DNA', to: '/intelligence/taste' },
  brew_observations: { text: 'Your brew history', to: '/lab/brews' },
}

export function sourceViews(sources: ExplanationSource[]): SourceView[] {
  const seen = new Set<string>()
  const out: SourceView[] = []
  for (const s of sources) {
    const known = KIND_ROUTE[s.kind]
    const text = (typeof s.label === 'string' && s.label.trim()) || known?.text || 'A record used for this answer'
    const key = `${s.kind}|${text}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ key, text, to: known?.to ?? null })
  }
  return out
}

export function evidenceLine(e: ExplanationEvidence): string {
  const n = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`
  return `Recorded: ${n(e.rated_coffees, 'rated coffee')}, ${n(e.coffee_brews, 'completed brew')} and ${n(e.coffee_assessments, 'assessment')} of this coffee.`
}
