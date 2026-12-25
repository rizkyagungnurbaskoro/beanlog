import { useQuery, type QueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { photos } from '../../api/endpoints'
import type { Photo } from '../../api/types'
import { outlineUsable, straighten, type Point } from './photoOutline'

export interface BagPhoto {
  src: string
  outline: Point[]
}

/** Puts a saved photo in both caches. Reads already on their way are dropped: they may predate it. */
export async function cachePhoto(qc: QueryClient, saved: Photo) {
  const list = ['photos', saved.coffee_id]
  await Promise.all([qc.cancelQueries({ queryKey: ['photo', saved.id] }), qc.cancelQueries({ queryKey: list })])
  qc.setQueryData(['photo', saved.id], saved)
  qc.setQueryData<{ items: Photo[] }>(list, (old) => old && { ...old, items: old.items.map((p) => (p.id === saved.id ? saved : p)) })
  void qc.invalidateQueries({ queryKey: list })
}

/** A coffee's shelf photo, or null when there is none or it has no outline yet. */
export function useShelfPhoto(photoId: number | null | undefined): BagPhoto | null {
  const { data } = useQuery({
    queryKey: ['photo', photoId],
    queryFn: () => photos.get(photoId!),
    enabled: photoId != null,
  })
  return data?.outline ? { src: data.file_url, outline: data.outline } : null
}

/**
 * The outlined bag straightened on a canvas at its full size, in device pixels.
 * Null while the file loads and when it cannot be drawn: the drawn bag stands in.
 */
export function useBagPicture(photo: BagPhoto | null | undefined, width: number, height: number): HTMLCanvasElement | null {
  const src = photo?.src
  const [loaded, setLoaded] = useState<HTMLImageElement | null>(null)
  useEffect(() => {
    if (!src || typeof Image === 'undefined') return
    const image = new Image()
    image.onload = () => setLoaded(image)
    image.onerror = () => setLoaded(null)
    image.src = src
    return () => {
      image.onload = null
      image.onerror = null
    }
  }, [src])
  const image = loaded && loaded.getAttribute('src') === src ? loaded : null
  const outline = photo?.outline
  return useMemo(() => {
    if (!image?.naturalWidth || !outline || !outlineUsable(outline)) return null
    const scale = window.devicePixelRatio || 1
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(width * scale)
    canvas.height = Math.round(height * scale)
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    straighten(ctx, image, outline, canvas.width, canvas.height)
    return canvas
  }, [image, outline, width, height])
}
