// Derived values computed from state. Keep components free of this logic.

import type { Alert } from '../api/types'
import type { AppState } from './reducer'

export function isPending(alert: Alert): boolean {
  return alert.status === 'unverified' || alert.status === 'escalated'
}

/** Sightings for the new-sighting bar: raised while the app is open and still unanswered. */
export function newSightings(state: AppState): Alert[] {
  return state.newSightings
    .map((id) => state.alerts.find((a) => a.id === id))
    .filter((a): a is Alert => a !== undefined && a.status === 'unverified')
}

/** The ones the bar announces: not those already marked "New" in Review's queue. */
export function unannounced(state: AppState): Alert[] {
  return newSightings(state).filter((a) => !state.review.shownAsNew.includes(a.id))
}

export function subjectById(state: AppState, id: string) {
  return state.subjects.find((s) => s.id === id)
}

export function onlineSources(state: AppState) {
  return state.sources.filter((s) => s.status === 'online')
}

export function isQuickScanWatching(state: AppState): boolean {
  return state.quickScan.phase !== 'idle' && state.quickScan.phase !== 'analyzing'
}
