import { useEffect, useRef, type ReactNode } from 'react'
import { Button } from '../../components/Button'
import { problemCopy, type ProblemContext, type ProblemKind } from './problemCopy'
import './photos.css'

/**
 * One photo problem. The headline takes the focus when it appears, so it is read
 * out and the fix and the buttons come next.
 */
export function PhotoProblem({ kind, context, level: Heading = 'h3', pending = false, onPrimary, onSecondary, onTertiary, children }: {
  kind: ProblemKind
  context?: ProblemContext
  level?: 'h2' | 'h3'
  pending?: boolean
  /** Left out when the panel sits in a form that submits with the primary button. */
  onPrimary?: () => void
  onSecondary?: () => void
  onTertiary?: () => void
  children?: ReactNode
}) {
  const copy = problemCopy(kind, context)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [copy.headline])
  return (
    <div className="photo-problem">
      <Heading ref={heading} tabIndex={-1}>{copy.headline}</Heading>
      <p>{copy.fix}</p>
      {copy.note && <p className="photo-problem__note">{copy.note}</p>}
      {children}
      <div className="photo-problem__actions">
        <Button variant="primary" type={onPrimary ? 'button' : 'submit'} pending={pending} onClick={onPrimary}>{copy.primary}</Button>
        {copy.secondary && <Button variant="quiet" disabled={pending} onClick={onSecondary}>{copy.secondary}</Button>}
        {copy.tertiary && <Button variant="quiet" disabled={pending} onClick={onTertiary}>{copy.tertiary}</Button>}
      </div>
    </div>
  )
}
