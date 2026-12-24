import { useEffect, useRef, useState } from 'react'

import { Photo } from '../../components/Photo'
import { Button, Switcher } from '../../components/ui'
import { cn } from '../../lib/cn'
import type { SightingPictures } from './pictures'

export type Enlarged = 'faces' | 'scene'

const PARTS: { value: 'face' | 'whole'; label: string }[] = [
  { value: 'face', label: 'Face' },
  { value: 'whole', label: 'Whole photo' },
]

/**
 * Pictures of a sighting, whole and as large as the window allows. The two faces open together,
 * side by side, or one above the other on a phone held upright, where that makes them bigger.
 * A saved photo that is cropped around the face can be seen whole too.
 */
export function EnlargedPictures({
  open,
  title,
  pictures,
  onNoCrop,
  onClose,
}: {
  open: Enlarged | null
  title: string
  pictures: SightingPictures
  /** The cropped saved photo couldn't be loaded. */
  onNoCrop: (src: string) => void
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  // Every opening starts with the face.
  const [part, setPart] = useState<'face' | 'whole'>('face')
  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    setPart('face')
  }
  const { saved, seen, scene } = pictures
  const choice = open === 'faces' && saved.whole !== null
  const shown = open === 'scene' ? [scene] : [part === 'whole' && saved.whole ? { ...saved, src: saved.whole } : saved, seen]
  // The choice of face or whole photo takes a line of its own.
  const height = choice
    ? 'h-[calc(100dvh-270px)] max-md:portrait:h-[calc((100dvh-282px)/2)]'
    : 'h-[calc(100dvh-206px)] max-md:portrait:h-[calc((100dvh-218px)/2)]'
  const stack = 'max-md:portrait:grid-cols-1'
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      aria-labelledby="enlarged-title"
      className="m-auto max-h-[calc(100dvh-24px)] w-[min(1280px,calc(100vw-24px))] max-w-none rounded-card bg-card p-4 text-ink backdrop:bg-ink/40 md:p-[26px]"
    >
      {open && (
        <div className="flex flex-col gap-3">
          <div className="flex items-start justify-between gap-4">
            <h2 id="enlarged-title" className="line-clamp-2 min-w-0 text-subheading [overflow-wrap:anywhere]">
              {title}
            </h2>
            <Button size="small" onClick={onClose} className="flex-none">
              Close
            </Button>
          </div>
          {choice && <Switcher label="Saved photo" options={PARTS} value={part} onChange={setPart} className="self-center" />}
          <div className={cn('grid gap-3', shown.length === 2 && cn('grid-cols-2', stack))}>
            {shown.map((picture) => (
              <figure key={picture.caption} className="flex min-w-0 flex-col gap-1.5">
                <div
                  className={cn(
                    'relative overflow-hidden rounded-photo',
                    shown.length === 2 ? height : 'aspect-video max-h-[calc(100dvh-206px)]',
                  )}
                >
                  <Photo src={picture.src} alt={picture.alt} whole onMissing={picture.src === saved.src && saved.whole ? onNoCrop : undefined} />
                </div>
                <figcaption className="text-center text-label font-semibold">{picture.caption}</figcaption>
              </figure>
            ))}
          </div>
        </div>
      )}
    </dialog>
  )
}
