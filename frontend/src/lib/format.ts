// Dates, times and numbers in plain words. Times from the server are local, without a zone.

export function formatCount(n: number): string {
  return Math.round(n).toLocaleString('en-GB')
}

export function formatPercent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`
}

function parse(iso: string): Date | null {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? null : date
}

function sameDay(a: Date, b: Date): boolean {
  return a.toDateString() === b.toDateString()
}

export function isToday(iso: string): boolean {
  const date = parse(iso)
  return date !== null && sameDay(date, new Date())
}

/** "9:14 am" */
export function timeOfDay(iso: string): string {
  const date = parse(iso)
  if (!date) return iso
  return date.toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true })
}

/** "Today", "Yesterday", "Monday 21 December" (with the year when it is not this year). */
export function dayLabel(iso: string): string {
  const date = parse(iso)
  if (!date) return iso
  const now = new Date()
  if (sameDay(date, now)) return 'Today'
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (sameDay(date, yesterday)) return 'Yesterday'
  return date.toLocaleDateString('en-GB', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
}

/** "21 Dec" (with the year when it is not this year). */
export function shortDate(iso: string): string {
  const date = parse(iso)
  if (!date) return iso
  const thisYear = date.getFullYear() === new Date().getFullYear()
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(thisYear ? {} : { year: 'numeric' }) })
}

/** "3 January" (with the year when it is not this year). */
export function dayAndMonth(iso: string): string {
  const date = parse(iso)
  if (!date) return iso
  const thisYear = date.getFullYear() === new Date().getFullYear()
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', ...(thisYear ? {} : { year: 'numeric' }) })
}

/** "9:14 am" today, otherwise "21 Dec, 9:14 am". */
export function whenLabel(iso: string): string {
  return isToday(iso) ? timeOfDay(iso) : `${shortDate(iso)}, ${timeOfDay(iso)}`
}

/** "Today, 9:14 am", "Yesterday, 9:14 am", "21 Dec, 9:14 am". */
export function seenLabel(iso: string): string {
  const day = dayLabel(iso)
  return day === 'Today' || day === 'Yesterday' ? `${day}, ${timeOfDay(iso)}` : `${shortDate(iso)}, ${timeOfDay(iso)}`
}

/** "Monday 21 December 2026, 9:14:05 am" for detail views. */
export function fullDateTime(iso: string | null | undefined): string {
  if (!iso) return 'Never'
  const date = parse(iso)
  if (!date) return iso
  return `${date.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}, ${date.toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true })}`
}

/** "12 seconds", "under a second", "2 minutes 5 seconds", "1 hour 5 minutes". */
export function durationWords(seconds: number): string {
  const s = Math.round(seconds)
  if (s < 1) return 'under a second'
  if (s < 60) return `${s} second${s === 1 ? '' : 's'}`
  const m = Math.floor(s / 60)
  if (m >= 60) {
    const h = Math.floor(m / 60)
    const over = m % 60 ? ` ${m % 60} minute${m % 60 === 1 ? '' : 's'}` : ''
    return `${h} hour${h === 1 ? '' : 's'}${over}`
  }
  const rest = s % 60
  const minutes = `${m} minute${m === 1 ? '' : 's'}`
  return rest ? `${minutes} ${rest} second${rest === 1 ? '' : 's'}` : minutes
}

/** A point in a video as "2 min 14 s" or "45 s". */
export function videoTimeWords(seconds: number): string {
  const s = Math.floor(seconds)
  const m = Math.floor(s / 60)
  return m ? `${m} min ${String(s % 60).padStart(2, '0')} s` : `${s} s`
}

const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten']

/** A count at the start of a sentence: "Three", or "12" past ten. */
export function countWord(n: number): string {
  return WORDS[n] ?? formatCount(n)
}

/** "1 person" / "3 people" style plurals. */
export function plural(n: number, one: string, many: string): string {
  return n === 1 ? one : many
}
