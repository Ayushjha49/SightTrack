// Plain words for a sighting: who it may be, where it was seen, and its state.

import { media } from '../../api/client'
import type { Alert, AlertStatus, DiscardResult, Subject } from '../../api/types'
import { countWord, dayAndMonth, durationWords, seenLabel, shortDate } from '../../lib/format'
import { isPending } from '../../state/selectors'

export const isQuickLook = (alert: Alert) => alert.subject_id.startsWith('QS-')

/** The name to ask about. Removed people and unsaved quick-look photos have none. */
export function sightingName(alert: Alert, subject: Subject | undefined): string {
  if (subject) return subject.name
  if (isQuickLook(alert)) return 'the person in your quick look photo'
  return 'a person who has since been removed'
}

export interface SavedPhoto {
  /** Cropped around the face. The server has none unless the photo shows exactly one face. */
  face: string
  whole: string
}

/** The saved photo to compare with, if it still exists. */
export function savedPhoto(alert: Alert, subject: Subject | undefined): SavedPhoto | null {
  if (subject) return { face: media.subjectFace(subject), whole: media.subjectPhoto(subject) }
  if (isQuickLook(alert)) return { face: media.quickScanFace(alert.subject_id), whole: media.quickScanPhoto(alert.subject_id) }
  return null
}

/** "Front entrance, seen for 12 seconds": under the score. */
export function sightingSentence(alert: Alert): string {
  return `${alert.camera_name}, seen for ${durationWords(alert.in_view_s)}`
}

const STATUS_WORDS: Record<AlertStatus, string> = {
  unverified: 'To check',
  escalated: 'Needs a second look',
  confirmed: 'Confirmed',
  rejected: 'Someone else',
  unanswered: 'Not answered',
}

export function statusWords(alert: Alert): string {
  return STATUS_WORDS[alert.status]
}

/** "Its pictures will be deleted on 3 January": shown for the last days of an unanswered sighting. */
export function deletionWarning(alert: Alert): string | null {
  return alert.pictures_delete_on ? `Its pictures will be deleted on ${dayAndMonth(alert.pictures_delete_on)}` : null
}

/** The same in a few words, for the narrow queue: "Deletes on 3 Jan". */
export function shortDeletionWarning(alert: Alert): string | null {
  return alert.pictures_delete_on ? `Deletes on ${shortDate(alert.pictures_delete_on)}` : null
}

/** Made outside its camera's alert hours: saved without the sound, notification or bar. */
export const QUIET_LABEL = 'Outside alert hours'

/** Unanswered sightings are the only thing shown in the attention colour. */
export function statusTone(alert: Alert): string {
  return isPending(alert) ? 'font-semibold text-attention-ink' : 'text-quiet'
}

/** "By asha · Today, 10:42 am". Older answers didn't record who gave them: say so, don't guess. */
export function answeredBy(alert: Alert): string {
  const when = alert.answered_at ? seenLabel(alert.answered_at) : 'time not recorded'
  return alert.answered_by ? `By ${alert.answered_by} · ${when}` : `By: not recorded · ${when}`
}

export const DISCARD_QUESTION = 'Discard this sighting?'
export const DISCARD_WORDS = 'Its pictures are deleted for good.'

/** "3 discarded. 1 kept: its pictures couldn't be deleted." */
export function discardResultWords(result: DiscardResult): string {
  const done = result.discarded.length + result.missing.length
  const kept = result.kept.length
  const parts: string[] = []
  if (done) parts.push(`${countWord(done)} discarded.`)
  if (kept === 1) parts.push(`${done ? 'One' : 'It'} was kept: its pictures couldn’t be deleted. Try again later.`)
  if (kept > 1) parts.push(`${countWord(kept)} were kept: their pictures couldn’t be deleted. Try again later.`)
  return parts.join(' ')
}
