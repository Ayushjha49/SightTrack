// Pure state transitions. Server data arrives via `loaded`, `server` (WebSocket) and
// small upserts after API calls; no fetching or timers here.

import type {
  Account,
  Alert,
  FeedLine,
  QuickScan,
  Recording,
  Scan,
  ServerEvent,
  Source,
  Role,
  Subject,
  SystemInfo,
} from '../api/types'

import { answered, EMPTY_REVIEW, openNext, settleReview, undone, type LastAnswer, type ReviewState } from './review'

const FEED_LENGTH = 14

export type QuickScanPhase =
  | 'idle'
  | 'analyzing'
  | 'armed'
  | 'picker'
  | 'scanning'
  | 'found'
  | 'no-match'

export interface QuickScanState {
  phase: QuickScanPhase
  id: string | null
  photoUrl: string | null
  quality: number | null
  armedAt: string | null
  recordings: string[]
  scanId: string | null
  problem: string | null // why stopping it failed (the photo couldn't be deleted)
}

export interface SearchState {
  templateId: string | null
  recordings: string[]
  scanId: string | null
}

export interface AppState {
  /** Whether someone is signed in; "checking" until the server has said. */
  session: 'checking' | 'signedIn' | 'signedOut'
  /** The session ended by itself (not by signing out): sign-in says so, then returns. */
  sessionEnded: boolean
  /** The signed-in person's name, as the activity log saves it. */
  operator: string | null
  role: Role | null
  connected: boolean
  /** The live connection has been up at least once since signing in. */
  hadConnection: boolean
  backend: 'loading' | 'ready' | 'error'
  backendError: string
  system: SystemInfo | null
  subjects: Subject[]
  recordings: Recording[]
  sources: Source[]
  alerts: Alert[]
  feed: (FeedLine & { id: number })[]
  scans: Record<string, Scan>
  quickScan: QuickScanState
  search: SearchState
  /** Sightings raised while the app is open that nobody has opened or closed the bar for yet. */
  newSightings: string[]
  toast: { id: number; message: string } | null
  /** The review desk on Today. Kept here so notes and Undo survive a change of page. */
  review: ReviewState
}

export interface Snapshot {
  system: SystemInfo
  subjects: Subject[]
  recordings: Recording[]
  sources: Source[]
  alerts: Alert[]
  quickScans: QuickScan[]
}

export type Action =
  | { type: 'signedIn'; account: Account }
  | { type: 'signedOut'; ended: boolean }
  | { type: 'loaded'; snapshot: Snapshot }
  | { type: 'loadFailed'; error: string }
  | { type: 'connection'; connected: boolean }
  | { type: 'server'; event: ServerEvent }
  | { type: 'system'; system: SystemInfo }
  | { type: 'subjects'; subjects: Subject[] }
  | { type: 'recordings'; recordings: Recording[] }
  | { type: 'sources'; sources: Source[] }
  | { type: 'upsertAlert'; alert: Alert }
  | { type: 'removeAlerts'; ids: string[] }
  | { type: 'newSightings'; ids: string[] }
  | { type: 'sawSighting'; id: string }
  | { type: 'dismissNewSightings' }
  | { type: 'toast'; message: string }
  | { type: 'clearToast' }
  | { type: 'quickScan'; changes: Partial<QuickScanState> }
  | { type: 'quickScanReset' }
  | { type: 'search'; changes: Partial<SearchState> }
  | { type: 'upsertScan'; scan: Scan }
  | { type: 'review'; changes: Partial<ReviewState> }
  | { type: 'reviewAnswered'; last: LastAnswer; order: string[] }
  | { type: 'reviewUndone' }
  | { type: 'reviewNext'; order: string[] }
  | { type: 'reviewNote'; id: string; note: string }
  | { type: 'shownAsNew'; ids: string[] }

const IDLE_QUICK_SCAN: QuickScanState = {
  phase: 'idle',
  id: null,
  photoUrl: null,
  quality: null,
  armedAt: null,
  recordings: [],
  scanId: null,
  problem: null,
}

export function createInitialState(session: AppState['session'] = 'checking', sessionEnded = false): AppState {
  return {
    session,
    sessionEnded,
    operator: null,
    role: null,
    connected: false,
    hadConnection: false,
    backend: 'loading',
    backendError: '',
    system: null,
    subjects: [],
    recordings: [],
    sources: [],
    alerts: [],
    feed: [],
    scans: {},
    quickScan: IDLE_QUICK_SCAN,
    search: { templateId: null, recordings: [], scanId: null },
    newSightings: [],
    toast: null,
    review: EMPTY_REVIEW,
  }
}

let feedCounter = 0

/** Discarded sightings leave every list at once. */
function withoutAlerts(state: AppState, ids: string[]): AppState {
  const gone = new Set(ids)
  if (!state.alerts.some((a) => gone.has(a.id)) && !state.newSightings.some((id) => gone.has(id))) return state
  return {
    ...state,
    alerts: state.alerts.filter((a) => !gone.has(a.id)),
    newSightings: state.newSightings.filter((id) => !gone.has(id)),
  }
}

function upsert<T extends { id: string }>(items: T[], item: T): T[] {
  const index = items.findIndex((x) => x.id === item.id)
  if (index === -1) return [item, ...items]
  const copy = items.slice()
  copy[index] = item
  return copy
}

function toast(state: AppState, message: string): AppState['toast'] {
  return { id: (state.toast?.id ?? 0) + 1, message }
}

const isFinished = (scan: Scan | undefined) => scan?.status === 'done' || scan?.status === 'failed'

/** Store a scan update and advance the quick-scan panel when its scan finishes. */
function withScan(state: AppState, scan: Scan): AppState {
  // Updates can arrive out of order (a cached scan may finish before its start request
  // returns); never let a finished scan fall back to an earlier state.
  if (isFinished(state.scans[scan.id]) && !isFinished(scan)) return state
  const scans = { ...state.scans, [scan.id]: scan }
  let { quickScan } = state
  const finished = scan.status === 'done' || scan.status === 'failed'
  if (quickScan.scanId === scan.id && finished) {
    const found = scan.status === 'done' && (scan.result?.candidates.length ?? 0) > 0
    const phase = scan.status === 'failed' ? 'armed' : found ? 'found' : 'no-match'
    quickScan = { ...quickScan, phase }
  }
  const message = scan.status === 'failed' ? toast(state, `The search stopped: ${scan.error}`) : state.toast
  return { ...state, scans, quickScan, toast: message }
}

function onServer(state: AppState, event: ServerEvent): AppState {
  switch (event.type) {
    case 'hello':
    case 'subject':
    case 'quickscan':
    case 'recording':
      return state // handled as side effects (refetch) in the store
    case 'system':
      return event.status === 'error' ? { ...state, backendError: event.error ?? 'Backend error' } : state
    case 'settings': {
      if (!state.system) return state
      const { type: _type, ...changes } = event
      return { ...state, system: { ...state.system, ...changes } }
    }
    case 'source': {
      const { type: _type, ...source } = event
      const sources =
        source.status === 'stopped'
          ? state.sources.filter((s) => s.id !== source.id)
          : upsert(state.sources, source)
      // A renamed camera: its sightings show the new name too.
      const renamed = source.status !== 'stopped' && state.alerts.some((a) => a.source_id === source.id && a.camera_name !== source.name)
      const alerts = renamed
        ? state.alerts.map((a) => (a.source_id === source.id ? { ...a, camera_name: source.name } : a))
        : state.alerts
      return { ...state, sources, alerts }
    }
    case 'feed': {
      const { type: _type, ...line } = event
      feedCounter += 1
      return { ...state, feed: [{ ...line, id: feedCounter }, ...state.feed].slice(0, FEED_LENGTH) }
    }
    case 'scan': {
      const { type: _type, ...scan } = event
      return withScan(state, scan)
    }
    case 'alert':
      // New sightings are added to the bar by the store, which also decides on sound.
      return { ...state, alerts: upsert(state.alerts, event.alert) }
    case 'alerts_discarded':
      return withoutAlerts(state, event.ids)
  }
}

export function reducer(state: AppState, action: Action): AppState {
  const next = reduce(state, action)
  if (next.alerts === state.alerts && next.review === state.review) return next
  const review = settleReview(state.alerts, next.alerts, next.review)
  return review === next.review ? next : { ...next, review }
}

function reduce(state: AppState, action: Action): AppState {
  switch (action.type) {
    case 'signedIn':
      return { ...state, session: 'signedIn', sessionEnded: false, operator: action.account.name, role: action.account.role }
    case 'signedOut':
      // Forget everything loaded under the previous name.
      return createInitialState('signedOut', action.ended)
    case 'loaded': {
      const { snapshot } = action
      const armed = snapshot.quickScans[0]
      const quickScan: QuickScanState = armed
        ? {
            ...IDLE_QUICK_SCAN,
            phase: 'armed',
            id: armed.id,
            quality: armed.quality,
            armedAt: armed.armed_at,
          }
        : state.quickScan
      return {
        ...state,
        backend: 'ready',
        backendError: '',
        system: snapshot.system,
        subjects: snapshot.subjects,
        recordings: snapshot.recordings,
        sources: snapshot.sources,
        alerts: snapshot.alerts,
        quickScan,
      }
    }
    case 'loadFailed':
      return { ...state, backend: 'error', backendError: action.error }
    case 'connection':
      return { ...state, connected: action.connected, hadConnection: state.hadConnection || action.connected }
    case 'server':
      return onServer(state, action.event)
    case 'system':
      return { ...state, system: action.system }
    case 'subjects':
      return { ...state, subjects: action.subjects }
    case 'recordings':
      return { ...state, recordings: action.recordings }
    case 'sources':
      return { ...state, sources: action.sources }
    case 'upsertAlert':
      return { ...state, alerts: upsert(state.alerts, action.alert) }
    case 'newSightings': {
      const fresh = action.ids.filter((id) => !state.newSightings.includes(id))
      return fresh.length ? { ...state, newSightings: [...fresh, ...state.newSightings] } : state
    }
    case 'removeAlerts':
      return withoutAlerts(state, action.ids)
    case 'sawSighting':
      return state.newSightings.includes(action.id)
        ? { ...state, newSightings: state.newSightings.filter((id) => id !== action.id) }
        : state
    case 'dismissNewSightings':
      return { ...state, newSightings: [] }
    case 'toast':
      return { ...state, toast: toast(state, action.message) }
    case 'clearToast':
      return { ...state, toast: null }
    case 'quickScan':
      return { ...state, quickScan: { ...state.quickScan, ...action.changes } }
    case 'quickScanReset':
      return { ...state, quickScan: IDLE_QUICK_SCAN }
    case 'search':
      return { ...state, search: { ...state.search, ...action.changes } }
    case 'upsertScan':
      return withScan(state, action.scan)
    case 'review':
      return { ...state, review: { ...state.review, ...action.changes } }
    case 'reviewAnswered':
      return { ...state, review: answered(state.alerts, state.review, action.last, action.order) }
    case 'reviewUndone':
      return { ...state, review: undone(state.review) }
    case 'reviewNext':
      return { ...state, review: openNext(state.alerts, state.review, action.order) }
    case 'reviewNote':
      return { ...state, review: { ...state.review, notes: { ...state.review.notes, [action.id]: action.note } } }
    case 'shownAsNew':
      return { ...state, review: { ...state.review, shownAsNew: [...new Set([...state.review.shownAsNew, ...action.ids])] } }
  }
}
