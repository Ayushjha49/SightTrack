// Plain words for a camera's state.

import type { Source } from '../../api/types'
import { APP_NAME } from '../../lib/brand'
import { whenLabel } from '../../lib/format'

/** Why a camera has no picture, in the backend's own words where they are already plain. */
export function offlineReason(source: Source): string {
  const error = source.error.trim()
  if (!error) return 'No picture is coming through.'
  if (error === 'signal lost') return 'The picture stopped coming through.'
  return withoutLogin(error)
}

export function cameraState(source: Source): string {
  switch (source.status) {
    case 'online':
      return source.kind === 'replay' ? 'Playing a recorded video' : 'Live'
    case 'connecting':
      return 'Connecting…'
    case 'off':
      return 'Off'
    case 'ended':
      return 'Finished playing'
    case 'stopped':
      return 'Removed'
    default:
      return offlineSince(source) ?? 'Offline'
  }
}

/** "Offline since 5:37 am", with the date when it was not today. */
export function offlineSince(source: Source): string | null {
  return source.status === 'offline' && source.offline_since ? `Offline since ${whenLabel(source.offline_since)}` : null
}

/** Only a fault needs attention. A camera that is off is not a fault. */
export const needsAttention = (source: Source) => source.status === 'offline'

/** This computer's camera, switched on (or trying to be): its light may be on. */
export const computerCameraOn = (source: Source) =>
  source.kind === 'live' && (source.status === 'connecting' || source.status === 'online' || source.status === 'offline')

export const KEEPS_WATCHING = `This camera also runs when nobody is signed in, and starts with ${APP_NAME}.`
export const ONLY_WHEN_ASKED = `It starts only when an owner turns it on, and turns off when nobody has had ${APP_NAME} open for a minute.`

/**
 * Remove logins from addresses inside a message: everything up to the last "@" before the
 * host, and any query string (some cameras take ?user=…&pwd=…). The server already does
 * this; it is repeated here so a password can never reach the screen.
 */
export function withoutLogin(text: string): string {
  return text.replace(/(\w+:\/\/)([^\s/'"]*@)?([^\s/?#@'"]*)([^\s?#'"]*)(?:[?#][^\s'"]*)?/g, '$1$3$4')
}

export function kindWords(source: Source): string {
  return { replay: 'Recorded video', live: 'This computer’s camera', network: 'Network camera' }[source.kind]
}
