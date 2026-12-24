import { useEffect, useRef } from 'react'

import { Photo } from '../../components/Photo'
import { Button } from '../../components/ui'
import { cn } from '../../lib/cn'
import type { SightingPictures } from './pictures'

export type Enlarged = 'faces' | 'scene'

/**
 * Pictures of a sighting, whole and as large as the window allows. The two faces open together,
 * side by side, or one above the other on a phone held upright, where that makes them bigger.
 */
export function EnlargedPictures({
  open,
  title,
  pictures,
  onClose,
}: {
  open: Enlarged | null
  title: string
  pictures: SightingPictures
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  const shown = open === 'scene' ? [pictures.scene] : [pictures.saved, pictures.seen]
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
          <div className={cn('grid gap-3', shown.length === 2 && cn('grid-cols-2', stack))}>
            {shown.map((picture) => (
              <figure key={picture.caption} className="flex min-w-0 flex-col gap-1.5">
                <div
                  className={cn(
                    'relative overflow-hidden rounded-photo',
                    shown.length === 2
                      ? 'h-[calc(100dvh-206px)] max-md:portrait:h-[calc((100dvh-218px)/2)]'
                      : 'aspect-video max-h-[calc(100dvh-206px)]',
                  )}
                >
                  <Photo src={picture.src} alt={picture.alt} whole />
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
