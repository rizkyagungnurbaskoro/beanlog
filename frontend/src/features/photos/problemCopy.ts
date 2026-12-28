/** Every way a photo can fail: what happened, how to fix it, and what the actions say. */
import { ApiError } from '../../api/client'

export type ProblemKind =
  | 'format' | 'size' | 'damaged' | 'dimensions' | 'mismatch' | 'name' | 'duplicate' | 'limit' | 'crossed'
  | 'network' | 'busy' | 'server' | 'signedOut' | 'registerPartial' | 'fileMissing' | 'removed' | 'delete'
  | 'deleteFailed' | 'other'

export interface ProblemContext {
  file?: { name: string; size: number }
  /** What the file really is, read from its first bytes. */
  actual?: string | null
  /** Share of the upload that was sent, 0 to 100. */
  percent?: number
  /** Use the camera-first HEIC actions from the phone handoff. */
  phone?: boolean
  /** The rejected image's longest side, measured in the browser. */
  maxDimension?: number
  coffeeName?: string
  /** The coffee has a bag, so it stands on the shelf. */
  hasBag?: boolean
  /** The photo in question is the one on the shelf. */
  onShelf?: boolean
  /** Deleting it leaves the drawn bag on the shelf. */
  returnsDrawn?: boolean
  /** A failed delete that the server answered, not a lost connection. */
  answered?: boolean
  /** The server's own words, for a failure outside the known ones. */
  message?: string
}

export interface ProblemCopy {
  headline: string
  fix: string
  /** What did not happen, set apart from the fix. */
  note?: string
  primary: string
  secondary?: string
  tertiary?: string
}

const FIELD_CODES: Record<string, ProblemKind> = {
  unsupported_format: 'format',
  unsupported_extension: 'format',
  empty_upload: 'damaged',
  invalid_image: 'damaged',
  dimensions_out_of_range: 'dimensions',
  extension_mismatch: 'mismatch',
  content_type_mismatch: 'mismatch',
  suspicious_filename: 'name',
}

/** The situation behind a failed upload. */
export function uploadProblem(error: unknown): ProblemKind {
  if (!(error instanceof ApiError)) return 'other'
  if (error.code === 'photo_duplicate') return 'duplicate'
  if (error.code === 'photo_limit_reached') return 'limit'
  const field = error.fieldErrors.find((e) => e.code in FIELD_CODES)
  if (field) return FIELD_CODES[field.code]
  if (error.kind === 'too_large') return 'size'
  if (error.kind === 'unsupported') return 'format'
  // An expired token that could not be refreshed is a lost connection, not a sign-out.
  if (error.kind === 'unauthorized') return error.code === 'access_expired' ? 'network' : 'signedOut'
  if (error.kind === 'network' || error.kind === 'busy' || error.kind === 'server') return error.kind
  return 'other'
}

/** The server may have stored the photo although no success came back. */
export const maybeStored = (error: unknown) => {
  const kind = uploadProblem(error)
  return kind === 'network' || kind === 'server'
}

/** The image type the bytes start with, whatever the name says. */
export async function sniffType(file: Blob): Promise<string | null> {
  const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer())
  const text = String.fromCharCode(...bytes)
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'JPEG'
  if (text.startsWith('\x89PNG')) return 'PNG'
  if (text.startsWith('RIFF') && text.slice(8) === 'WEBP') return 'WebP'
  return null
}

const extension = (name: string | undefined) => (name?.includes('.') ? name.split('.').pop()!.toLowerCase() : '')
/** A rejected JPEG/PNG/WebP name is most often a renamed HEIC, just like an unnamed iPhone photo. */
export const isHeicFormat = (file: { name: string } | null | undefined) =>
  ['', 'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'].includes(extension(file?.name))
const megabytes = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`
const CHOOSE = { primary: 'Choose another photo', secondary: 'Keep the drawn bag' }
const RETRY = { primary: 'Try again', secondary: 'Keep the drawn bag' }
const UNSAVED = 'The photo is not saved yet.'

export function problemCopy(kind: ProblemKind, c: ProblemContext = {}): ProblemCopy {
  const notAdded = c.file ? `${c.file.name} was not added.` : undefined
  const ext = extension(c.file?.name)
  switch (kind) {
    case 'format': {
      const type = isHeicFormat(c.file) ? 'HEIC' : ext.toUpperCase()
      return {
        ...(c.phone && isHeicFormat(c.file)
          ? { primary: 'Take a new photo', secondary: 'Choose another photo', tertiary: CHOOSE.secondary }
          : CHOOSE),
        headline: `BeanLog can't open ${type} yet`,
        fix: type === 'HEIC'
          ? 'Save the photo as JPEG and choose it again; on an iPhone, Settings, Camera, Formats, Most Compatible makes new photos JPEG.'
          : 'Save the photo as JPEG, PNG or WebP and choose it again.',
        note: notAdded,
      }
    }
    case 'size':
      return {
        ...CHOOSE,
        headline: 'This photo is over 10 MB',
        fix: `${c.file ? `It is ${megabytes(c.file.size)}, so export` : 'Export'} a smaller copy, or take a screenshot of it and use that.`,
        note: notAdded,
      }
    case 'damaged':
      return {
        ...CHOOSE,
        headline: 'This photo is damaged',
        fix: 'The file is empty or cut short, so open it on this device to finish downloading it, then choose it again.',
        note: notAdded,
      }
    case 'dimensions':
      return {
        ...CHOOSE,
        headline: 'This photo is too wide',
        fix: 'Crop or resize it to 20,000 pixels or less on each side, then choose it again.',
        note: notAdded,
      }
    case 'mismatch': {
      const named = ext === 'jpg' || ext === 'jpeg' ? 'JPEG' : ext === 'webp' ? 'WebP' : ext.toUpperCase()
      const known = c.actual && named && c.actual !== named
      return {
        ...CHOOSE,
        headline: known ? `The name says ${named}, the photo is a ${c.actual}` : "The name and the photo don't match",
        fix: `Rename the file so it ends in ${known ? `.${c.actual === 'JPEG' ? 'jpg' : c.actual!.toLowerCase()}` : 'its real type'}, or export it again, then choose it once more.`,
        note: notAdded,
      }
    }
    case 'name':
      return {
        ...CHOOSE,
        headline: "This file name won't work",
        fix: 'Rename it with only letters, numbers and dashes, then choose it again.',
        note: notAdded,
      }
    case 'duplicate':
      return {
        headline: 'You already added this photo',
        fix: 'It is saved with this coffee, so put that one on the shelf or choose a different photo.',
        primary: 'Put it on the shelf',
        secondary: 'Choose another photo',
      }
    case 'limit':
      return {
        headline: 'This coffee has ten photos',
        fix: "Delete one you don't need, then add the new one.",
        note: notAdded,
        primary: 'Pick one to delete',
        secondary: 'Keep all ten',
      }
    case 'crossed':
      return {
        headline: 'Two points have crossed',
        fix: 'Pull the point back to its own side so the outline goes around the bag once, or start the outline again.',
        note: "The bag can't be trimmed yet.",
        primary: 'Reset the outline',
        secondary: 'Keep editing',
      }
    case 'network':
      return {
        headline: `The upload stopped at ${c.percent ?? 0}%`,
        fix: 'BeanLog lost the connection, so check it and try again; your photo is still here.',
        note: UNSAVED,
        primary: 'Try again',
        secondary: 'Choose another photo',
      }
    case 'busy':
      return { ...RETRY, headline: 'BeanLog is busy', fix: 'Wait a few seconds, then try again; your photo is kept.', note: UNSAVED }
    case 'server':
      return {
        ...RETRY,
        headline: 'BeanLog could not save the photo',
        fix: 'Something failed on the server. Try again. If it keeps failing, use the drawn bag for now, because the coffee itself is saved.',
      }
    case 'signedOut':
      return {
        headline: 'Sign in to finish',
        fix: 'You were signed out during the upload, so sign in here and it starts again with the same outline.',
        primary: 'Sign in and upload',
        secondary: 'Keep the drawn bag',
      }
    case 'registerPartial':
      return {
        headline: 'The coffee is saved, its photo is not',
        fix: `${c.coffeeName} is ${c.hasBag ? 'on your shelf' : 'saved'} with a drawn bag, so try the photo now or add it later from the coffee's page.`,
        note: UNSAVED,
        primary: 'Try the photo again',
        secondary: 'Go to the shelf',
      }
    case 'fileMissing':
      return {
        headline: "This photo's file is missing",
        fix: 'Add the photo again; the drawn bag stands in until then, and your grams and brews are not affected.',
        primary: 'Add the photo again',
        secondary: 'Remove the entry',
      }
    case 'removed':
      return {
        headline: 'This photo was already deleted',
        fix: 'It was removed in another tab or on another device, so there is no outline left to adjust.',
        primary: 'Show the current photos',
        secondary: 'Add a new photo',
      }
    case 'delete':
      return {
        headline: 'Delete this photo?',
        fix: `The picture is removed from this computer and can't be brought back.${c.returnsDrawn ? ' The drawn bag returns to your shelf.' : ''} The coffee and its brews stay.`,
        primary: 'Delete photo',
        secondary: 'Keep photo',
      }
    case 'deleteFailed':
      return {
        headline: 'The photo was not deleted',
        fix: `${c.answered ? 'Something failed on the server' : 'BeanLog could not be reached'}, so the photo is still ${c.onShelf ? 'on your shelf' : 'saved'}; ${c.answered ? 'try again in a moment' : 'check the connection, then try again'}.`,
        primary: 'Try deleting again',
        secondary: 'Keep photo',
      }
    case 'other':
      return { ...RETRY, headline: 'The photo was not added', fix: c.message ?? 'Something went wrong. Try again.', note: notAdded }
  }
}
