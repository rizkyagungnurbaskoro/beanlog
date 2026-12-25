import { ApiError } from '../../api/client'
import { photos } from '../../api/endpoints'
import type { Photo } from '../../api/types'

/** Why a stored photo's image did not load. Null when it cannot be told (offline, say). */
export async function probePhoto(photo: Photo): Promise<'removed' | 'fileMissing' | null> {
  try {
    await photos.get(photo.id)
  } catch (error) {
    return error instanceof ApiError && error.status === 404 ? 'removed' : null
  }
  try {
    const file = await fetch(photo.file_url, { credentials: 'same-origin' })
    return file.status === 404 ? 'fileMissing' : null
  } catch {
    return null
  }
}
