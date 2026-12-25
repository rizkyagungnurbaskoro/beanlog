export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_PHOTO_BYTES = 10 * 1024 * 1024
export const MAX_PHOTOS = 10
/** What is wrong with a chosen file before it is sent. */
export function photoFileKind(file: File): 'format' | 'size' | 'damaged' | null {
  if (!PHOTO_TYPES.includes(file.type)) return 'format'
  if (file.size > MAX_PHOTO_BYTES) return 'size'
  if (file.size === 0) return 'damaged'
  return null
}
const FILE_PROBLEMS = {
  format: 'Choose a JPEG, PNG or WebP image (HEIC is not supported yet).',
  size: 'Photos must be at most 10 MB.',
  damaged: 'This file is empty.',
}
export function photoFileProblem(file: File): string | null {
  const kind = photoFileKind(file)
  return kind && FILE_PROBLEMS[kind]
}
