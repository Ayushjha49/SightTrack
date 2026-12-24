// Which pictures belong to a sighting, and how each fits its box.

import { media } from '../../api/client'
import type { Alert, Subject } from '../../api/types'
import { isToday, shortDate, whenLabel } from '../../lib/format'
import { isQuickLook, savedPhoto, sightingName } from '../sightings/words'

export interface Picture {
  src: string | null
  alt: string
  caption: string
}

export interface SavedPicture extends Picture {
  /** Only when `src` is cropped around the face: the whole photo it comes from. */
  whole: string | null
  /** Show it whole, even when filling its box would cut off only a little. */
  uncut?: boolean
}

export interface SightingPictures {
  saved: SavedPicture
  seen: Picture
  scene: Picture
}

/**
 * `noCrop`: the address of a crop that turned out not to be there, so the whole photo shows.
 * `short`: on a phone the caption gives only the date of an earlier day; the time is by the camera.
 */
export function picturesOf(alert: Alert, subject: Subject | undefined, short: boolean, noCrop: string | null): SightingPictures {
  const quickLook = !subject && isQuickLook(alert)
  const photo = savedPhoto(alert, subject)
  const cropped = photo !== null && photo.face !== noCrop
  const kept = (src: string) => (alert.photos_deleted ? null : src)
  return {
    saved: {
      src: photo && (cropped ? photo.face : photo.whole),
      whole: cropped ? photo.whole : null,
      alt: `Saved photo of ${sightingName(alert, subject)}`,
      caption: quickLook ? 'Quick look photo' : 'Saved photo',
    },
    seen: {
      src: kept(media.alertFace(alert.id, alert.updated_at)),
      alt: `Face seen by ${alert.camera_name}`,
      caption: `Seen ${short && !isToday(alert.raised_at) ? shortDate(alert.raised_at) : whenLabel(alert.raised_at)}`,
    },
    scene: {
      src: kept(media.alertFrame(alert.id, alert.updated_at)),
      alt: `Full picture from ${alert.camera_name}`,
      caption: 'Full camera picture',
    },
  }
}

/** The most of a photo's width or height that may be cut off to fill its box. */
const MOST_CUT = 0.15

/**
 * Whether a photo may fill its box. Nothing says where the face is in a saved photo that isn't
 * cropped, so one of a very different shape is shown whole instead.
 */
export function mayFill(photo: { width: number; height: number }, box: { width: number; height: number }): boolean {
  const a = photo.width / photo.height
  const b = box.width / box.height
  return 1 - Math.min(a / b, b / a) <= MOST_CUT
}
