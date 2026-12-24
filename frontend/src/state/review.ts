// The review desk on Today: which sighting is open, what is waiting, the last answer (for
// Undo) and notes not saved yet. Pure functions; the reducer calls them.

import type { Alert, AlertStatus } from '../api/types'
import { isPending } from './selectors'

export type Answer = Exclude<AlertStatus, 'unverified' | 'unanswered'>

export interface LastAnswer {
  alert: Alert // as it was saved: Undo only ever undoes this answer
  name: string
  answer: Answer
  /** The note typed with it, put back if the answer is undone. */
  note: string
  /** False when "Not sure" was pressed again: that only moves the sighting to the end. */
  saved: boolean
  /** Why Undo didn't work. */
  problem: string
}

export interface ReviewState {
  shownId: string | null
  /** Marked "Not sure" here, in that order: they wait at the end of the queue. */
  aside: string[]
  /** "Not sure" since the last "Look again": not opened again by itself. */
  passed: string[]
  last: LastAnswer | null
  notes: Record<string, string>
  /** One plain line about the desk itself, such as why the open sighting went away. */
  message: string
  /** New sightings already marked "New" in the queue: other pages don't announce them again. */
  shownAsNew: string[]
}

export const EMPTY_REVIEW: ReviewState = {
  shownId: null,
  aside: [],
  passed: [],
  last: null,
  notes: {},
  message: '',
  shownAsNew: [],
}

/** Everything waiting: newest first, then the ones someone wasn't sure about. */
export function reviewQueue(alerts: Alert[], review: ReviewState): Alert[] {
  const pending = alerts.filter(isPending)
  const unsure = (a: Alert) => a.status === 'escalated' || review.aside.includes(a.id)
  const place = (a: Alert) => review.aside.indexOf(a.id)
  return [
    ...pending.filter((a) => !unsure(a)),
    ...pending.filter((a) => unsure(a) && place(a) === -1),
    ...pending.filter((a) => place(a) !== -1).sort((a, b) => place(a) - place(b)),
  ]
}

/**
 * The sighting to open after `id`: the next one down the queue as it was (`order`), then from
 * the top. Ones nobody has looked at come before "Not sure" ones; null when only sightings
 * passed over in this round are left.
 */
function nextAfter(alerts: Alert[], review: ReviewState, id: string | null, order: string[]): string | null {
  const queue = reviewQueue(alerts, review).filter((a) => a.id !== id && !review.passed.includes(a.id))
  const at = id === null ? -1 : order.indexOf(id)
  const isBelow = (a: Alert) => order.indexOf(a.id) > at
  const first = (list: Alert[]) => list.find(isBelow) ?? list[0]
  const fresh = queue.filter((a) => a.status === 'unverified')
  return (first(fresh) ?? first(queue))?.id ?? null
}

/** Open the next sighting after the one shown. */
export function openNext(alerts: Alert[], review: ReviewState, order: string[]): ReviewState {
  return { ...review, message: '', shownId: nextAfter(alerts, review, review.shownId, order) }
}

/**
 * After the sightings change: the one shown stays, whatever else arrives. Only if it was
 * discarded, or nothing was shown, does another one open.
 */
export function settleReview(before: Alert[], alerts: Alert[], review: ReviewState): ReviewState {
  const { shownId } = review
  if (shownId !== null && alerts.some((a) => a.id === shownId)) return review
  const order = reviewQueue(before, review).map((a) => a.id)
  const next = nextAfter(alerts, review, shownId, order)
  if (next === shownId) return review
  const message = shownId === null ? review.message : 'The sighting you had open was discarded.'
  return { ...review, shownId: next, message }
}

/** An answer was saved (or "Not sure" pressed again): remember it and move on. */
export function answered(alerts: Alert[], review: ReviewState, last: LastAnswer, order: string[]): ReviewState {
  const { id } = last.alert
  const notes = { ...review.notes }
  if (last.saved) delete notes[id] // it went with the answer; otherwise it stays as a draft
  const without = (ids: string[]) => ids.filter((x) => x !== id)
  const unsure = last.answer === 'escalated'
  const after: ReviewState = {
    ...review,
    notes,
    last,
    aside: unsure ? [...without(review.aside), id] : without(review.aside),
    passed: unsure ? [...without(review.passed), id] : without(review.passed),
  }
  return review.shownId === id ? openNext(alerts, after, order) : after
}

/** The last answer was undone: open that sighting again, with its note. */
export function undone(review: ReviewState): ReviewState {
  if (!review.last) return review
  const { alert, note } = review.last
  return {
    ...review,
    shownId: alert.id,
    message: '',
    last: null,
    notes: note ? { ...review.notes, [alert.id]: note } : review.notes,
  }
}
