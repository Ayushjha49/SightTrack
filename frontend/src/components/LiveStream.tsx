import { useEffect, useRef } from 'react'

const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA='
let viewCounter = 0

/**
 * An MJPEG stream in an <img> that closes its connection when unmounted.
 *
 * Browsers keep a removed MJPEG <img> downloading; after a few of those every other
 * request to the server (video tiles, stop buttons) waits behind them and the UI freezes.
 * Each mount also gets its own URL: Chrome shares one download between images with the
 * same URL, so a tile on the next page could freeze when the previous page's tile closed it.
 */
export function LiveStream({ src, alt, className }: { src: string; alt: string; className?: string }) {
  const ref = useRef<HTMLImageElement>(null)

  useEffect(() => {
    const img = ref.current
    if (!img) return
    viewCounter += 1
    img.src = `${src}${src.includes('?') ? '&' : '?'}view=${viewCounter}`
    return () => {
      img.src = BLANK
    }
  }, [src])

  return <img ref={ref} alt={alt} className={className} />
}
