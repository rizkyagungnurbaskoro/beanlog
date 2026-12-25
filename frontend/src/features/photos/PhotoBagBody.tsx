import { useLayoutEffect, useRef } from 'react'
import { rollGeometry } from './photoOutline'

/**
 * The photo of a bag, cut down from the top without scaling: the picture stays at
 * full size behind a shorter window. An opened bag shows its rolled strip and tie.
 *
 * The strip is the same picture turned upside down and placed from the body's own
 * height, so it mirrors the rows under the tie while that height is still moving.
 */
export function PhotoBagBody({ picture, width, fullHeight, height, opened }: {
  picture: HTMLCanvasElement
  width: number
  fullHeight: number
  height: number
  opened: boolean
}) {
  const full = useRef<HTMLCanvasElement>(null)
  const roll = useRef<HTMLCanvasElement>(null)
  const { strip } = rollGeometry(fullHeight, height, opened)

  useLayoutEffect(() => {
    for (const canvas of [full.current, roll.current]) {
      const ctx = canvas?.getContext('2d')
      // Redrawn while the outline moves: a see-through photo must not leave the last shape behind.
      ctx?.clearRect(0, 0, picture.width, picture.height)
      ctx?.drawImage(picture, 0, 0)
    }
  }, [picture, strip])

  const size = { width, height: fullHeight }
  return (
    <span className="coffee-bag__body coffee-bag__body--photo" style={{ height }}>
      <span className="coffee-bag__window" style={{ top: strip }}>
        <canvas ref={full} width={picture.width} height={picture.height} style={size} />
      </span>
      {strip > 0 && (
        <>
          <span className="coffee-bag__roll" style={{ clipPath: `inset(0 0 calc(100% - ${strip}px) 0)` }}>
            <canvas ref={roll} width={picture.width} height={picture.height} style={{ ...size, top: `calc(${2 * strip}px - 100%)` }} />
          </span>
          <span className="coffee-bag__tie" style={{ top: strip - 3 }} />
        </>
      )}
    </span>
  )
}
