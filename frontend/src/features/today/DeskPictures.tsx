import { useEffect, useRef, useState } from 'react'

import { MissingPhoto } from '../../components/Photo'
import { cn } from '../../lib/cn'
import { mayFill, type Picture, type SightingPictures } from './pictures'

interface Size {
  width: number
  height: number
}

/**
 * A picture that opens large when pressed. The words and "Enlarge" are under or beside it,
 * never on it. A picture that is missing says so and can't be pressed.
 */
function PictureButton({
  picture,
  fill,
  onEnlarge,
  className,
  boxClass,
  captionClass,
  note,
}: {
  picture: Picture
  /** Fill the box when that cuts off only a little; otherwise the picture is always whole. */
  fill?: boolean
  onEnlarge: (from: HTMLButtonElement) => void
  className?: string
  boxClass: string
  captionClass?: string
  /** A second, quieter line of the caption. */
  note?: string
}) {
  const { src, alt, caption } = picture
  const [failed, setFailed] = useState<string | null>(null)
  const missing = !src || failed === src
  const body = (
    <>
      <span className={cn('relative block min-h-0 min-w-0', boxClass)}>
        {missing ? (
          <span className="absolute inset-0 overflow-hidden rounded-photo">
            <MissingPhoto label={alt} />
          </span>
        ) : (
          <FittedImage key={src} src={src} alt={alt} fill={fill} onError={() => setFailed(src)} />
        )}
      </span>
      <span className={cn('flex min-w-0 flex-none flex-wrap content-start justify-center gap-x-2 md:gap-x-3 md:px-1 text-label text-card', captionClass)}>
        <span className="min-w-0 font-semibold">{caption}</span>
        {missing ? (
          <span className="text-switcher">Picture not available</span>
        ) : (
          <>
            {note && <span className="text-switcher">{note}</span>}
            <span aria-hidden="true" className="inline-flex items-center gap-1.5 text-switcher underline">
              Enlarge
              <svg width="12" height="12" className="max-md:hidden" viewBox="0 0 12 12" fill="none">
                <path d="M7 1h4v4M11 1L7 5M5 11H1V7M1 11l4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </span>
          </>
        )}
      </span>
    </>
  )
  if (missing) return <span className={className}>{body}</span>
  return (
    <button
      type="button"
      aria-label={`${alt}. ${caption}. Enlarge`}
      aria-haspopup="dialog"
      onClick={(e) => onEnlarge(e.currentTarget)}
      className={cn('cursor-pointer rounded-photo text-left focus-visible:outline-card', className)}
    >
      {body}
    </button>
  )
}

/** The image at the size it takes up, centred, so nothing shows around a picture that is whole. */
function FittedImage({ src, alt, fill, onError }: { src: string; alt: string; fill?: boolean; onError: () => void }) {
  const holder = useRef<HTMLSpanElement>(null)
  const [box, setBox] = useState<Size | null>(null)
  const [natural, setNatural] = useState<Size | null>(null)
  useEffect(() => {
    const element = holder.current
    if (!element) return
    const observer = new ResizeObserver(() => setBox({ width: element.clientWidth, height: element.clientHeight }))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  let size: Size | undefined
  if (box && natural) {
    const scale = Math.min(box.width / natural.width, box.height / natural.height)
    size = fill && mayFill(natural, box) ? box : { width: natural.width * scale, height: natural.height * scale }
  }
  return (
    <span ref={holder} className="absolute inset-0 flex items-center justify-center">
      <img
        src={src}
        alt={alt}
        onLoad={(e) => setNatural({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
        onError={onError}
        style={size}
        className={cn('flex-none rounded-photo object-cover', !size && 'opacity-0')}
      />
    </span>
  )
}

/** The saved photo and the face the camera saw, in boxes of the same size. */
export function DeskFaces({
  pictures,
  short,
  onEnlarge,
}: {
  pictures: SightingPictures
  /** A little shorter on a phone, to leave room for a long question. */
  short: boolean
  onEnlarge: (from: HTMLButtonElement) => void
}) {
  const box = cn('md:h-auto', short ? 'h-[182px]' : 'h-[212px]')
  // Both boxes share one row and both captions the next, so the boxes stay the same size.
  const place = 'row-span-2 grid min-h-0 min-w-0 grid-rows-subgrid'
  return (
    <div className="grid min-h-0 grid-cols-2 grid-rows-[minmax(0,1fr)_auto] gap-x-2 gap-y-[5px] md:gap-x-3">
      <PictureButton picture={pictures.saved} fill onEnlarge={onEnlarge} className={place} boxClass={box} />
      <PictureButton picture={pictures.seen} onEnlarge={onEnlarge} className={place} boxClass={box} />
    </div>
  )
}

/**
 * The full camera picture, whole and centred. Its words go under it, or beside it in a short
 * window, where a line under it would make the faces smaller.
 */
export function DeskScene({ picture, onEnlarge }: { picture: Picture; onEnlarge: (from: HTMLButtonElement) => void }) {
  return (
    <PictureButton
      picture={picture}
      note="At the clearest moment"
      onEnlarge={onEnlarge}
      className="mx-auto flex max-w-full flex-col items-center gap-[5px] max-md:w-full short:flex-row short:gap-4"
      boxClass="aspect-video max-w-full max-md:w-full md:h-[37.5cqh] short:h-[26.5cqh]"
      captionClass="short:flex-col short:justify-start"
    />
  )
}
