// "Explain this coffee": an on-demand, read-only Taste DNA explanation. One buffered request per
// click (no streaming, no automatic call); the request is aborted if the page is left. Callers key
// it by coffee so another coffee starts clean.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { assistant, type TasteDnaExplanation } from '../../api/assistant'
import { Button } from '../../components/Button'
import { errorCopy, evidenceLine, followUps, isAbort, sourceViews, viewOf } from './tasteDnaState'
import '../intelligence/intelligence.css'
import './assistant.css'

type State =
  | { phase: 'idle' }
  | { phase: 'loading' }
  | { phase: 'done'; result: TasteDnaExplanation }
  | { phase: 'error'; error: unknown }

export function TasteDnaExplainer({ coffeeId }: { coffeeId: number }) {
  const [state, setState] = useState<State>({ phase: 'idle' })
  const [asked, setAsked] = useState<string | null>(null)
  const controller = useRef<AbortController | null>(null)

  const abort = useCallback(() => {
    controller.current?.abort()
    controller.current = null
  }, [])
  useEffect(() => abort, [abort]) // leaving the page cancels the request

  function explain() {
    abort()
    const mine = new AbortController()
    controller.current = mine
    setState({ phase: 'loading' })
    setAsked(null)
    assistant.explainTasteDna(coffeeId, mine.signal).then(
      (result) => { if (!mine.signal.aborted) setState({ phase: 'done', result }) },
      (error: unknown) => { if (!mine.signal.aborted && !isAbort(error)) setState({ phase: 'error', error }) },
    )
  }

  const busy = state.phase === 'loading'
  return (
    <section className="ai-explain" aria-labelledby="ai-explain-h">
      <div className="ai-explain__head">
        <h2 id="ai-explain-h">Explain this coffee</h2>
        {state.phase !== 'loading' && (
          <Button size="sm" onClick={explain}>{state.phase === 'idle' ? 'Explain this coffee' : 'Explain again'}</Button>
        )}
      </div>
      {state.phase === 'idle' && (
        <p className="ai-explain__hint">Ask for a read on how this coffee fits your taste. It uses only your own records, changes nothing, and runs only when you ask.</p>
      )}
      <div aria-live="polite" aria-busy={busy}>
        {busy && (
          <p role="status" className="ai-explain__loading">
            <span className="ai-explain__dots" aria-hidden="true" />Reading your records… this can take up to half a minute.
          </p>
        )}
        {state.phase === 'error' && <ErrorNote error={state.error} onRetry={explain} />}
        {state.phase === 'done' && <Result result={state.result} asked={asked} onAsk={setAsked} />}
      </div>
    </section>
  )
}

function ErrorNote({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const copy = errorCopy(error)
  return (
    <div className="ai-explain__error" role="alert">
      <p>{copy.message}</p>
      {copy.retry && <Button size="sm" onClick={onRetry}>Try again</Button>}
    </div>
  )
}

function Result({ result, asked, onAsk }: { result: TasteDnaExplanation; asked: string | null; onAsk: (q: string | null) => void }) {
  const view = viewOf(result)
  const sources = sourceViews(result.sources)
  const questions = followUps(result.status, result.evidence, result.sources)
  return (
    <div className={`ai-result ai-result--${view.treatment}`}>
      {view.treatment === 'none' ? (
        <div role="note">
          <p className="ai-result__lead"><span className="ix-tag ix-tag--sparse">{view.tag}</span> {view.notice}</p>
        </div>
      ) : (
        <article aria-label={view.tag}>
          <p><span className={`ix-tag ${view.treatment === 'tentative' ? 'ix-tag--hypothesis' : 'ix-tag--evidence'}`}>{view.tag}</span></p>
          {view.treatment === 'tentative' && <p className="ai-result__notice" role="note"><strong>Not certain.</strong> {view.notice}</p>}
          <p className="ai-result__text serif">{view.text}</p>
          <p className="ai-result__framing">{view.framing}</p>
        </article>
      )}
      <div className="ai-result__basis">
        <h3>What this is based on</h3>
        <p>{evidenceLine(result.evidence)}</p>
        {sources.length > 0 && (
          <ul aria-label="Records used">
            {sources.map((s) => <li key={s.key}>{s.to ? <Link className="link" to={s.to}>{s.text}</Link> : s.text}</li>)}
          </ul>
        )}
      </div>
      <div className="ai-result__next">
        <h3>Questions to explore</h3>
        <ul>
          {questions.map((q) => (
            <li key={q}><Button size="sm" variant="quiet" aria-pressed={asked === q} onClick={() => onAsk(asked === q ? null : q)}>{q}</Button></li>
          ))}
        </ul>
        {asked && (
          <p role="status" className="ai-result__note">
            Follow-up answers are not available yet, so “{asked}” has no reply. For now, <Link className="link" to="/intelligence/taste">your Taste DNA page</Link> shows the records these questions draw on.
          </p>
        )}
      </div>
    </div>
  )
}
