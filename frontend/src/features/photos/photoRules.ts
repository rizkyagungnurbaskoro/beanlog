export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_PHOTO_BYTES = 10 * 1024 * 1024
export const MAX_PHOTOS = 10
export function photoFileProblem(file: File): string | null {
  if (!PHOTO_TYPES.includes(file.type)) return 'Choose a JPEG, PNG or WebP image (HEIC is not supported yet).'
  if (file.size > MAX_PHOTO_BYTES) return 'Photos must be at most 10 MB.'
  if (file.size === 0) return 'This file is empty.'
  return null
}
