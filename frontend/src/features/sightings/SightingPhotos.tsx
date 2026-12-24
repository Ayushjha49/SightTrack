import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { Photo } from '../../components/Photo'
import { cn } from '../../lib/cn'
import { whenLabel } from '../../lib/format'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { savedPhoto, sightingName } from './words'

/** The saved photo beside the face the camera saw. Their words sit under the pictures, never on a face. */
export function SightingPhotos({ alert, className, photoClassName }: { alert: Alert; className?: string; photoClassName?: string }) {
  const { state } = useStore()
  const subject = subjectById(state, alert.subject_id)
  const name = sightingName(alert, subject)
  const saved = savedPhoto(alert, subject)
  // The boxes are too narrow in a smaller window to fill without cutting into a face.
  const narrow = 'max-xl:object-contain'
  return (
    <div className={cn('grid min-h-0 grid-cols-2 gap-2', className)}>
      <figure className="flex min-h-0 min-w-0 flex-col gap-1.5">
        <div className={cn('relative min-h-0 overflow-hidden rounded-photo bg-second', photoClassName ?? 'flex-1')}>
          <Photo src={saved?.face} instead={saved?.whole} alt={`Saved photo of ${name}`} className={narrow} />
        </div>
        <figcaption className="truncate px-1 text-label font-semibold">Saved photo</figcaption>
      </figure>
      <figure className="flex min-h-0 min-w-0 flex-col gap-1.5">
        <div className={cn('relative min-h-0 overflow-hidden rounded-photo bg-second', photoClassName ?? 'flex-1')}>
          <Photo
            src={media.alertFace(alert.id, alert.updated_at)}
            alt={`Face seen by ${alert.camera_name}`}
            className={narrow}
          />
        </div>
        <figcaption className="truncate px-1 text-label font-semibold">Seen {whenLabel(alert.raised_at)}</figcaption>
      </figure>
    </div>
  )
}
