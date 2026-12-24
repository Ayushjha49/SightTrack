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

export interface SightingPictures {
  saved: Picture
  seen: Picture
  scene: Picture
}

/** `short`: on a phone the caption gives only the date of an earlier day; the time is by the camera. */
export function picturesOf(alert: Alert, subject: Subject | undefined, short: boolean): SightingPictures {
  const quickLook = !subject && isQuickLook(alert)
  const kept = (src: string) => (alert.photos_deleted ? null : src)
  return {
    saved: {
      src: savedPhoto(alert, subject),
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
 * Whether a photo may fill its box. A saved photo is the original upload and nothing says where
 * the face is, so a photo of a very different shape is shown whole instead.
 */
export function mayFill(photo: { width: number; height: number }, box: { width: number; height: number }): boolean {
  const a = photo.width / photo.height
  const b = box.width / box.height
  return 1 - Math.min(a / b, b / a) <= MOST_CUT
}
