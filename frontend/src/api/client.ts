// Typed client for the backend. The browser sends the session cookie with every request;
// the server takes the name for the activity log from it.

import type {
  Account,
  AccountDetails,
  BackupStatus,
  Alert,
  AlertHours,
  AlertStatus,
  AuditEntry,
  Calibration,
  CameraDevice,
  DiscardResult,
  PhotoAnalysis,
  QuickScan,
  PhotoSearch,
  Recording,
  Role,
  Scan,
  SettingsChanges,
  Source,
  SourceKind,
  Subject,
  SubjectDetail,
  SignInState,
  SystemInfo,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Told when the server says the session has ended (signed out elsewhere, a new password,
 * a removed account, or too long unused), so the app can show sign-in again. */
let sessionEnded: () => void = () => {}
export function whenSessionEnds(handler: () => void) {
  sessionEnded = handler
}

/** Addresses where a 401 is expected (a wrong password, or not signed in yet), not news of
 * an ended session. */
const SIGN_IN_PATHS = new Set(['/signin', '/setup', '/session'])

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  let payload: BodyInit | undefined
  if (body instanceof FormData) payload = body
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }

  const response = await fetch(`/api${path}`, { method, headers, body: payload, credentials: 'same-origin' })
  if (response.status === 401 && !SIGN_IN_PATHS.has(path)) sessionEnded()
  if (!response.ok) {
    let message = `${method} ${path} failed (${response.status})`
    try {
      const detail = (await response.json()).detail
      message = typeof detail === 'string' ? detail : (detail?.[0]?.msg ?? message)
    } catch {
      // keep the generic message
    }
    throw new ApiError(response.status, message)
  }
  return response.status === 204 ? (undefined as T) : (response.json() as Promise<T>)
}

function form(fields: Record<string, string | Blob>): FormData {
  const data = new FormData()
  for (const [key, value] of Object.entries(fields)) data.append(key, value)
  return data
}

export interface SubjectChanges {
  name?: string
  alias?: string
  notes?: string
  tags?: string[]
}

export interface ProfileFields {
  name: string
  alias: string
  notes: string
  tags: string
  /** The person agreed to be added, as confirmed by whoever is signed in. */
  consent: boolean
}

export const api = {
  signInState: () => request<SignInState>('GET', '/signin/state'),
  createOwner: (name: string, password: string, passwordAgain: string) =>
    request<Account>('POST', '/setup', { name, password, password_again: passwordAgain }),
  signIn: (name: string, password: string) => request<Account>('POST', '/signin', { name, password }),
  signOut: () => request<void>('POST', '/signout'),
  session: () => request<Account>('GET', '/session'),
  changeOwnPassword: (current: string, password: string, passwordAgain: string) =>
    request<Account>('PUT', '/session/password', { current, password, password_again: passwordAgain }),
  accounts: () => request<AccountDetails[]>('GET', '/accounts'),
  addAccount: (name: string, role: Role, password: string, passwordAgain: string) =>
    request<AccountDetails>('POST', '/accounts', { name, role, password, password_again: passwordAgain }),
  setRole: (id: number, role: Role) => request<AccountDetails>('PATCH', `/accounts/${id}/role`, { role }),
  setPassword: (id: number, password: string, passwordAgain: string) =>
    request<AccountDetails>('PUT', `/accounts/${id}/password`, { password, password_again: passwordAgain }),
  removeAccount: (id: number) => request<void>('DELETE', `/accounts/${id}`),

  backups: () => request<BackupStatus>('GET', '/backups'),
  enableBackups: (folder: string, password: string, passwordAgain: string) =>
    request<BackupStatus>('POST', '/backups/enable', { folder, password, password_again: passwordAgain }),
  backUpNow: () => request<BackupStatus>('POST', '/backups/run'),
  deleteBackups: () => request<BackupStatus & { deleted: number }>('DELETE', '/backups'),
  system: () => request<SystemInfo>('GET', '/system'),
  updateSettings: (changes: SettingsChanges) =>
    request<SystemInfo>('PUT', '/settings', changes),
  calibration: () => request<Calibration>('GET', '/calibration'),

  subjects: () => request<Subject[]>('GET', '/subjects'),
  subject: (id: string) => request<SubjectDetail>('GET', `/subjects/${id}`),
  /** Without consent the server refuses; with it, it records who confirmed it and when. */
  enrol: (photo: File, { consent, ...fields }: ProfileFields) =>
    request<Subject>('POST', '/subjects', form({ photo, ...fields, consent: String(consent) })),
  updateSubject: (id: string, changes: SubjectChanges) => request<Subject>('PATCH', `/subjects/${id}`, changes),
  recordConsent: (id: string) => request<Subject>('POST', `/subjects/${id}/consent`),
  deleteSubject: (id: string) => request<void>('DELETE', `/subjects/${id}`),
  /** 428: the face may be someone else; send again with `confirm` once the person agrees. */
  addPhoto: (id: string, photo: File, confirm: boolean) =>
    request<Subject>('POST', `/subjects/${id}/photos`, form({ photo, confirm: String(confirm) })),
  removePhoto: (id: string, photoId: number) => request<Subject>('DELETE', `/subjects/${id}/photos/${photoId}`),
  setMainPhoto: (id: string, photoId: number) => request<Subject>('POST', `/subjects/${id}/photos/${photoId}/main`),
  analyzePhoto: (photo: File) => request<PhotoAnalysis>('POST', '/faces/analyze', form({ photo })),

  recordings: () => request<Recording[]>('GET', '/recordings'),
  uploadRecording: (video: File, name: string, camera: string) =>
    request<Recording>('POST', '/recordings', form({ video, name, camera })),
  deleteRecording: (id: string) => request<void>('DELETE', `/recordings/${id}`),
  renameRecording: (id: string, name: string) => request<Recording>('PATCH', `/recordings/${id}`, { name }),
  startScan: (templateId: string, recordingIds: string[]) =>
    request<Scan>('POST', '/scans', { template_id: templateId, recording_ids: recordingIds }),
  scan: (id: string) => request<Scan>('GET', `/scans/${id}`),
  /** `uploadKey` is made by the page, so it can cancel the upload before it knows the id. */
  startPhotoSearch: (photo: File, uploadKey: string) =>
    request<PhotoSearch>('POST', '/photo-searches', form({ photo, upload_key: uploadKey })),
  /** The page is going while its photo is still uploading: the server never keeps it. */
  cancelPhotoUpload: (uploadKey: string) =>
    fetch(`/api/photo-searches/uploads/${uploadKey}`, { method: 'DELETE', credentials: 'same-origin', keepalive: true }).then(
      () => undefined,
      () => undefined,
    ),
  chooseSearchFace: (id: string, face: number) => request<PhotoSearch>('POST', `/photo-searches/${id}/face`, { face }),
  /** Delete a search photo. Also sent as the page closes (keepalive), and never signs out. */
  endPhotoSearch: (id: string) =>
    fetch(`/api/photo-searches/${id}`, { method: 'DELETE', credentials: 'same-origin', keepalive: true }).then(
      () => undefined,
      () => undefined,
    ),

  cameras: () => request<CameraDevice[]>('GET', '/cameras'),
  sources: () => request<Source[]>('GET', '/sources'),
  addSource: (kind: SourceKind, target: string, name = '') =>
    request<Source>('POST', '/sources', { kind, target, name }),
  stopSource: (id: string) => request<Source>('POST', `/sources/${id}/stop`),
  removeSource: (id: string) => request<void>('DELETE', `/sources/${id}`),
  reconnectSource: (id: string) => request<Source>('POST', `/sources/${id}/reconnect`),
  renameSource: (id: string, name: string) => request<Source>('PATCH', `/sources/${id}`, { name }),
  setAlertHours: (id: string, hours: AlertHours | null) =>
    request<Source>('PUT', `/sources/${id}/alert-hours`, { hours }),
  setKeepWatching: (id: string, keepWatching: boolean) =>
    request<Source>('PUT', `/sources/${id}/keep-watching`, { keep_watching: keepWatching }),
  orientSource: (id: string, mirror: boolean, rotate180: boolean) =>
    request<Source>('POST', `/sources/${id}/orientation`, { mirror, rotate180 }),

  quickScans: () => request<QuickScan[]>('GET', '/quickscans'),
  quickScan: (photo: File) => request<QuickScan>('POST', '/quickscans', form({ photo })),
  discardQuickScan: (id: string) => request<void>('DELETE', `/quickscans/${id}`),
  saveQuickScan: (id: string, fields: ProfileFields) =>
    request<Subject & { quick_look_problem?: string }>('POST', `/quickscans/${id}/save`, form({ ...fields, consent: String(fields.consent) })),

  alerts: () => request<Alert[]>('GET', '/alerts'),
  alert: (id: string) => request<Alert>('GET', `/alerts/${id}`),
  decideAlert: (id: string, status: Exclude<AlertStatus, 'unverified'>, note: string, revision: number) =>
    request<Alert>('POST', `/alerts/${id}/decision`, { status, note, revision }),
  reportOpened: (id: string) => request<void>('POST', `/alerts/${id}/report`),
  undoAnswer: (id: string, revision: number) => request<Alert>('POST', `/alerts/${id}/undo`, { revision }),
  discardAlerts: (ids: string[]) => request<DiscardResult>('POST', '/alerts/discard', { ids }),
  audit: () => request<AuditEntry[]>('GET', '/audit'),
}

/** URLs for images and streams (used directly in <img src>). */
export const media = {
  // The main photo, versioned by enrolment time and by which photo is main (it can change).
  // Subject IDs are no longer reused after a delete, but databases from before that fix may
  // hold reused IDs whose old photo is still cached.
  subjectPhoto: (subject: { id: string; added_at: string; main_photo?: number | null }) =>
    `/api/subjects/${subject.id}/photo?v=${encodeURIComponent(subject.added_at)}-${subject.main_photo ?? ''}`,
  /** The main photo cropped around its face. Only there if it shows exactly one: else 404. */
  subjectFace: (subject: { id: string; added_at: string; main_photo?: number | null }) =>
    `/api/subjects/${subject.id}/face.jpg?v=${encodeURIComponent(subject.added_at)}-${subject.main_photo ?? ''}`,
  /** One of a person's photos, by its fixed id (photo ids are never given out again). */
  personPhoto: (subjectId: string, photoId: number) => `/api/subjects/${subjectId}/photos/${photoId}`,
  quickScanPhoto: (id: string) => `/api/quickscans/${id}/photo`,
  quickScanFace: (id: string) => `/api/quickscans/${id}/face.jpg`,
  searchPhoto: (id: string) => `/api/photo-searches/${id}/photo`,
  alertFace: (id: string, version = '') => `/api/alerts/${id}/face.jpg?v=${version}`,
  alertFrame: (id: string, version = '') => `/api/alerts/${id}/frame.jpg?v=${version}`,
  stream: (sourceId: string) => `/api/sources/${sourceId}/stream`,
  candidateFace: (scanId: string, rank: number) => `/api/scans/${scanId}/candidates/${rank}/face.jpg`,
}
