// Shapes returned by the FastAPI backend (src/spyderweb/api/routes).

export type ModelName = 'arcface_r50' | 'sface' | 'adaface_ir101'

export interface SystemInfo {
  model: ModelName
  target_fpir: number
  quality_gate: number
  threshold: number
  threshold_source: 'calibrated' | 'provisional'
  device: string
  /** Days a copy of the database taken before an upgrade is kept. */
  upgrade_copy_days: number
  /** Days the pictures of a sighting answered "It's them" are kept: 1, 7 or 30 (owners choose). */
  confirmed_days: number
  /** Days the pictures of one answered "Someone else" are kept. */
  rejected_days: number
  /** Days the pictures of one nobody answered are kept. */
  unanswered_days: number
  /** Days the app says when those pictures go, before it deletes them. */
  warning_days: number
  version: string
  models_installed: Record<ModelName, boolean>
  subjects: number
  armed: number
  sources_online: number
  sources_total: number
}

export interface Subject {
  id: string
  name: string
  alias: string
  notes: string
  tags: string[]
  added_by: string
  added_at: string
  /** Who recorded that the person agreed, and when (by the server's clock). Empty: not recorded. */
  consent_by: string | null
  consent_at: string | null
  quality: number
  photos: number
  /** Fixed ids (never a position in the list), the main photo first. */
  photo_list: SubjectPhoto[]
  main_photo: number | null
  max_photos: number
  alert_count: number
  last_seen: string | null
  status: 'seen' | 'watching'
  armed: boolean
}

export interface SubjectPhoto {
  id: number
  main: boolean
  added_at: string
  added_by: string
}

export interface SubjectDetail extends Subject {
  history: Alert[]
}

/** "unanswered": nobody answered in time, so its pictures were deleted and it left To check. */
export type AlertStatus = 'unverified' | 'escalated' | 'confirmed' | 'rejected' | 'unanswered'

export interface Alert {
  id: string
  subject_id: string
  subject_name: string
  source_id: string
  camera_name: string
  raised_at: string
  updated_at: string
  similarity: number
  quality: number
  frames_seen: number
  in_view_s: number
  status: AlertStatus
  /** Estimated appearance; null in lists (it comes with a single sighting). */
  attributes: { label: string; confidence: number }[] | null
  /** Who answered; null for answers saved before this was recorded. */
  answered_by: string | null
  answered_at: string | null
  /** Grows with every change to the answer: a change made meanwhile by someone else is refused. */
  revision: number
  /** The clean-up deleted the photos, so the answer can no longer be changed. */
  photos_deleted: boolean
  /** Made outside its camera's alert hours: saved in To check without sound, notification or bar. */
  quiet: boolean
  /** When the pictures of an unanswered sighting will be deleted, once the app says so; else null. */
  pictures_delete_on: string | null
}

/** A photo given to search videos with. Only this session can see or use it. */
export interface PhotoSearch {
  id: string
  width: number
  height: number
  /** Each face found, as fractions of the photo: [x1, y1, x2, y2]. */
  faces: { bbox: [number, number, number, number] }[]
  /** The face chosen to look for; null until one is chosen (a photo with several faces). */
  face: number | null
}

/** Changes owners can make on the Settings page. */
export interface SettingsChanges {
  model?: ModelName
  target_fpir?: number
  quality_gate?: number
  confirmed_days?: 1 | 7 | 30
}

/** What happened to each sighting asked to be discarded. */
export interface DiscardResult {
  discarded: string[]
  /** Its pictures couldn't be deleted, so it was kept as it was. */
  kept: string[]
  /** Already gone. */
  missing: string[]
}

export interface Recording {
  id: string
  name: string
  camera: string
  duration_s: number
  added_at: string
  available: boolean
}

export type SourceKind = 'replay' | 'live' | 'network'

export interface CameraDevice {
  index: number
  name: string
  virtual: boolean
  built_in: boolean
}

export interface Source {
  id: string
  name: string
  kind: SourceKind
  /** "offline" is a fault; "off" means turned off (by an owner, or because nobody was watching). */
  status: 'connecting' | 'online' | 'offline' | 'off' | 'ended' | 'stopped'
  error: string
  resolution: string
  fps: number
  faces_seen: number
  started_at: string
  /** Flip left-right / rotate 180° (applied on the server before detection). */
  mirror: boolean
  rotate180: boolean
  /** When the camera first went offline; cleared when a picture arrives. */
  offline_since: string | null
  /** When new sightings ring; null means always. */
  alert_hours: AlertHours | null
  /** Keeps watching when nobody has the app open, and starts with it (this computer's cameras: no). */
  keep_watching: boolean
}

/** Days 0 (Monday) to 6 (Sunday); times "HH:MM". A range past midnight belongs to its start day. */
export interface AlertHours {
  days: number[]
  start: string
  end: string
}

export interface QuickScan {
  id: string
  quality: number
  armed_at: string
  operator: string
}

export interface Candidate {
  rank: number
  score: number
  quality: number
  video: string // the file name searched
  recording_id: string // the video it is in; its name is the one shown
  time_s: number
  position: number
  track_id: number
}

/** Matches in one video less than 5 s apart: one person passing, so one card. */
export interface Appearance {
  video: string
  recording_id: string
  start_s: number
  end_s: number
  start_position: number // 0–1 along the video
  end_position: number
  best_rank: number // the match with the highest score: the card's picture
  score: number
  ranks: number[] // every match in it, in time order
}

export interface Scan {
  id: string
  template_id: string
  label: string
  recording_ids: string[]
  status: 'queued' | 'indexing' | 'searching' | 'done' | 'failed'
  progress: number
  current: string
  faces_checked: number
  faces_unclear: number
  error: string
  result: {
    threshold: number
    target_fpir: number
    faces_searched: number
    best_score: number | null
    candidates: Candidate[]
    appearances: Appearance[] // all of them, best score first
    limit: number // how many appearances are shown at first; "Show more" adds as many again
  } | null
}

export interface PhotoAnalysis {
  width: number
  height: number
  faces: {
    bbox: [number, number, number, number] // normalised 0–1
    landmarks: [number, number][]
    quality: number
    breakdown: { detection: number; face_size: number; sharpness: number }
  }[]
}

export interface Calibration {
  model: ModelName
  quality_gate: number
  current: { threshold: number; source: 'calibrated' | 'provisional' }
  provisional_threshold: number | null
  calibrations: {
    target_fpir: number
    threshold: number
    non_mated_searches: number
    reliable: boolean
    calibrated_at: string
  }[]
  non_mated_scores: number[]
}

export interface AuditEntry {
  time: string
  operator: string
  action: string
  subject: string
  outcome: string
}

export interface FeedLine {
  time: string
  camera: string
  message: string
  kind: 'none' | 'low' | 'candidate' | 'scan'
}

/** Messages pushed over the /api/ws WebSocket. */
export type ServerEvent =
  | { type: 'hello' }
  | { type: 'system'; status: 'ready' | 'error'; error?: string }
  | ({ type: 'settings' } & Partial<SystemInfo>)
  | { type: 'subject'; action: 'added' | 'deleted'; id: string }
  | { type: 'quickscan'; action: 'armed' | 'discarded'; id: string }
  | { type: 'recording'; action: 'renamed'; id: string }
  | ({ type: 'source' } & Source)
  | ({ type: 'scan' } & Scan)
  | ({ type: 'feed' } & FeedLine)
  | { type: 'alert'; event: 'raised' | 'updated' | 'decided'; alert: Alert }
  | { type: 'alerts_discarded'; ids: string[] }

export type Role = 'owner' | 'staff'

/** Someone who can sign in. */
export interface Account {
  id: number
  name: string
  role: Role
}

/** What the sign-in screen may know before anyone has signed in. */
export interface SignInState {
  owner_needed: boolean
  models_installed: boolean
}

/** An account as owners see it in Settings. Never holds a password. */
export interface AccountDetails extends Account {
  created_at: string
  created_by: string
  password_changed_at: string
}

/** Encrypted backups, as owners see them in Settings. */
export interface BackupStatus {
  enabled: boolean
  folder: string | null
  last_success: { at: string; file: string; size: number } | null
  last_failure: { at: string; reason: string } | null
  running: boolean
  /** Shown to owners on Review: the last backup failed, or none worked for 3 days. */
  warning: string | null
  files: { name: string; size: number; made_at: string }[]
  keep: number
  left_out: string
  filevault: 'on' | 'off' | 'unknown'
}
