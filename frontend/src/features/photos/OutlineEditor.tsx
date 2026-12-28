import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState, type PointerEvent } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { photos } from '../../api/endpoints'
import type { Photo } from '../../api/types'
import { Button } from '../../components/Button'
import { CoffeeBag } from '../../components/CoffeeBag'
import { useToast } from '../../components/toast-context'
import { bagSize, portraitWidth } from '../shelf/bagHeight'
import type { FlavourFamily } from '../shelf/flavourFamily'
import { DEFAULT_OUTLINE, moveByKey, nearestPoint, outlineUsable, placePoint, POINT_NAMES, type Point } from './photoOutline'
import { cachePhoto } from './useBagPicture'
import { PhotoProblem } from './PhotoProblem'
import { probePhoto } from './probePhoto'

const percent = (value: number) => `${Math.round(value * 1000) / 10}%`
const where = (name: string, { x, y }: Point) => `${name}, ${percent(x)} across, ${percent(y)} down`

/**
 * Six points pulled to the edges of one bag, by pointer or with the arrow keys
 * (Shift moves further). Nothing is stored until the caller takes them.
 */
export function OutlineFitter({ src, initial, coffeeName, purchasedMg, family, saveLabel, cancelLabel, pending = false, error, onSave, onCancel, onRemove, onBroken }: {
  src: string
  initial: Point[] | null
  coffeeName: string
  purchasedMg: number | undefined
  family: FlavourFamily
  saveLabel: string
  cancelLabel: string
  pending?: boolean
  error?: unknown
  onSave: (outline: Point[]) => void
  onCancel: () => void
  onRemove?: () => void
  /** The image did not load. */
  onBroken?: () => void
}) {
  // Until a point is moved the outline follows the stored one, should that change.
  const [edited, setOutline] = useState<Point[] | null>(null)
  const outline = edited ?? initial ?? DEFAULT_OUTLINE
  const [moved, setMoved] = useState('')
  const [broken, setBroken] = useState(false)
  const [naturalWidth, setNaturalWidth] = useState(0)
  const [refused, setRefused] = useState(false)
  const headingId = useId()
  // One drag at a time: a second finger must not steer the first finger's point.
  const dragging = useRef<{ pointer: number; index: number; target: Element } | null>(null)
  // Set as Save is pressed: the mutation's own state only reaches the next render.
  const sending = useRef(false)
  const frame = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const resumeEditing = useRef(false)
  useEffect(() => heading.current?.focus(), [])

  useEffect(() => {
    if (error) sending.current = false // a save that failed frees the points again
  }, [error])
  function submit(send: () => void) {
    sending.current = true
    send()
  }

  function move(index: number, next: Point[]) {
    if (sending.current) return
    setOutline(next)
    setMoved(where(POINT_NAMES[index], next[index]))
  }

  function press(pressed: number, event: PointerEvent<HTMLButtonElement>) {
    const box = frame.current?.getBoundingClientRect()
    const held = dragging.current
    event.preventDefault() // keeps the focus where it is put here
    if (!box || sending.current || held?.target.hasPointerCapture(held.pointer)) return
    const index = nearestPoint(outline, event.clientX - box.left, event.clientY - box.top, box.width, box.height, pressed)
    dragging.current = { pointer: event.pointerId, index, target: event.currentTarget }
    frame.current?.querySelectorAll('button')[index]?.focus()
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function drag(event: PointerEvent<HTMLButtonElement>) {
    const box = frame.current?.getBoundingClientRect()
    const held = dragging.current
    if (!box?.width || !box.height || held?.pointer !== event.pointerId) return
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    const { index } = held
    move(index, placePoint(outline, index, {
      x: (event.clientX - box.left) / box.width,
      y: (event.clientY - box.top) / box.height,
    }))
  }

  // A photo wider than its view (the phone layout) opens with the outline in the middle.
  function centreOutline() {
    const box = frame.current
    const view = box?.parentElement
    if (!box || !view) return
    const xs = outline.map((p) => p.x)
    const middle = (Math.min(...xs) + Math.max(...xs)) / 2
    view.scrollLeft = (view.scrollWidth - box.offsetWidth) / 2 + middle * box.offsetWidth - view.clientWidth / 2
  }

  useEffect(() => {
    if (refused || !resumeEditing.current) return
    resumeEditing.current = false
    frame.current?.querySelector?.('button')?.focus()
  }, [refused])

  const size = bagSize(purchasedMg)
  // Sharp enough for the coffee page header on a screen with two pixels per CSS pixel.
  const across = Math.round((Math.max(...outline.map((p) => p.x)) - Math.min(...outline.map((p) => p.x))) * naturalWidth)
  const soft = naturalWidth > 0 && outlineUsable(outline) && across < 2 * portraitWidth(purchasedMg)
  const crossed = refused && !outlineUsable(outline)
  const reset = () => {
    setRefused(false)
    setOutline(DEFAULT_OUTLINE)
    setMoved('Outline reset')
  }
  const shape = outline.map((p) => `${p.x * 100},${p.y * 100}`).join(' ')
  const editorFrame = (
    <div className="outline-editor__frame" ref={frame}>
      <img src={src} alt={`Photo of ${coffeeName} being outlined`} onError={() => { setBroken(true); onBroken?.() }} onLoad={(event) => { setNaturalWidth(event.currentTarget.naturalWidth); centreOutline() }} />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path className="outline-editor__outside" fillRule="evenodd" d={`M0 0H100V100H0Z M${shape}Z`} />
        <polygon points={shape} />
      </svg>
      {outline.map((point, index) => (
        <button
          key={POINT_NAMES[index]}
          type="button"
          className="outline-editor__point"
          style={{ left: percent(point.x), top: percent(point.y) }}
          aria-label={where(POINT_NAMES[index], point)}
          onKeyDown={(event) => {
            const next = moveByKey(outline, index, event.key, event.shiftKey)
            if (!next) return
            event.preventDefault()
            move(index, next)
          }}
          disabled={pending}
          onPointerDown={(event) => press(index, event)}
          onPointerMove={(event) => drag(event)}
        />
      ))}
    </div>
  )

  if (crossed && !broken) {
    return (
      <section className="outline-editor outline-editor--crossed">
        <div className="outline-editor__crossed-picture">
          <div className="outline-editor__work">{editorFrame}</div>
        </div>
        <div className="outline-editor__main">
          <p className="visually-hidden" role="status">{moved}</p>
          <PhotoProblem
            kind="crossed"
            level="h3"
            onPrimary={reset}
            onSecondary={() => {
              resumeEditing.current = true
              setRefused(false)
            }}
          />
        </div>
      </section>
    )
  }

  return (
    <section className={broken ? 'outline-editor outline-editor--broken' : 'outline-editor'} aria-labelledby={headingId}>
      {!broken && (
        <figure className="outline-editor__preview">
          <CoffeeBag
            width={size.width}
            fullHeight={size.height}
            height={size.height}
            family={family}
            opened={false}
            number=""
            photo={{ src, outline }}
          />
          <figcaption>How it will stand on your shelf</figcaption>
        </figure>
      )}
      <div className="outline-editor__main">
        <h3 id={headingId} ref={heading} tabIndex={-1}>Fit the outline to your bag</h3>
        <p>Pull the six points to the edges of one bag. Everything outside is left off the shelf.</p>
        {broken ? (
          <p className="field__error" role="alert">This photo didn’t load, so there is nothing to outline. Close this and try again.</p>
        ) : (
          <div className="outline-editor__stage">
            <div className="outline-editor__work">
              {editorFrame}
              <p className="field__hint">Use Tab to reach a point and the arrow keys to move it. Hold Shift to move further.</p>
            </div>
          </div>
        )}
        <p className="visually-hidden" role="status">{moved}</p>
        {soft && !broken && (
          <p className="outline-editor__soft">
            <strong>This bag is only {across} pixels wide in the photo</strong>
            It will look soft when shown large. A closer photo is sharper, but you can use this one.
          </p>
        )}
        {Boolean(error) && <p className="form-banner" role="alert">{errorMessage(error)}</p>}
        <div className="outline-editor__actions">
          <Button variant="primary" disabled={broken} pending={pending} onClick={() => (outlineUsable(outline) ? submit(() => onSave(outline)) : setRefused(true))}>{saveLabel}</Button>
          <Button variant="quiet" disabled={pending} onClick={onCancel}>{cancelLabel}</Button>
          {!crossed && <Button variant="quiet" disabled={broken || pending} onClick={reset}>Reset the outline</Button>}
          {onRemove && (
            <Button variant="quiet" disabled={pending} onClick={() => submit(onRemove)}>Use the drawn bag</Button>
          )}
        </div>
      </div>
    </section>
  )
}

/** The fitter for a photo already stored. */
export function OutlineEditor({ photo, draft, coffeeName, purchasedMg, family, onClose, onShowCurrent, onAddNew }: {
  photo: Photo
  /** Points fitted before the upload that could not be saved with it. */
  draft?: Point[]
  coffeeName: string
  purchasedMg: number | undefined
  family: FlavourFamily
  onClose: () => void
  onShowCurrent?: () => void
  onAddNew?: () => void
}) {
  const [gone, setGone] = useState(false)
  const qc = useQueryClient()
  const { notify } = useToast()
  // The answer to a save may arrive after another photo's editor has taken this one's place.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const save = useMutation({
    mutationFn: (value: Point[] | null) => photos.update(photo.id, { outline: value }),
    networkMode: 'always', // offline it says so at once, and the points stay free
    onSuccess: async (saved) => {
      await cachePhoto(qc, saved)
      notify(saved.outline ? 'Outline saved' : 'Outline removed. The drawn bag is back on the shelf.')
      if (mounted.current) onClose()
    },
  })
  if (gone || (save.error instanceof ApiError && save.error.status === 404)) {
    return <PhotoProblem kind="removed" onPrimary={onShowCurrent ?? onClose} onSecondary={onAddNew ?? onClose} />
  }
  return (
    <OutlineFitter
      onBroken={() => void probePhoto(photo).then((kind) => mounted.current && setGone(kind === 'removed'))}
      src={photo.file_url}
      initial={draft ?? photo.outline}
      coffeeName={coffeeName}
      purchasedMg={purchasedMg}
      family={family}
      saveLabel="Save the outline"
      cancelLabel="Cancel"
      pending={save.isPending}
      error={save.error}
      onSave={(value) => save.mutate(value)}
      onCancel={onClose}
      onRemove={photo.outline ? () => save.mutate(null) : undefined}
    />
  )
}
