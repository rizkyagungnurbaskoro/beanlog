import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { photos } from '../../api/endpoints'
import type { Bag, Photo, PhotoKind } from '../../api/types'
import { Button } from '../../components/Button'
import { CoffeeBag } from '../../components/CoffeeBag'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { ErrorState, StaleNotice } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'
import './photos.css'
import { bagSize } from '../shelf/bagHeight'
import { OutlineEditor, OutlineFitter } from './OutlineEditor'
import type { Point } from './photoOutline'
import { cachePhoto, useBagPicture } from './useBagPicture'
import type { FlavourFamily } from '../shelf/flavourFamily'
import { MAX_PHOTOS, PHOTO_TYPES, photoFileProblem } from './photoRules'

const KIND_LABEL: Record<PhotoKind, string> = { package: 'Packaging', label: 'Label', other: 'Other' }

function sizeLabel(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** Object URL for a local preview, created in the event handler and revoked on replace/unmount. */
function usePreviewUrl(): [string | null, (file: File | null) => void] {
  const [url, setUrl] = useState<string | null>(null)
  const current = useRef<string | null>(null)
  useEffect(() => () => {
    if (current.current) URL.revokeObjectURL(current.current)
  }, [])
  const set = (file: File | null) => {
    if (current.current) URL.revokeObjectURL(current.current)
    current.current = file ? URL.createObjectURL(file) : null
    setUrl(current.current)
  }
  return [url, set]
}

/**
 * The bag rising in its full-size shape: as much of its bottom as has been sent.
 * It is the outlined bag of the chosen photo, or the drawn colour without an outline.
 */
function FillingBag({ src, outline, width, fullHeight, progress, family }: {
  src: string | null
  outline: Point[] | null
  width: number
  fullHeight: number
  progress: number
  family: FlavourFamily
}) {
  const picture = useBagPicture(src && outline ? { src, outline } : null, width, fullHeight)
  const canvas = useRef<HTMLCanvasElement>(null)
  const height = Math.round(fullHeight * progress)
  useLayoutEffect(() => {
    if (picture) canvas.current?.getContext('2d')?.drawImage(picture, 0, 0)
  }, [picture])
  return (
    <span className="coffee-bag" style={{ width, height: fullHeight }} aria-hidden="true">
      <span className="coffee-bag__ghost" />
      <span className="coffee-bag__body" style={{ height }}>
        <span className="coffee-bag__window" style={{ top: 0 }}>
          {picture ? (
            <canvas ref={canvas} width={picture.width} height={picture.height} style={{ width, height: fullHeight }} />
          ) : (
            <span className="coffee-bag__skin" style={{ top: height - fullHeight, backgroundColor: `var(--flavour-${family})` }} />
          )}
        </span>
        {height > 0 && <span className="coffee-bag__tie" style={{ top: -3 }} />}
      </span>
    </span>
  )
}

interface UploadProps {
  coffeeId: number
  coffeeName: string
  bags: Bag[]
  family: FlavourFamily
  /** The coffee already has a photo, so this one is an extra and not the shelf one. */
  another: boolean
  /** `unsaved` holds the fitted points when the photo arrived but its outline did not. */
  onUploaded: (photo: Photo, unsaved: Point[] | null) => void
  disabled?: boolean
}

/** Choose (or drop) a photo, then watch the bag fill while it uploads. Server validation remains authoritative. */
export function PhotoUploader({ coffeeId, coffeeName, bags, family, another, onUploaded, disabled }: UploadProps) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const inputId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const abort = useRef<AbortController | null>(null)
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [kind, setKind] = useState<PhotoKind>('package')
  const [bagId, setBagId] = useState('')
  const [progress, setProgress] = useState(0)
  const [preview, setPreview] = usePreviewUrl()
  const [outline, setOutline] = useState<Point[] | null>(null)
  const [fitting, setFitting] = useState(false)
  const [savingOutline, setSavingOutline] = useState(false)
  // The fitting step replaces the whole uploader, so focus is put back when it ends.
  const refocus = useRef(false)
  const takeFocus = (heading: HTMLHeadingElement | null) => {
    if (!heading || !refocus.current) return
    refocus.current = false
    heading.focus()
  }
  const takeStartFocus = (start: HTMLDivElement | null) => {
    if (!start || !refocus.current) return
    refocus.current = false
    start.querySelector?.('button')?.focus()
  }

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['photos', coffeeId] })
    invalidateCatalog(qc)
  }
  const upload = useMutation({
    mutationFn: async ({ file, outline }: { file: File; outline: Point[] | null }) => {
      setProgress(0)
      setSavingOutline(false)
      abort.current = new AbortController()
      const meta = { kind, bag_id: bagId ? Number(bagId) : undefined }
      const photo = await photos.upload(coffeeId, file, meta, setProgress, abort.current.signal)
      if (!outline) return { photo, unsaved: null }
      setSavingOutline(true)
      try {
        await cachePhoto(qc, await photos.update(photo.id, { outline }))
        return { photo, unsaved: null }
      } catch {
        return { photo, unsaved: outline }
      }
    },
    retry: false,
    // Offline the send fails at once. A queued one would start later, out of Stop's reach.
    networkMode: 'always',
    onSuccess: ({ photo, unsaved }) => {
      if (unsaved) notify('Photo added, but its outline was not saved. Save it again below.', 'error')
      else notify('Photo added')
      close()
      refresh()
      onUploaded(photo, unsaved)
    },
    onError: (error) => {
      if (error.name !== 'AbortError') return
      refocus.current = true
      upload.reset()
      setProgress(0)
      notify('Upload stopped')
      refresh() // the server may already have had the whole file
    },
  })

  function choose(f: File | undefined) {
    upload.reset()
    setProgress(0)
    const p = f ? photoFileProblem(f) : null
    setProblem(p)
    setFile(f && !p ? f : null)
    setPreview(f && !p ? f : null)
    setOutline(null)
    if (!f && inputRef.current) inputRef.current.value = ''
  }

  function close() {
    refocus.current = true
    choose(undefined)
    setOpen(false)
  }

  if (disabled) return <p className="field__hint">This coffee already has {MAX_PHOTOS} photos. Delete one to add another.</p>
  const title = another ? 'Add another photo' : 'Add a photo of the bag'
  if (!open) {
    return (
      <div className="uploader__start" ref={takeStartFocus}>
        <Button variant="secondary" onClick={() => { refocus.current = true; setOpen(true) }}>{title}</Button>
        {another && <span className="field__hint">The label, the back, or the beans.</span>}
      </div>
    )
  }

  const bag = bags.find((b) => b.status === 'active' && b.remaining_weight_mg > 0)
  const size = bagSize(bag?.purchased_weight_mg)
  const percent = Math.round(progress * 100)
  const days = bag?.freshness.days_since_roast
  const number = days === null || days === undefined ? '?' : String(days)
  // The first photo stands on the shelf, so its bag is fitted before it is sent.
  const unfitted = !another && !outline
  const send = (f: File, points: Point[] | null) => upload.mutate({ file: f, outline: points })
  const leaveFitting = () => {
    refocus.current = true
    setFitting(false)
  }
  if (fitting && file && preview) {
    return (
      <OutlineFitter
        src={preview}
        initial={outline}
        coffeeName={coffeeName}
        purchasedMg={bag?.purchased_weight_mg}
        family={family}
        saveLabel="Use this bag"
        cancelLabel="Choose another photo"
        onSave={(points) => {
          setOutline(points)
          leaveFitting()
          send(file, points)
        }}
        onCancel={() => {
          leaveFitting()
          choose(undefined)
        }}
      />
    )
  }
  return (
    <div className="uploader">
      <figure className="uploader__bag">
        {upload.isPending ? (
          <FillingBag src={preview} outline={outline} width={size.width} fullHeight={size.height} progress={progress} family={family} />
        ) : (
          <CoffeeBag width={size.width} fullHeight={size.height} height={size.height} family={family} opened={false} number={number} />
        )}
        <figcaption>
          {upload.isPending ? 'The bag fills as the photo uploads' : 'The drawn bag stays until your photo is ready'}
        </figcaption>
      </figure>
      {upload.isPending && file ? (
        <div className="uploader__main">
          <h3 ref={takeFocus} tabIndex={-1}>Adding your photo</h3>
          <p className="uploader__percent figure-type">{percent}%</p>
          <div className="uploader__progress" role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
            <div style={{ width: `${percent}%` }} />
          </div>
          <p><strong>{progress > 0 ? sizeLabel(progress * file.size) : '0 KB'} of {sizeLabel(file.size)} sent</strong></p>
          <p className="uploader__file muted">{file.name}. Keep this page open until it finishes.</p>
          <Button variant="quiet" disabled={savingOutline} onClick={() => abort.current?.abort()}>Stop the upload</Button>
        </div>
      ) : (
        <div className="uploader__main">
          <h3 ref={takeFocus} tabIndex={-1}>{title}</h3>
          <p>{another ? 'The label, the back, or the beans.' : 'It stands on your shelf in place of the drawn bag. You can change it or take it off at any time.'}</p>
          <div
            className="uploader__drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault()
              choose(e.dataTransfer.files[0])
            }}
          >
            {preview ? (
              <img src={preview} alt="Preview of the selected photo" className="uploader__preview" />
            ) : (
              <p className="uploader__lead">Drop a photo here<span>or pick one from this device</span></p>
            )}
            <div className="uploader__pick">
              <label htmlFor={inputId} className={file ? 'btn btn--secondary' : 'btn btn--primary'}>
                {file ? 'Choose another photo' : 'Choose a photo'}
              </label>
              <input
                ref={inputRef}
                id={inputId}
                className="visually-hidden"
                type="file"
                accept={PHOTO_TYPES.join(',')}
                onChange={(e) => choose(e.target.files?.[0])}
              />
            </div>
          </div>
          <p className="field__hint">JPEG, PNG or WebP, up to 10 MB.</p>
          {problem && <p className="field__error" role="alert">{problem}</p>}
          {file && (
            <>
              <p className="uploader__file">{file.name}, {sizeLabel(file.size)}</p>
              <div className="form-grid">
                <Field label="Shows">
                  <select className="select" value={kind} onChange={(e) => setKind(e.target.value as PhotoKind)}>
                    <option value="package">Packaging</option>
                    <option value="label">Label</option>
                    <option value="other">Other</option>
                  </select>
                </Field>
                {bags.length > 0 && (
                  <Field label="Bag" hint="Link the photo to a specific purchase.">
                    <select className="select" value={bagId} onChange={(e) => setBagId(e.target.value)}>
                      <option value="">Not a specific bag</option>
                      {bags.map((b) => (
                        <option key={b.id} value={b.id}>
                          Bag #{b.id}, roasted {formatDate(b.roast_date)}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
              </div>
              {upload.isError && <p className="field__error" role="alert">{errorMessage(upload.error)}</p>}
            </>
          )}
          {!another && (
            <dl className="uploader__tips">
              <dt>Stand the bag upright and get close</dt>
              <dd>You trim the background in the next step, so a busy counter is fine.</dd>
              <dt>Where you took it stays private</dt>
              <dd>Location data is removed from the file before it is saved.</dd>
            </dl>
          )}
          <div className="uploader__actions">
            {file && (
              <Button variant="primary" onClick={() => (unfitted ? setFitting(true) : send(file, outline))}>
                {unfitted ? 'Fit the outline' : upload.isError ? 'Try the upload again' : 'Upload photo'}
              </Button>
            )}
            {file && outline && <Button variant="quiet" onClick={() => setFitting(true)}>Adjust the outline</Button>}
            <Button variant="quiet" onClick={close}>{another ? 'Cancel' : 'Keep the drawn bag'}</Button>
          </div>
        </div>
      )}
    </div>
  )
}

export function PhotoManager({ coffeeId, coffeeName, bags, family }: {
  coffeeId: number
  coffeeName: string
  bags: Bag[]
  family: FlavourFamily
}) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const list = useQuery({ queryKey: ['photos', coffeeId], queryFn: () => photos.list(coffeeId) })
  const [toDelete, setToDelete] = useState<Photo | null>(null)
  const [outlining, setOutlining] = useState<{ id: number; draft?: Point[]; photo?: Photo } | null>(null)
  const outlineButton = useRef<HTMLSpanElement>(null)
  const [broken, setBroken] = useState<Set<number>>(new Set())

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['photos', coffeeId] })
    invalidateCatalog(qc)
  }
  const makePrimary = useMutation({
    mutationFn: (id: number) => photos.update(id, { is_primary: true }),
    onSuccess: () => {
      refresh()
      notify('Shelf photo changed')
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: (id: number) => photos.remove(id),
    onSuccess: (_, id) => {
      if (outlining?.id === id) setOutlining(null)
      setToDelete(null)
      refresh()
      notify('Photo deleted')
    },
  })

  if (list.isError && !list.data) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />
  const items = list.data?.items ?? []
  const outlined = items.find((p) => p.id === outlining?.id) ?? outlining?.photo
  const closeOutline = () => {
    setOutlining(null)
    outlineButton.current?.querySelector('button')?.focus()
  }

  return (
    <div className="photo-manager">
      {list.isError && <StaleNotice title="Photos could not be refreshed" error={list.error} onRetry={() => void list.refetch()} />}
      {items.length > 0 ? (
        <ul className="photo-grid">
          {items.map((p) => (
            <li key={p.id} className="photo-tile">
              {broken.has(p.id) ? (
                <div className="photo-tile__missing">Image file missing</div>
              ) : (
                <img
                  src={p.file_url}
                  alt={`${KIND_LABEL[p.kind]} photo of ${coffeeName}${p.caption ? `: ${p.caption}` : ''}`}
                  loading="lazy"
                  decoding="async"
                  onError={() => setBroken((s) => new Set(s).add(p.id))}
                />
              )}
              <div className="photo-tile__meta">
                <span>
                  {KIND_LABEL[p.kind]}
                  {p.bag_id ? ` · bag #${p.bag_id}` : ''}
                </span>
                {p.is_primary ? (
                  <>
                    <span className="photo-tile__primary">On your shelf</span>
                    <span ref={outlineButton}>
                      <Button size="sm" variant="quiet" aria-expanded={outlining?.id === p.id} onClick={() => setOutlining({ id: p.id })}>
                        {p.outline ? 'Adjust the outline' : 'Fit the outline'}
                      </Button>
                    </span>
                  </>
                ) : (
                  <Button size="sm" variant="quiet" pending={makePrimary.isPending && makePrimary.variables === p.id} onClick={() => makePrimary.mutate(p.id)}>
                    Put on the shelf
                  </Button>
                )}
                <Button size="sm" variant="quiet" onClick={() => { remove.reset(); setToDelete(p) }} aria-label={`Delete ${KIND_LABEL[p.kind].toLowerCase()} photo`}>
                  Delete
                </Button>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        list.isSuccess && <p className="muted">No photos yet. Packaging and label photos help you recognise the bag later.</p>
      )}
      {outlined && (
        <OutlineEditor
          key={outlined.id}
          photo={outlined}
          draft={outlining?.draft}
          coffeeName={coffeeName}
          purchasedMg={bags.find((b) => b.status === 'active')?.purchased_weight_mg}
          family={family}
          onClose={closeOutline}
        />
      )}
      <PhotoUploader
        coffeeId={coffeeId}
        coffeeName={coffeeName}
        bags={bags}
        family={family}
        another={items.length > 0}
        onUploaded={(photo, unsaved) => {
          if (unsaved) setOutlining({ id: photo.id, draft: unsaved, photo })
        }}
        disabled={items.length >= MAX_PHOTOS}
      />

      <Dialog
        open={toDelete !== null}
        title="Delete this photo?"
        description="The image file is removed from this computer. This cannot be undone."
        onClose={() => setToDelete(null)}
        busy={remove.isPending}
      >
        {remove.isError && <p className="form-banner">{errorMessage(remove.error)}</p>}
        <div className="dialog__actions">
          <Button variant="quiet" onClick={() => setToDelete(null)} disabled={remove.isPending}>
            Keep photo
          </Button>
          <Button variant="danger-solid" pending={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete.id)}>
            Delete photo
          </Button>
        </div>
      </Dialog>
    </div>
  )
}
