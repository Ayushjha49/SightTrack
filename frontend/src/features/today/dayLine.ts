// Where sightings sit on the line of a day. The line runs from 6 am to 10 pm; if any sighting
// today falls outside those hours, every line shows the whole day, so they stay comparable.

import type { Alert } from '../../api/types'

export interface DayScale {
  start: number // hours after midnight
  end: number
  labels: { at: number; text: string }[] // at: 0 to 1 along the line
}

const DAYTIME: DayScale = {
  start: 6,
  end: 22,
  labels: ['6 am', '10 am', '2 pm', '6 pm', '10 pm'].map((text, i) => ({ at: i / 4, text })),
}

const WHOLE_DAY: DayScale = {
  start: 0,
  end: 24,
  labels: ['Midnight', '6 am', 'Noon', '6 pm', 'Midnight'].map((text, i) => ({ at: i / 4, text })),
}

/** Hours after midnight, with minutes and seconds as a fraction. */
export function hourOf(iso: string): number {
  const date = new Date(iso)
  return date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600
}

/** The scale for all of today's lines. */
export function dayScale(alerts: Alert[]): DayScale {
  const outside = alerts.some((a) => {
    const hour = hourOf(a.raised_at)
    return hour < DAYTIME.start || hour > DAYTIME.end
  })
  return outside ? WHOLE_DAY : DAYTIME
}

/** Where along the line (0 to 1) a sighting sits. */
export function placeOnLine(alert: Alert, scale: DayScale): number {
  const at = (hourOf(alert.raised_at) - scale.start) / (scale.end - scale.start)
  return Math.min(1, Math.max(0, at))
}
