import { useLayoutEffect, useRef } from 'react'
import { CoffeeBag } from '../../components/CoffeeBag'
import type { FlavourFamily } from '../shelf/flavourFamily'
import type { Point } from './photoOutline'
import type { ProblemContext, ProblemKind } from './problemCopy'
import { useBagPicture } from './useBagPicture'

interface BagSizeProps {
  width: number
  fullHeight: number
  family: FlavourFamily
}

/** The bag rising in its full-size shape: as much of its bottom as has been sent. */
export function FillingBag({ src, outline, width, fullHeight, progress, family, className = '', picture }: BagSizeProps & {
  src: string | null
  outline: Point[] | null
  progress: number
  className?: string
  picture?: ProblemKind
}) {
  const image = useBagPicture(src && outline ? { src, outline } : null, width, fullHeight)
  const canvas = useRef<HTMLCanvasElement>(null)
  const height = Math.round(fullHeight * progress)
  const beside = picture === 'duplicate'
  useLayoutEffect(() => {
    if (image) canvas.current?.getContext('2d')?.drawImage(image, 0, 0)
  }, [image])
  return (
    <span
      className={`coffee-bag${className ? ` ${className}` : ''}`}
      style={{ width: beside ? 2 * width + 8 : width, height: fullHeight }}
      data-photo-picture={picture}
      aria-hidden="true"
    >
      <span className="coffee-bag__ghost" style={beside ? { left: width + 8, right: 'auto', width } : undefined} />
      <span className="coffee-bag__body" style={{ height, width: beside ? width : undefined, right: beside ? 'auto' : undefined }}>
        <span className="coffee-bag__window" style={{ top: 0 }}>
          {image ? (
            <canvas ref={canvas} width={image.width} height={image.height} style={{ width, height: fullHeight }} />
          ) : src && !outline && picture ? (
            <img className="photo-problem-picture__raw-photo" src={src} alt="" style={{ width, height: fullHeight }} />
          ) : (
            <span className="coffee-bag__skin" style={{ top: height - fullHeight, backgroundColor: `var(--flavour-${family})` }} />
          )}
        </span>
        {height > 0 && <span className="coffee-bag__tie" style={{ top: -3 }} />}
      </span>
    </span>
  )
}

const extension = (name: string | undefined) => (name?.includes('.') ? name.split('.').pop()!.toLowerCase() : '')
const megabytes = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`

function fileType(kind: ProblemKind, context: ProblemContext): string {
  if (kind === 'mismatch') return context.actual ?? 'Unknown'
  const ext = extension(context.file?.name)
  if (kind === 'format' && ['', 'jpg', 'jpeg', 'png', 'webp', 'heif'].includes(ext)) return 'HEIC'
  if (ext === 'jpg' || ext === 'jpeg') return 'JPEG'
  return ext ? ext.toUpperCase() : 'FILE'
}

function Sheet({ kind, context }: { kind: ProblemKind; context: ProblemContext }) {
  const ext = extension(context.file?.name)
  return (
    <>
      <span className="photo-problem-picture__sheet">
        <span className="photo-problem-picture__type">{fileType(kind, context)}</span>
      </span>
      {kind !== 'format' && (
        <span className="photo-problem-picture__file-tag">
          {kind === 'name' ? context.file?.name ?? 'File name' : `.${ext || 'file'}`}
        </span>
      )}
    </>
  )
}

/** The small picture that belongs beside one upload problem in the design handoff. */
export function PhotoProblemPicture({ kind, context = {}, preview = null, outline = null, progress, width, fullHeight, family, number = '' }: BagSizeProps & {
  kind: ProblemKind
  context?: ProblemContext
  preview?: string | null
  outline?: Point[] | null
  progress?: number
  number?: string
}) {
  const className = `photo-problem-picture photo-problem-picture--${kind}`
  const retainedProgress = progress ?? (context.percent ?? 0) / 100
  if (kind === 'delete') {
    return (
      <span className={`coffee-bag ${className}`} style={{ width: 2 * width + 8, height: fullHeight }} data-photo-picture={kind} aria-hidden="true">
        <FillingBag src={preview} outline={outline} width={width} fullHeight={fullHeight} progress={1} family={family} className="photo-problem-picture__delete-photo" picture="delete" />
        <CoffeeBag width={width} fullHeight={fullHeight} height={fullHeight} family={family} opened={false} number={number} />
      </span>
    )
  }
  if (kind === 'network' || kind === 'duplicate' || kind === 'busy' || kind === 'deleteFailed') {
    return (
      <FillingBag
        src={preview}
        outline={outline}
        width={width}
        fullHeight={fullHeight}
        progress={kind === 'network' ? retainedProgress : 1}
        family={family}
        className={className}
        picture={kind}
      />
    )
  }

  const style = { width: kind === 'dimensions' || kind === 'limit' ? '100%' : width, height: fullHeight }
  const pictured = ['format', 'mismatch', 'name', 'size', 'damaged', 'dimensions', 'limit'].includes(kind)
  return (
    <span className={`coffee-bag ${className}`} style={style} data-photo-picture={kind} aria-hidden="true">
      {pictured ? (
        <span className="coffee-bag__body" style={{ height: fullHeight }}>
          {(kind === 'format' || kind === 'mismatch' || kind === 'name') && <Sheet kind={kind} context={context} />}
          {kind === 'size' && (
            <>
              <span className="photo-problem-picture__size-limit">10 MB</span>
              <span className="photo-problem-picture__sheet photo-problem-picture__sheet--size">
                <span className="photo-problem-picture__type">{context.file ? megabytes(context.file.size) : 'Over 10 MB'}</span>
              </span>
            </>
          )}
          {kind === 'damaged' && (
            <>
              <span className="coffee-bag__ghost photo-problem-picture__damaged-ghost" />
              <span className="photo-problem-picture__sheet photo-problem-picture__sheet--damaged" />
            </>
          )}
          {kind === 'dimensions' && (
            <span className="photo-problem-picture__sheet photo-problem-picture__sheet--dimensions">
              {context.maxDimension ? `${context.maxDimension.toLocaleString('en-US')} px` : 'Over 20,000 px'}
            </span>
          )}
          {kind === 'limit' && (
            <span className="photo-problem-picture__limit">
              {Array.from({ length: 10 }, (_, index) => (
                preview
                  ? <img key={index} src={preview} alt="" />
                  : <span key={index} style={{ backgroundColor: `var(--flavour-${family})` }} />
              ))}
            </span>
          )}
        </span>
      ) : (
        <CoffeeBag width={width} fullHeight={fullHeight} height={fullHeight} family={family} opened={false} number={number} />
      )}
    </span>
  )
}
