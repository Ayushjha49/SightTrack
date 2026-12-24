// What the History list shows: All / To check / Checked, a name, a camera and dates. Links
// from Review can also ask for one person, or only the sightings answered "Someone else".
// Everything lives in the page address, so a filtered list can be bookmarked or shared.

import type { Alert, Source, Subject } from '../../api/types'
import { isPending } from '../../state/selectors'
import { sightingName } from './words'

export type Show = 'all' | 'to-check' | 'checked'

/** Only sightings with this answer (from Review's "were someone else" line). */
export type AnswerFilter = '' | 'someone-else'

export interface Filters {
  show: Show
  /** One person's sightings, by id (from Review's "See all"). */
  person: string
  answer: AnswerFilter
  name: string
  camera: string
  from: string // YYYY-MM-DD, or ''
  to: string
}

export const PAGE_SIZE = 50

export function readFilters(params: URLSearchParams): Filters {
  const show = params.get('show')
  return {
    show: show === 'to-check' || show === 'checked' ? show : 'all',
    person: params.get('person') ?? '',
    answer: params.get('answer') === 'someone-else' ? 'someone-else' : '',
    name: params.get('name') ?? '',
    camera: params.get('camera') ?? '',
    from: validDay(params.get('from')),
    to: validDay(params.get('to')),
  }
}

function validDay(value: string | null): string {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : ''
}

/** The page address for these filters ("" when nothing is chosen). */
export function filterQuery(filters: Filters): string {
  const params = new URLSearchParams()
  if (filters.show !== 'all') params.set('show', filters.show)
  if (filters.person) params.set('person', filters.person)
  if (filters.answer) params.set('answer', filters.answer)
  if (filters.name.trim()) params.set('name', filters.name)
  if (filters.camera) params.set('camera', filters.camera)
  if (filters.from) params.set('from', filters.from)
  if (filters.to) params.set('to', filters.to)
  const text = params.toString()
  return text ? `?${text}` : ''
}

/** A name, camera or date is chosen (All / To check / Checked is not counted). */
export function narrowed(filters: Filters): boolean {
  return Boolean(filters.person || filters.answer || filters.name.trim() || filters.camera || filters.from || filters.to)
}

/** How many choices are on, for the folded "Filters" button. */
export function filtersOn(filters: Filters): number {
  return [filters.person, filters.answer, filters.name.trim(), filters.camera, filters.from, filters.to].filter(Boolean).length
}

export function matchesFilters(alert: Alert, filters: Filters, subject: Subject | undefined): boolean {
  if (filters.show === 'to-check' && !isPending(alert)) return false
  if (filters.show === 'checked' && isPending(alert)) return false
  if (filters.person && alert.subject_id !== filters.person) return false
  if (filters.answer === 'someone-else' && alert.status !== 'rejected') return false
  if (filters.camera && alert.source_id !== filters.camera) return false
  const day = alert.raised_at.slice(0, 10) // the server's local date and time
  if (filters.from && day < filters.from) return false
  if (filters.to && day > filters.to) return false
  const query = filters.name.trim().toLocaleLowerCase()
  if (query) {
    const names = [sightingName(alert, subject), subject?.alias ?? ''].map((n) => n.toLocaleLowerCase())
    if (!names.some((n) => n.includes(query))) return false
  }
  return true
}

export interface CameraChoice {
  id: string
  name: string
  removed: boolean
}

/** Cameras on the wall, then cameras since removed that still have sightings. */
export function cameraChoices(sources: Source[], alerts: Alert[]): CameraChoice[] {
  const current = sources.map((s) => ({ id: s.id, name: s.name, removed: false }))
  const known = new Set(current.map((c) => c.id))
  const removed = new Map<string, CameraChoice>()
  for (const alert of alerts) {
    if (!known.has(alert.source_id) && !removed.has(alert.source_id)) {
      removed.set(alert.source_id, { id: alert.source_id, name: alert.camera_name, removed: true })
    }
  }
  const byName = (a: CameraChoice, b: CameraChoice) => a.name.localeCompare(b.name)
  return [...current.sort(byName), ...[...removed.values()].sort(byName)]
}
