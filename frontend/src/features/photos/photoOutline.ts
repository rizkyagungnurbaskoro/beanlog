/**
 * Geometry of a bag photograph: where the bag sits in it (six points as fractions
 * of the photo), how it is straightened, and how it rolls down as it empties.
 */
export interface Point {
  x: number
  y: number
}

/** Clockwise from the top left. The order is part of the stored outline. */
export const POINT_NAMES = [
  'Top left corner',
  'Top right corner',
  'Right side',
  'Bottom right corner',
  'Bottom left corner',
  'Left side',
] as const

export const DEFAULT_OUTLINE: Point[] = [
  { x: 0.3, y: 0.08 },
  { x: 0.7, y: 0.08 },
  { x: 0.73, y: 0.35 },
  { x: 0.73, y: 0.92 },
  { x: 0.27, y: 0.92 },
  { x: 0.27, y: 0.35 },
]

export const STEP = 0.005
export const BIG_STEP = 0.025

/**
 * Every corner turns clockwise on screen, so the part has area and is not twisted
 * or mirrored. Only a collapsed shape fails, however thin or small a real one is;
 * the margin is for floating-point noise on points in a line.
 */
const convex = (corners: Point[]) =>
  corners.every((a, i) => {
    const b = corners[(i + 1) % corners.length]
    const c = corners[(i + 2) % corners.length]
    return (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x) > 1e-10
  })

/**
 * Whether the six points enclose a bag. The two parts `bagMesh` draws (above and
 * below the side points) must each be a convex four-sided shape; anything else
 * would leave part of the picture blank or folded over.
 */
export function outlineUsable(outline: Point[]): boolean {
  if (outline.length !== POINT_NAMES.length) return false
  const [tl, tr, r, br, bl, l] = outline
  return convex([tl, tr, r, l]) && convex([l, r, br, bl])
}

/**
 * The point closest to a press at (x, y) px inside a width × height photo. Touch
 * areas overlap when points are close, so the marker pressed decides, not the
 * area on top. A tie goes to `pressed`.
 */
export function nearestPoint(outline: Point[], x: number, y: number, width: number, height: number, pressed: number): number {
  const away = (p: Point) => Math.hypot(p.x * width - x, p.y * height - y)
  return outline.reduce((best, point, i) => (away(point) < away(outline[best]) ? i : best), pressed)
}

const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

/** A fraction of the photo, held inside it and free of floating-point tails. */
const fraction = (value: number) => Math.round(Math.min(1, Math.max(0, value)) * 10_000) / 10_000

export function placePoint(outline: Point[], index: number, to: Point): Point[] {
  return outline.map((point, i) => (i === index ? { x: fraction(to.x), y: fraction(to.y) } : point))
}

/** The outline after a key press on one point, or null when the key does not move it. */
export function moveByKey(outline: Point[], index: number, key: string, big: boolean): Point[] | null {
  const arrow = ARROWS[key]
  if (!arrow) return null
  const step = big ? BIG_STEP : STEP
  const { x, y } = outline[index]
  return placePoint(outline, index, { x: x + arrow[0] * step, y: y + arrow[1] * step })
}

const ROLL = 12

/**
 * A photo bag is never scaled down. Of a picture `fullHeight` tall, the bottom
 * `body` rows stay where they are and the rest rolls out of sight. The rolled
 * strip above them shows the rows just below the fold (from `sourceTop`), mirrored.
 */
export function rollGeometry(fullHeight: number, height: number, opened: boolean) {
  const rolled = opened || height < fullHeight
  // One thickness for every height (the smallest bag stands 38 px), so the tie never jumps.
  const strip = rolled ? ROLL : 0
  const body = height - strip
  return { strip, body, sourceTop: fullHeight - body }
}

export type Triangle = [Point, Point, Point]
export interface Patch {
  from: Triangle
  to: Triangle
}

const lerp = (a: Point, b: Point, t: number): Point => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })

const CELLS = 8

/**
 * Triangles that carry the outlined bag onto a width × height rectangle. The two
 * side points split it into an upper and a lower four-sided part.
 */
export function bagMesh(outline: Point[], imageWidth: number, imageHeight: number, width: number, height: number): Patch[] {
  const [tl, tr, r, br, bl, l] = outline.map((p) => ({ x: p.x * imageWidth, y: p.y * imageHeight }))
  const share = ((l.y - tl.y) / (bl.y - tl.y) + (r.y - tr.y) / (br.y - tr.y)) / 2
  const split = Number.isFinite(share) ? Math.min(0.999, Math.max(0.001, share)) : 0.5
  const patches: Patch[] = []
  for (const [a, b, c, d, top, bottom] of [
    [tl, tr, r, l, 0, split * height],
    [l, r, br, bl, split * height, height],
  ] as const) {
    const from = (u: number, t: number) => lerp(lerp(a, b, u), lerp(d, c, u), t)
    const to = (u: number, t: number) => ({ x: u * width, y: top + (bottom - top) * t })
    for (let row = 0; row < CELLS; row++) {
      for (let col = 0; col < CELLS; col++) {
        const [u0, u1, t0, t1] = [col / CELLS, (col + 1) / CELLS, row / CELLS, (row + 1) / CELLS]
        for (const corners of [
          [[u0, t0], [u1, t0], [u1, t1]],
          [[u0, t0], [u1, t1], [u0, t1]],
        ]) {
          patches.push({
            from: corners.map(([u, t]) => from(u, t)) as Triangle,
            to: corners.map(([u, t]) => to(u, t)) as Triangle,
          })
        }
      }
    }
  }
  return patches
}

/** The canvas transform [a, b, c, d, e, f] that maps one triangle onto another. */
export function affine(from: Triangle, to: Triangle): [number, number, number, number, number, number] | null {
  const [p0, p1, p2] = from
  const det = (p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y)
  if (Math.abs(det) < 1e-9) return null
  const solve = (v0: number, v1: number, v2: number) => {
    const onX = ((v1 - v0) * (p2.y - p0.y) - (v2 - v0) * (p1.y - p0.y)) / det
    const onY = ((v2 - v0) * (p1.x - p0.x) - (v1 - v0) * (p2.x - p0.x)) / det
    return [onX, onY, v0 - onX * p0.x - onY * p0.y]
  }
  const [a, c, e] = solve(to[0].x, to[1].x, to[2].x)
  const [b, d, f] = solve(to[0].y, to[1].y, to[2].y)
  return [a, b, c, d, e, f]
}

/** Straightens the outlined bag into the whole of `ctx`'s canvas. */
export function straighten(
  ctx: CanvasRenderingContext2D,
  image: HTMLImageElement,
  outline: Point[],
  width: number,
  height: number,
) {
  for (const { from, to } of bagMesh(outline, image.naturalWidth, image.naturalHeight, width, height)) {
    const matrix = affine(from, to)
    if (!matrix) continue
    const cx = (to[0].x + to[1].x + to[2].x) / 3
    const cy = (to[0].y + to[1].y + to[2].y) / 3
    ctx.save()
    ctx.beginPath()
    for (const { x, y } of to) {
      // A hair past each edge, so neighbouring triangles leave no seam.
      const away = 1 + 1 / (Math.hypot(x - cx, y - cy) || 1)
      ctx.lineTo(cx + (x - cx) * away, cy + (y - cy) * away)
    }
    ctx.closePath()
    ctx.clip()
    // Where triangles overlap, the later one replaces the earlier: see-through pixels do not add up.
    ctx.globalCompositeOperation = 'copy'
    ctx.setTransform(...matrix)
    ctx.drawImage(image, 0, 0)
    ctx.restore()
  }
}
