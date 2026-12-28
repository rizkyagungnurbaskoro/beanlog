import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useContext, useEffect, useId, useRef, useState, useSyncExternalStore, type RefObject } from 'react'
import { ApiError, errorMessage } from '../../api/client'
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
import { cachePhoto } from './useBagPicture'
import { probePhoto } from './probePhoto'
import { FillingBag, PhotoProblemPicture } from './PhotoProblemPicture'
import type { FlavourFamily } from '../shelf/flavourFamily'
import { MAX_PHOTOS, PHOTO_TYPES, photoFileKind } from './photoRules'
import { AuthContext } from '../../auth/auth-context'
import { isLeaving } from '../../auth/session'
import { holdUpload, takeUpload } from './pendingUpload'
import { PhotoProblem } from './PhotoProblem'
import { isHeicFormat, maybeStored, problemCopy, sniffType, uploadProblem, type ProblemContext, type ProblemKind } from './problemCopy'

const isGone = (error: unknown) => error instanceof ApiError && error.status === 404

const focusOnShow = (element: HTMLElement | null) => element?.focus()

const KIND_LABEL: Record<PhotoKind, string> = { package: 'Packaging', label: 'Label', other: 'Other' }

function sizeLabel(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

const PHONE = '(max-width: 640px)'
function usePhone(): boolean {
  return useSyncExternalStore(
    (changed) => {
      if (typeof window.matchMedia !== 'function') return () => {}
      const media = window.matchMedia(PHONE)
      media.addEventListener('change', changed)
      return () => media.removeEventListener('change', changed)
    },
    () => typeof window.matchMedia === 'function' && window.matchMedia(PHONE).matches,
    () => false,
  )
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
  /** Filled with a way for the list to open the chooser. */
  openerRef?: RefObject<(() => void) | null>
  /** Takes the person to the photos' delete buttons. */
  onPickDelete?: () => void
}

interface Attempt {
  file: File
  outline: Point[] | null
  kind: PhotoKind
  bagId: string
}


/** The coffee's photos, to say which one a chosen file is. */
function PhotoChoices({ photos: items, disabled, onPick }: { photos: Photo[]; disabled: boolean; onPick: (photo: Photo) => void }) {
  return (
    <div className="photo-problem__choices" role="group" aria-label="Which photo is it?">
      <p>Which one is it? Choose it to put it on the shelf.</p>
      {items.map((p, i) => (
        <button key={p.id} type="button" disabled={disabled} aria-label={`Put photo ${i + 1} on the shelf`} onClick={() => onPick(p)}>
          <img src={p.file_url} alt="" />
        </button>
      ))}
    </div>
  )
}

/** Choose (or drop) a photo, then watch the bag fill while it uploads. Server validation remains authoritative. */
export function PhotoUploader({ coffeeId, coffeeName, bags, family, another, onUploaded, disabled, openerRef, onPickDelete }: UploadProps) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const inputId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const abort = useRef<AbortController | null>(null)
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  /** A file refused before it was sent. */
  const [refused, setRefused] = useState<{ kind: ProblemKind; file: File } | null>(null)
  /** What the bytes of the last failed file really are. */
  const [actual, setActual] = useState<string | null>(null)
  // A file whose first attempt may have arrived: its "duplicate" answer is a success.
  const unsure = useRef<File | null>(null)
  const account = useContext(AuthContext)?.state.account.public_id
  const phone = usePhone()
  /** The photos to pick the duplicate from, when there is more than one it could be. */
  const [choices, setChoices] = useState<Photo[] | null>(null)
  /** The photo is stored, but which one it is must be picked before its outline can follow. */
  const [added, setAdded] = useState(false)
  const [kind, setKind] = useState<PhotoKind>('package')
  const [bagId, setBagId] = useState('')
  const [progress, setProgress] = useState(0)
  const [preview, setPreview] = usePreviewUrl()
  const [measured, setMeasured] = useState<{ src: string; width: number; height: number } | null>(null)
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
  useEffect(() => {
    if (!preview || typeof Image === 'undefined') return
    const image = new Image()
    image.onload = () => setMeasured({ src: preview, width: image.naturalWidth, height: image.naturalHeight })
    image.src = preview
    return () => {
      image.onload = null
    }
  }, [preview])

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['photos', coffeeId] })
    invalidateCatalog(qc)
  }
  const saveOutline = async (photo: Photo, outline: Point[] | null) => {
    if (!outline) return { photo, unsaved: null }
    setSavingOutline(true)
    try {
      await cachePhoto(qc, await photos.update(photo.id, { outline }))
      return { photo, unsaved: null }
    } catch {
      return { photo, unsaved: outline }
    }
  }
  const upload = useMutation({
    mutationFn: async ({ file, outline, kind, bagId }: Attempt) => {
      setProgress(0)
      setSavingOutline(false)
      setActual(null)
      abort.current = new AbortController()
      const meta = { kind, bag_id: bagId ? Number(bagId) : undefined }
      try {
        return await saveOutline(await photos.upload(coffeeId, file, meta, setProgress, abort.current.signal), outline)
      } catch (error) {
        const problem = uploadProblem(error)
        if (problem === 'duplicate' && unsure.current === file) {
          // Without an outline there is nothing more to write, so which photo matched does not matter.
          if (!outline) return { photo: null, unsaved: null }
          // The server does not say which photo matched, and names repeat: only a lone photo is certain.
          // Otherwise it still counts as added, and the person picks it with the outline kept.
          const items = await photos.list(coffeeId).then((list) => list.items, () => null)
          if (items?.length === 1) return saveOutline(items[0], outline)
          return { photo: null, unsaved: outline, items }
        }
        if (problem === 'limit') refresh() // the list here is behind
        if (maybeStored(error) || (error as Error).name === 'AbortError') unsure.current = file
        if (problem === 'mismatch') setActual(await sniffType(file))
        // Held here, not in a callback: signing out unmounts this component.
        if (problem === 'signedOut' && account && !isLeaving()) holdUpload({ account, coffeeId, file, outline, kind, bagId })
        throw error
      }
    },
    retry: false,
    // Offline the send fails at once. A queued one would start later, out of Stop's reach.
    networkMode: 'always',
    onSuccess: (result) => {
      const { photo, unsaved } = result
      if (!photo && unsaved) {
        notify('Photo added')
        setChoices(('items' in result && result.items) || null)
        setAdded(true)
        return refresh()
      }
      if (unsaved) notify('Photo added, but its outline was not saved. Save it again below.', 'error')
      else notify('Photo added')
      close()
      refresh()
      if (photo) onUploaded(photo, unsaved)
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
  const shelved = (photo: Photo) => {
    if (outline) notify('Check the outline below, then save it')
    else notify(photo.is_primary ? 'It is already on your shelf' : 'Shelf photo changed')
    // The points fitted to the file go on to that photo's editor, to be saved there.
    const draft = outline
    close()
    refresh()
    if (draft) onUploaded(photo, draft)
  }
  const shelve = useMutation({
    mutationFn: async (picked: Photo | null) => {
      let photo = picked
      if (!photo) {
        const { items } = await photos.list(coffeeId)
        if (items.length !== 1) return { photo: null, items }
        photo = items[0]
      }
      if (!photo.is_primary) await photos.update(photo.id, { is_primary: true })
      return { photo, items: [] }
    },
    networkMode: 'always',
    onSuccess: ({ photo, items }) => (photo ? shelved(photo) : setChoices(items)),
    onError: (e) => notify(errorMessage(e), 'error'),
  })

  function choose(f: File | undefined) {
    inputRef.current?.removeAttribute('capture')
    upload.reset()
    setChoices(null)
    setAdded(false)
    setProgress(0)
    const kind = f ? photoFileKind(f) : null
    setRefused(f && kind ? { kind, file: f } : null)
    setFile(f && !kind ? f : null)
    setPreview(f && !kind ? f : null)
    setOutline(null)
    // Cleared so the same file, once renamed or fixed, can be chosen again.
    if ((!f || kind) && inputRef.current) inputRef.current.value = ''
  }

  useEffect(() => {
    if (!openerRef) return
    openerRef.current = () => {
      refocus.current = true
      setOpen(true)
    }
    return () => {
      openerRef.current = null
    }
  }, [openerRef])

  // An upload that a sign-out cut off starts again. Deferred, so a double-run effect sends it once.
  useEffect(() => {
    if (!account) return
    const timer = setTimeout(() => {
      const held = takeUpload(account, coffeeId)
      if (!held) return
      setOpen(true)
      setFile(held.file)
      setPreview(held.file)
      setOutline(held.outline)
      setKind(held.kind)
      setBagId(held.bagId)
      upload.mutate(held)
    })
    return () => clearTimeout(timer)
    // Only the identity of what is shown starts this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account, coffeeId])

  function close() {
    refocus.current = true
    choose(undefined)
    setOpen(false)
  }

  if (disabled && !file) return <p className="field__hint">This coffee already has {MAX_PHOTOS} photos. Delete one to add another.</p>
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
  const send = (f: File, points: Point[] | null) => upload.mutate({ file: f, outline: points, kind, bagId })
  const failure = refused?.kind ?? (upload.isError && upload.error.name !== 'AbortError' ? uploadProblem(upload.error) : null)
  const phoneFormat = phone && failure === 'format' && isHeicFormat(refused?.file ?? file)
  const pick = (camera = false) => {
    const input = inputRef.current
    if (!input) return
    if (camera) input.setAttribute('capture', 'environment')
    else input.removeAttribute('capture')
    input.click?.()
  }
  const retrying = failure === 'network' || failure === 'busy' || failure === 'server' || failure === 'signedOut' || failure === 'other'
  function onPrimary() {
    if (phoneFormat) return pick(true)
    if (retrying) return void (file && send(file, outline))
    if (failure === 'duplicate') return shelve.mutate(null)
    if (failure !== 'limit') return pick()
    // Only the message goes: the file and its outline wait for the room to be made.
    upload.reset()
    onPickDelete?.()
  }
  function onSecondary() {
    if (phoneFormat || failure === 'duplicate' || failure === 'network') return pick()
    close()
  }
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
        onBroken={() => {
          leaveFitting()
          choose(undefined)
          setRefused({ kind: 'damaged', file })
        }}
      />
    )
  }
  const problemContext: ProblemContext = {
    file: refused?.file ?? file ?? undefined,
    actual,
    percent,
    message: upload.error ? errorMessage(upload.error) : undefined,
    phone,
    maxDimension: measured?.src === preview ? Math.max(measured.width, measured.height) : undefined,
  }
  const retainedPicture = failure === 'network' || failure === 'duplicate' || failure === 'busy'
  return (
    <div className="uploader">
      <figure className="uploader__bag" data-photo-problem={failure ?? undefined}>
        {upload.isPending || retainedPicture ? (
          <FillingBag
            src={preview}
            outline={outline}
            width={size.width}
            fullHeight={size.height}
            progress={upload.isPending || failure === 'network' ? progress : 1}
            family={family}
            className={failure ? `photo-problem-picture photo-problem-picture--${failure}` : ''}
            picture={failure ?? undefined}
          />
        ) : failure ? (
          <PhotoProblemPicture
            kind={failure}
            context={problemContext}
            preview={preview}
            outline={outline}
            progress={progress}
            width={size.width}
            fullHeight={size.height}
            family={family}
            number={number}
          />
        ) : (
          <CoffeeBag width={size.width} fullHeight={size.height} height={size.height} family={family} opened={false} number={number} />
        )}
        <figcaption>
          {upload.isPending ? 'The bag fills as the photo uploads' : failure ? '' : 'The drawn bag stays until your photo is ready'}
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
      ) : added ? (
        <div className="uploader__main photo-problem">
          <h3 ref={focusOnShow} tabIndex={-1}>Photo added</h3>
          <p>Choose which photo it is, and the outline you fitted opens on it to be saved.</p>
          {choices && <PhotoChoices photos={choices} disabled={shelve.isPending} onPick={(p) => shelve.mutate(p)} />}
          <div className="photo-problem__actions">
            {!choices?.length && <Button variant="primary" pending={shelve.isPending} onClick={() => shelve.mutate(null)}>Choose the photo</Button>}
            <Button variant="quiet" disabled={shelve.isPending} onClick={close}>Leave the outline</Button>
          </div>
        </div>
      ) : (
        <div className="uploader__main">
          {failure ? (
            <PhotoProblem
              key={failure}
              kind={failure}
              context={problemContext}
              pending={shelve.isPending}
              onPrimary={onPrimary}
              onSecondary={onSecondary}
              onTertiary={close}
            >
              {failure === 'duplicate' && choices && <PhotoChoices photos={choices} disabled={shelve.isPending} onPick={(p) => shelve.mutate(p)} />}
            </PhotoProblem>
          ) : (
            <>
              <h3 ref={takeFocus} tabIndex={-1}>{title}</h3>
              <p>{another ? 'The label, the back, or the beans.' : 'It stands on your shelf in place of the drawn bag. You can change it or take it off at any time.'}</p>
            </>
          )}
          <div
            className={failure ? undefined : `uploader__drop${preview ? '' : ' uploader__drop--empty'}`}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault()
              choose(e.dataTransfer.files[0])
            }}
          >
            {preview && !failure ? (
              <img src={preview} alt="Preview of the selected photo" className="uploader__preview" />
            ) : (
              !failure && (
                <>
                  <p className="uploader__lead">Drop a photo here<span>or pick one from this device</span></p>
                  <span className="uploader__ghost" aria-hidden="true" />
                </>
              )
            )}
            <div className="uploader__pick">
              {!failure && (
                <label htmlFor={inputId} className={file ? 'btn btn--secondary' : 'btn btn--primary'}>
                  {file ? 'Choose another photo' : 'Choose a photo'}
                </label>
              )}
              <input
                ref={inputRef}
                id={inputId}
                className="visually-hidden"
                type="file"
                tabIndex={failure ? -1 : undefined}
                aria-label={failure ? 'Photo file' : undefined}
                accept={PHOTO_TYPES.join(',')}
                onChange={(e) => choose(e.target.files?.[0])}
              />
            </div>
          </div>
          {!failure && <p className="field__hint">JPEG, PNG or WebP, up to 10 MB.</p>}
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
            </>
          )}
          {!another && !failure && (
            <dl className="uploader__tips">
              <dt>Stand the bag upright and get close</dt>
              <dd>You trim the background in the next step, so a busy counter is fine.</dd>
              <dt>Where you took it stays private</dt>
              <dd>Location data is removed from the file before it is saved.</dd>
            </dl>
          )}
          <div className="uploader__actions">
            {file && !failure && (
              <Button variant="primary" onClick={() => (unfitted ? setFitting(true) : send(file, outline))}>
                {unfitted ? 'Fit the outline' : 'Upload photo'}
              </Button>
            )}
            {file && outline && !failure && <Button variant="quiet" onClick={() => setFitting(true)}>Adjust the outline</Button>}
            {!failure && <Button variant="quiet" onClick={close}>{another ? 'Cancel' : 'Keep the drawn bag'}</Button>}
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
  const [issue, setIssue] = useState<{ kind: 'removed' | 'fileMissing'; photo: Photo } | null>(null)
  const openerRef = useRef<(() => void) | null>(null)
  const grid = useRef<HTMLUListElement>(null)
  const deleteTitle = useRef<HTMLHeadingElement>(null)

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
    onError: (e, id) => {
      const photo = list.data?.items.find((p) => p.id === id)
      if (photo && isGone(e)) setIssue({ kind: 'removed', photo })
      else notify(errorMessage(e), 'error')
    },
  })
  const remove = useMutation({
    mutationFn: ({ photo }: { photo: Photo; addAgain?: boolean }) => photos.remove(photo.id),
    networkMode: 'always', // offline it says so at once
    onSuccess: (_, { photo, addAgain }) => {
      if (outlining?.id === photo.id) setOutlining(null)
      setToDelete(null)
      setIssue(null)
      refresh()
      notify('Photo deleted')
      if (addAgain) openerRef.current?.()
    },
    onError: (e, { photo }) => {
      if (isGone(e)) {
        setToDelete(null)
        setIssue({ kind: 'removed', photo })
      } else {
        setToDelete(photo)
      }
    },
  })
  useEffect(() => {
    if (remove.isError) deleteTitle.current?.focus()
  }, [remove.isError, remove.failureCount])

  if (list.isError && !list.data) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />
  const items = list.data?.items ?? []
  const outlined = items.find((p) => p.id === outlining?.id) ?? outlining?.photo
  /** An image that did not load: find out whether its entry or only its file is gone. */
  const inspect = async (photo: Photo) => {
    const kind = await probePhoto(photo)
    if (kind) setIssue({ kind, photo })
  }
  /** Leaves a problem about a photo that is gone and reads the list again. */
  const showCurrent = () => {
    setIssue(null)
    setOutlining(null)
    refresh()
  }
  const addNew = () => {
    showCurrent()
    openerRef.current?.()
  }
  const deletion = toDelete && {
    onShelf: toDelete.is_primary,
    returnsDrawn: toDelete.is_primary && !items.some((p) => p.id !== toDelete.id),
    answered: remove.error instanceof ApiError && remove.error.kind !== 'network',
  }
  const dialogCopy = problemCopy(remove.isError ? 'deleteFailed' : 'delete', deletion ?? {})
  const deleteBag = bags.find((b) => b.status === 'active' && b.remaining_weight_mg > 0)
  const deleteSize = bagSize(deleteBag?.purchased_weight_mg)
  const deleteDays = deleteBag?.freshness.days_since_roast
  const deleteNumber = deleteDays === null || deleteDays === undefined ? '?' : String(deleteDays)
  const closeOutline = () => {
    setOutlining(null)
    outlineButton.current?.querySelector('button')?.focus()
  }

  return (
    <div className="photo-manager">
      {list.isError && <StaleNotice title="Photos could not be refreshed" error={list.error} onRetry={() => void list.refetch()} />}
      {issue && (
        <PhotoProblem
          key={`${issue.kind}-${issue.photo.id}`}
          kind={issue.kind}
          pending={remove.isPending}
          onPrimary={issue.kind === 'removed' ? showCurrent : () => remove.mutate({ photo: issue.photo, addAgain: true })}
          onSecondary={issue.kind === 'removed' ? addNew : () => remove.mutate({ photo: issue.photo })}
        />
      )}
      {items.length === 0 && list.isSuccess && <p className="muted">No photos yet. Packaging and label photos help you recognise the bag later.</p>}
      <ul className="photo-grid" ref={grid}>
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
                onError={() => {
                  setBroken((s) => new Set(s).add(p.id))
                  void inspect(p)
                }}
              />
            )}
            <div className="photo-tile__meta">
              <span>{KIND_LABEL[p.kind]}</span>
              {p.bag_id && <span>Bag #{p.bag_id}</span>}
              {p.is_primary ? (
                <>
                  <span className="photo-tile__primary">On your shelf</span>
                  <span ref={outlineButton}>
                    <Button size="sm" variant="quiet" aria-expanded={outlining?.id === p.id} onClick={() => setOutlining({ id: p.id, photo: p })}>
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
        <li className="photo-tile photo-tile--add">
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
            openerRef={openerRef}
            onPickDelete={() => grid.current?.querySelector?.<HTMLButtonElement>('button[aria-label^="Delete"]')?.focus()}
          />
        </li>
      </ul>
      {outlined && (
        <OutlineEditor
          key={outlined.id}
          photo={outlined}
          draft={outlining?.draft}
          coffeeName={coffeeName}
          purchasedMg={bags.find((b) => b.status === 'active')?.purchased_weight_mg}
          family={family}
          onClose={closeOutline}
          onShowCurrent={showCurrent}
          onAddNew={addNew}
        />
      )}

      <Dialog
        open={toDelete !== null}
        title={dialogCopy.headline}
        titleRef={deleteTitle}
        description={dialogCopy.fix}
        onClose={() => setToDelete(null)}
        busy={remove.isPending}
      >
        {toDelete && (
          <figure className="uploader__bag photo-dialog__picture" data-photo-problem={remove.isError ? 'deleteFailed' : 'delete'}>
            <PhotoProblemPicture
              kind={remove.isError ? 'deleteFailed' : 'delete'}
              preview={toDelete.file_url}
              outline={toDelete.outline}
              width={deleteSize.width}
              fullHeight={deleteSize.height}
              family={family}
              number={deleteNumber}
            />
          </figure>
        )}
        <div className="dialog__actions photo-dialog">
          <Button variant="quiet" onClick={() => setToDelete(null)} disabled={remove.isPending}>
            {dialogCopy.secondary}
          </Button>
          <Button variant={remove.isError ? 'primary' : 'danger-solid'} pending={remove.isPending} onClick={() => toDelete && remove.mutate({ photo: toDelete })}>
            {dialogCopy.primary}
          </Button>
        </div>
      </Dialog>
    </div>
  )
}
