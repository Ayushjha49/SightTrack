// Words for a camera's alert hours (see the server's watch/hours.py for the rule).

import type { AlertHours } from '../../api/types'

// 0 = Monday … 6 = Sunday, as the server counts them.
export const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const WEEKDAYS = [0, 1, 2, 3, 4]

/** "10 pm", "6:30 am" */
export function clockWords(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number)
  const hour = h % 12 === 0 ? 12 : h % 12
  return `${hour}${m ? `:${String(m).padStart(2, '0')}` : ''} ${h < 12 ? 'am' : 'pm'}`
}

function dayWords(days: number[]): string {
  if (days.length === 7) return 'Every day'
  if (days.length === 5 && WEEKDAYS.every((d) => days.includes(d))) return 'Monday to Friday'
  if (days.length === 2 && days.includes(5) && days.includes(6)) return 'Saturday and Sunday'
  const names = days.map((d) => DAYS[d].slice(0, 3))
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : DAYS[days[0]]
}

/** "Always", "Monday to Friday, 8 am to 6 pm" or "Friday, 10 pm to 6 am the next morning". */
export function hoursWords(hours: AlertHours | null): string {
  if (!hours) return 'Always'
  const overnight = hours.end < hours.start ? ' the next morning' : ''
  return `${dayWords(hours.days)}, ${clockWords(hours.start)} to ${clockWords(hours.end)}${overnight}`
}

export const QUIET_EXPLAINED =
  'Outside these hours the camera keeps watching and sightings are still saved in To check. Only the sound, the notification and the “New sighting” bar stay quiet.'
