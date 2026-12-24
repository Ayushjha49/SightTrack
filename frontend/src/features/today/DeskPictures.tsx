import { useEffect, useRef, useState } from 'react'

import { MissingPhoto } from '../../components/Photo'
import { cn } from '../../lib/cn'
import { mayFill, type Picture, type SightingPictures } from './pictures'

interface Size {
  width: number
  height: number
}

/** Two arrows pointing outwards: these pictures open large. Never on a picture, only beside one. */
function EnlargeIcon({ title, className }: { title: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      title={title}
      className={cn('grid h-7 w-7 flex-none place-items-center rounded-full border border-field text-card', className)}
    >
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none">
        <path d="M7 1h4v4M11 1L7 5M5 11H1V7M1 11l4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  )
}

const buttonClass = 'cursor-pointer rounded-photo text-left focus-visible:outline-card'

/** What a screen reader says for a picture inside a button. */
const spokenAs = (picture: Picture, missing: boolean) => `${picture.alt}${missing ? ' (picture not available)' : ''}`

/** Remembers which picture couldn't be loaded, so a new address is tried again. */
function useMissing(picture: Picture) {
  const [failed, setFailed] = useState<string | null>(null)
  return { missing: !picture.src || failed === picture.src, onMissing: setFailed }
}

function PictureBox({
  picture,
  missing,
  fill,
  onMissing,
  className,
}: {
  picture: Picture
  missing: boolean
  /** Fill the box when that cuts off only a little; otherwise the picture is always whole. */
  fill?: boolean
  onMissing: (src: string) => void
  className?: string
}) {
  const { src, alt } = picture
  return (
    <span className={cn('relative block min-h-0 min-w-0', className)}>
      {missing || !src ? (
        <span className="absolute inset-0 overflow-hidden rounded-photo">
          <MissingPhoto label={alt} />
        </span>
      ) : (
        <FittedImage key={src} src={src} alt={alt} fill={fill} onError={() => onMissing(src)} />
      )}
    </span>
  )
}

/** The words of a picture, always under or beside it, never on it. */
function Caption({ picture, missing, className }: { picture: Picture; missing: boolean; className?: string }) {
  return (
    <span className={cn('flex min-w-0 flex-wrap content-start justify-center gap-x-2 text-label text-card md:gap-x-3', className)}>
      <span className="min-w-0 font-semibold">{picture.caption}</span>
      {missing && <span className="text-switcher">Picture not available</span>}
    </span>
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

/**
 * The saved photo and the face the camera saw, in boxes of the same size, with the icon between
 * them. Pressing either opens both large.
 */
export function DeskFaces({
  pictures,
  short,
  onNoCrop,
  onEnlarge,
}: {
  pictures: SightingPictures
  /** A little shorter on a phone, to leave room for a long question. */
  short: boolean
  /** The cropped saved photo isn't there: show the whole photo instead. */
  onNoCrop: (src: string) => void
  onEnlarge: (from: HTMLButtonElement) => void
}) {
  const { saved, seen } = pictures
  const savedState = useMissing(saved)
  const seenState = useMissing(seen)
  const box = cn('md:h-auto', short ? 'h-[182px]' : 'h-[212px]')
  // Both boxes share the first row and both captions the second, so the boxes stay the same size.
  const layout =
    'grid min-h-0 w-full min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] grid-rows-[minmax(0,1fr)_auto] gap-x-1 gap-y-[5px] md:gap-x-2'
  const nothing = savedState.missing && seenState.missing
  const body = (
    <>
      <PictureBox
        picture={saved}
        missing={savedState.missing}
        fill={saved.whole === null && !saved.uncut}
        onMissing={saved.whole === null ? savedState.onMissing : onNoCrop}
        className={box}
      />
      {nothing ? <span /> : <EnlargeIcon title="Enlarge both faces" className="self-center" />}
      <PictureBox picture={seen} missing={seenState.missing} onMissing={seenState.onMissing} className={box} />
      <Caption picture={saved} missing={savedState.missing} />
      <span />
      <Caption picture={seen} missing={seenState.missing} />
    </>
  )
  if (nothing) return <div className={layout}>{body}</div>
  return (
    <button
      type="button"
      aria-label={`${spokenAs(saved, savedState.missing)}, and ${spokenAs(seen, seenState.missing)}. Enlarge both faces`}
      aria-haspopup="dialog"
      onClick={(e) => onEnlarge(e.currentTarget)}
      className={cn(buttonClass, layout)}
    >
      {body}
    </button>
  )
}

/**
 * The full camera picture, whole and centred. Its words and the icon go under it, or beside it
 * in a short window, where a line under it would make the faces smaller.
 */
export function DeskScene({ picture, onEnlarge }: { picture: Picture; onEnlarge: (from: HTMLButtonElement) => void }) {
  const { missing, onMissing } = useMissing(picture)
  const layout = 'mx-auto flex max-w-full flex-col items-center gap-[5px] max-md:w-full short:flex-row short:gap-4'
  const body = (
    <>
      <PictureBox
        picture={picture}
        missing={missing}
        onMissing={onMissing}
        className="aspect-video max-w-full max-md:w-full md:h-[37.5cqh] short:h-[26.5cqh]"
      />
      <span className="flex flex-none items-center gap-x-2.5 short:flex-col short:items-start short:gap-y-1.5">
        <Caption picture={picture} missing={missing} />
        {/* No taller than the line of words, so the pictures keep their size. */}
        {!missing && <EnlargeIcon title="Enlarge the full camera picture" className="-my-1 short:my-0" />}
      </span>
    </>
  )
  if (missing) return <div className={layout}>{body}</div>
  return (
    <button
      type="button"
      aria-label={`${picture.alt}. Enlarge`}
      aria-haspopup="dialog"
      onClick={(e) => onEnlarge(e.currentTarget)}
      className={cn(buttonClass, layout)}
    >
      {body}
    </button>
  )
}
