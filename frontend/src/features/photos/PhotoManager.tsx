import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { photos } from '../../api/endpoints'
import type { Bag, Photo, PhotoKind } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { Field } from '../../components/Field'
import { ErrorState } from '../../components/States'
import { useToast } from '../../components/toast-context'
import { formatDate } from '../../lib/format'
import { invalidateCatalog } from '../../lib/hooks'
import './photos.css'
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

interface UploadProps {
  coffeeId: number
  bags?: Bag[]
  defaultKind?: PhotoKind
  onUploaded?: (photo: Photo) => void
  disabled?: boolean
}

/** Pick → preview → upload with progress. Server validation remains authoritative. */
export function PhotoUploader({ coffeeId, bags = [], defaultKind = 'package', onUploaded, disabled }: UploadProps) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const inputId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [kind, setKind] = useState<PhotoKind>(defaultKind)
  const [bagId, setBagId] = useState('')
  const [progress, setProgress] = useState(0)
  const [preview, setPreview] = usePreviewUrl()

  const upload = useMutation({
    mutationFn: (f: File) =>
      photos.upload(coffeeId, f, { kind, bag_id: bagId ? Number(bagId) : undefined }, setProgress),
    retry: false,
    onSuccess: (photo) => {
      notify('Photo added')
      setFile(null)
      setPreview(null)
      setProgress(0)
      if (inputRef.current) inputRef.current.value = ''
      void qc.invalidateQueries({ queryKey: ['photos', coffeeId] })
      invalidateCatalog(qc)
      onUploaded?.(photo)
    },
  })

  function choose(f: File | undefined) {
    upload.reset()
    setProgress(0)
    if (!f) {
      setFile(null)
      setPreview(null)
      setProblem(null)
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    const p = photoFileProblem(f)
    setProblem(p)
    setFile(p ? null : f)
    setPreview(p ? null : f)
  }

  return (
    <div className="uploader">
      <div className="uploader__pick">
        <label htmlFor={inputId} className="btn btn--secondary" aria-disabled={disabled || undefined}>
          {file ? 'Choose another photo' : 'Choose a photo'}
        </label>
        <input
          ref={inputRef}
          id={inputId}
          className="visually-hidden"
          type="file"
          accept={PHOTO_TYPES.join(',')}
          disabled={disabled || upload.isPending}
          onChange={(e) => choose(e.target.files?.[0])}
        />
        <span className="field__hint">JPEG, PNG or WebP · up to 10 MB</span>
      </div>
      {problem && <p className="field__error" role="alert">{problem}</p>}
      {file && (
        <div className="uploader__staged">
          {preview && <img src={preview} alt="Preview of the selected photo" className="uploader__preview" />}
          <div className="uploader__options">
            <p className="uploader__file">
              {file.name} <span className="muted">· {sizeLabel(file.size)}</span>
            </p>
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
                        Bag #{b.id} · roasted {formatDate(b.roast_date)}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
            </div>
            {upload.isPending && (
              <div className="uploader__progress" role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)}>
                <div style={{ width: `${progress * 100}%` }} />
              </div>
            )}
            {upload.isError && <p className="field__error" role="alert">{errorMessage(upload.error)}</p>}
            <div className="uploader__actions">
              <Button variant="primary" pending={upload.isPending} onClick={() => upload.mutate(file)}>
                {upload.isError ? 'Retry upload' : upload.isPending ? `Uploading ${Math.round(progress * 100)}%` : 'Upload photo'}
              </Button>
              <Button variant="quiet" disabled={upload.isPending} onClick={() => choose(undefined)}>
                Discard
              </Button>
            </div>
          </div>
        </div>
      )}
      {upload.isSuccess && !file && <span className="visually-hidden" role="status">Upload complete</span>}
      {disabled && <p className="field__hint">This coffee already has {MAX_PHOTOS} photos. Delete one to add another.</p>}
    </div>
  )
}

export function PhotoManager({ coffeeId, coffeeName, bags }: { coffeeId: number; coffeeName: string; bags: Bag[] }) {
  const qc = useQueryClient()
  const { notify } = useToast()
  const list = useQuery({ queryKey: ['photos', coffeeId], queryFn: () => photos.list(coffeeId) })
  const [toDelete, setToDelete] = useState<Photo | null>(null)
  const [broken, setBroken] = useState<Set<number>>(new Set())

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['photos', coffeeId] })
    invalidateCatalog(qc)
  }
  const makePrimary = useMutation({
    mutationFn: (id: number) => photos.update(id, { is_primary: true }),
    onSuccess: () => {
      refresh()
      notify('Display photo updated')
    },
    onError: (e) => notify(errorMessage(e), 'error'),
  })
  const remove = useMutation({
    mutationFn: (id: number) => photos.remove(id),
    onSuccess: () => {
      setToDelete(null)
      refresh()
      notify('Photo deleted')
    },
  })

  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />
  const items = list.data?.items ?? []

  return (
    <div className="photo-manager">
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
                  <span className="photo-tile__primary">Display photo</span>
                ) : (
                  <Button size="sm" variant="quiet" pending={makePrimary.isPending && makePrimary.variables === p.id} onClick={() => makePrimary.mutate(p.id)}>
                    Use as display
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
      <PhotoUploader coffeeId={coffeeId} bags={bags} disabled={items.length >= MAX_PHOTOS} />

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
