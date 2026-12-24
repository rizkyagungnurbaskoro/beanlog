import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import type { TasteDnaExplanation } from '../../api/assistant'
import { errorCopy, evidenceLine, followUps, isAbort, sourceViews, viewOf } from './tasteDnaState'

const evidence = { rated_coffees: 4, coffee_brews: 2, coffee_assessments: 3 }
const base: TasteDnaExplanation = { coffee_id: 1, status: 'ok', uncertain: false, explanation: 'Bright and fruity.', notice: null, sources: [], evidence }

describe('viewOf: three distinct result states', () => {
  it('ok is an interpretation, not a fact', () => {
    const v = viewOf(base)
    expect(v.treatment).toBe('confident')
    expect(v.text).toBe('Bright and fruity.')
    expect(v.tag).toMatch(/interpretation/i)
    expect(v.framing).toMatch(/not a recorded fact/i)
  })
  it('uncertain shows the text AND the notice, marked tentative', () => {
    const v = viewOf({ ...base, status: 'uncertain', uncertain: true, notice: 'Not sure about this.' })
    expect(v.treatment).toBe('tentative')
    expect(v.text).toBe('Bright and fruity.')
    expect(v.notice).toBe('Not sure about this.')
    expect(v.tag).toMatch(/guess/i)
  })
  it('insufficient_history has no explanation and leads with the notice', () => {
    const v = viewOf({ ...base, status: 'insufficient_history', uncertain: true, explanation: null, notice: 'Log a few more brews first.' })
    expect(v).toMatchObject({ treatment: 'none', text: null, notice: 'Log a few more brews first.' })
  })
  it('the three states are presented differently', () => {
    const tags = [viewOf(base), viewOf({ ...base, status: 'uncertain', uncertain: true }), viewOf({ ...base, status: 'insufficient_history', explanation: null })].map((v) => v.tag)
    expect(new Set(tags).size).toBe(3)
  })
  it('never shows an uncertain flag as confident, even if status says ok', () => {
    expect(viewOf({ ...base, uncertain: true }).treatment).toBe('tentative')
  })
  it('never shows ok without text as an answer', () => {
    expect(viewOf({ ...base, explanation: null }).treatment).toBe('none')
  })
})

describe('errorCopy', () => {
  it('uses fixed copy and never the backend text', () => {
    const leaky = new ApiError(502, 'assistant_error', 'provider said sk-SECRET boom')
    const c = errorCopy(leaky)
    expect(c.message).not.toMatch(/sk-SECRET|provider|boom/)
    expect(c.retry).toBe(true)
    expect(errorCopy(new Error('raw stack trace')).message).not.toMatch(/stack/)
    expect(errorCopy(new ApiError(0, 'network_error', 'x')).retry).toBe(true)
  })
  it('does not offer retry when the assistant is not configured', () => {
    const c = errorCopy(new ApiError(503, 'assistant_not_configured', 'The assistant is not configured.'))
    expect(c.retry).toBe(false)
  })
})

describe('isAbort', () => {
  it('recognises an aborted fetch only', () => {
    expect(isAbort(new DOMException('x', 'AbortError'))).toBe(true)
    expect(isAbort(new Error('x'))).toBe(false)
    expect(isAbort(null)).toBe(false)
  })
})

describe('followUps', () => {
  it('are static, on-topic and depend on the evidence', () => {
    const none = followUps('ok', { ...evidence, coffee_brews: 0 }, [])
    const some = followUps('ok', evidence, [{ kind: 'brew_observations', ref: 'ctx_x' }])
    expect(none).toContain('How should I approach my first brew of it?')
    expect(some).toContain('Which recipe has worked best for this coffee?')
    expect(some).toContain('What did my own brews of this coffee show?')
  })
  it('asks how to firm up an uncertain answer and what to rate when history is thin', () => {
    expect(followUps('uncertain', evidence, [])).toContain('What would make this explanation more certain?')
    expect(followUps('insufficient_history', evidence, [])).toEqual(['Which of my coffees should I rate first?', 'What does Taste DNA need before it can say more?'])
  })
})

describe('sourceViews', () => {
  it('links by kind and never puts the opaque ref in a path', () => {
    const v = sourceViews([{ kind: 'taste_profile', ref: 'ctx_abc123', label: 'Your taste' }, { kind: 'brew_observations', ref: 'ctx_def456' }])
    expect(v.map((s) => s.to)).toEqual(['/intelligence/taste', '/lab/brews'])
    expect(JSON.stringify(v)).not.toMatch(/ctx_/)
  })
  it('shows an unknown kind as plain text, with no link', () => {
    const v = sourceViews([{ kind: 'mystery', ref: 'ctx_zzz', label: 'Something' }, { kind: 'other', ref: 'ctx_q' }])
    expect(v).toEqual([
      { key: 'mystery|Something', text: 'Something', to: null },
      { key: 'other|A record used for this answer', text: 'A record used for this answer', to: null },
    ])
  })
  it('collapses duplicates', () => {
    expect(sourceViews([{ kind: 'taste_profile', ref: 'a' }, { kind: 'taste_profile', ref: 'b' }])).toHaveLength(1)
    expect(sourceViews([])).toEqual([])
  })
})

describe('evidenceLine', () => {
  it('states counts with correct plurals', () => {
    expect(evidenceLine({ rated_coffees: 1, coffee_brews: 0, coffee_assessments: 2 })).toBe('Recorded: 1 rated coffee, 0 completed brews and 2 assessments of this coffee.')
  })
})
