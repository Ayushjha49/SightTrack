// Plain words for activity-log entries. The server writes short technical lines; these
// turn the known ones into sentences and soften words that mean nothing to most people.

import type { AuditEntry, Subject } from '../../api/types'
import { APP_NAME } from '../../lib/brand'
import { falseAlarmLabel, modelLabel } from '../../lib/matching'
import { scoreNumber } from '../../lib/score'

/** The filters. Each shows the entries with any of its server action names. */
export const LOG_FILTERS: { value: string; label: string; actions?: string[] }[] = [
  { value: 'All', label: 'All' },
  { value: 'Add subject', label: 'Added a person' },
  { value: 'Quick scan', label: 'Quick look' },
  { value: 'Search', label: 'Searched video', actions: ['Search', 'Search with a photo'] },
  { value: 'Discard', label: 'Discarded', actions: ['Discard sighting', 'Discard sighting failed'] },
  { value: 'Alert', label: 'New sighting' },
  { value: 'Confirm', label: 'It’s them' },
  { value: 'Reject', label: 'Someone else' },
  { value: 'Escalate', label: 'Second look' },
  { value: 'Undo answer', label: 'Answer undone' },
  { value: 'Sign in failed', label: 'Failed sign-in' },
]

const ACTIONS: Record<string, string> = {
  'Sign in': 'Signed in',
  'Sign in failed': 'Couldn’t sign in',
  'Sign out': 'Signed out',
  'Add account': 'Added someone who can sign in',
  'Change role': 'Changed what someone can do',
  'Change password': 'Changed a password',
  'Reset password': 'Set a new password',
  'Remove account': 'Removed someone who could sign in',
  'Enable backups': 'Turned on backups',
  'Back up': 'Made a backup',
  'Backup failed': 'A backup didn’t work',
  'Delete backups': 'Deleted all backups',
  'Restore backup': 'Restored a backup',
  'Add subject': 'Added a person',
  'Delete subject': 'Removed a person',
  'Delete subject failed': 'Couldn’t remove a person',
  'Edit subject': 'Changed a person’s details',
  'Record consent': 'Recorded consent',
  'Add photo': 'Added a photo of a person',
  'Remove photo': 'Removed a photo of a person',
  'Remove photo failed': 'Couldn’t remove a photo',
  'Main photo': 'Chose a main photo',
  'Quick scan': 'Quick look',
  Search: 'Searched video',
  'Search with a photo': 'Searched video with a photo',
  'Discard sighting': 'Discarded a sighting',
  'Discard sighting failed': 'Couldn’t discard a sighting',
  Alert: 'New sighting',
  Confirm: 'Answered: it’s them',
  Reject: 'Answered: someone else',
  Escalate: 'Asked for a second look',
  'Undo answer': 'Undid an answer',
  Report: 'Opened a sighting report',
  Settings: 'Changed settings',
  'Add source': 'Added a camera',
  'Remove source': 'Removed a camera',
  'Stop source': 'Stopped a camera',
  'Turn camera on': 'Turned a camera on',
  'Turn camera off': 'Turned a camera off',
  'Keep watching when closed': 'Changed whether a camera keeps watching when the app is closed',
  'Rename source': 'Renamed a camera',
  'Alert hours': 'Changed a camera’s alert hours',
  'Add recording': 'Added a video',
  'Delete recording': 'Deleted a video',
  'Rename recording': 'Renamed a video',
  'Clean-up': 'Deleted old images',
}

/** Whether a log entry shows under a filter. */
export function inFilter(action: string, filter: string): boolean {
  if (filter === 'All') return true
  const chosen = LOG_FILTERS.find((f) => f.value === filter)
  return (chosen?.actions ?? [filter]).includes(action)
}

export function actionWords(action: string): string {
  return ACTIONS[action] ?? action
}

export function whoWords(operator: string): string {
  if (operator === 'system') return `${APP_NAME} (automatic)`
  if (operator === '(no account)') return 'Someone without an account'
  if (operator === '(command line)') return 'The command line on this computer'
  return operator
}

export function personWords(subject: string, subjects: Subject[]): string {
  if (!subject || subject === '—') return ''
  if (subject === '(unsaved photo)' || subject.startsWith('QS-')) return 'Quick look photo'
  const found = subjects.find((s) => s.id === subject)
  return found ? found.name : `Removed person (${subject})`
}

/** A score in a log line as "52%": new lines have it already, older ones say "0.52". */
export function logPercent(text: string): string {
  return text.endsWith('%') ? text : scoreNumber(Number(text), null)
}

/** Last-resort softening for lines not handled below. */
function soften(text: string): string {
  return text
    .replace(/\boperator\b/gi, 'person')
    .replace(/\bappearance\(s\)/gi, 'possible sightings')
    .replace(/\bcandidate\(s\)/gi, 'matching pictures')
    .replace(/\bcandidates?\b/gi, 'possible sighting')
    .replace(/\bsubjects?\b/gi, 'person')
    .replace(/\benrolled\b/gi, 'added')
    .replace(/\bdisarmed\b/gi, 'stopped')
    .replace(/\barmed\b/gi, 'started')
    .replace(/ · /g, ', ')
}

const SETTING_NAMES: Record<string, (value: string) => string> = {
  model: (v) => `Matching engine set to ${modelLabel(v)}`,
  target_fpir: (v) => `Wrong alerts set to about ${falseAlarmLabel(Number(v))}`,
  quality_gate: (v) => `Minimum face quality set to ${Math.round(Number(v) * 100)}%`,
}

export function detailWords(entry: AuditEntry): string {
  const { action, outcome } = entry
  let m: RegExpMatchArray | null
  switch (action) {
    case 'Sign in':
    case 'Sign out':
      return ''
    case 'Sign in failed':
      if (outcome === 'Wrong password') return 'The password was wrong'
      if (outcome.startsWith('No account')) return 'There is no account with the name typed'
      break
    case 'Add account': {
      // "Ben · staff" or "Asha · owner · the first account"
      m = outcome.match(/^(.+) · (owner|staff)( · the first account)?$/)
      if (m) return m[3] ? `${m[1]}, the owner, the first account` : `${m[1]}, as ${m[2]}`
      break
    }
    case 'Change role':
      m = outcome.match(/^(.+) · (owner|staff) → (owner|staff)$/)
      if (m) return `${m[1]} was ${m[2]} and is now ${m[3]}`
      break
    case 'Change password':
    case 'Reset password':
      return entry.operator === outcome ? 'Their own password' : `The password of ${outcome}`
    case 'Enable backups':
      return `Saved in ${outcome}`
    case 'Back up': {
      // "sighttrack-backup-….sightbackup · 123.7 KB · 1 older backup deleted"
      const [file, size, removed] = outcome.split(' · ')
      return [`${file}, ${size}`, removed].filter(Boolean).join('. ')
    }
    case 'Backup failed':
      return outcome
    case 'Delete backups':
      return outcome.replace(/^(\d+) deleted from (.+)$/, (_, n: string, folder: string) =>
        `${n === '1' ? 'One backup' : `${n} backups`} deleted from ${folder}`,
      )
    case 'Restore backup':
      return `${outcome.replace(' · made ', ', made ')}. Everyone had to sign in again`
    case 'Remove account':
      m = outcome.match(/^(.+) · (owner|staff)$/)
      if (m) return `${m[1]}, who was ${m[2]}`
      break
    case 'Confirm':
    case 'Reject':
    case 'Escalate':
      m = outcome.match(/^(\S+) \w+(?: · note: ([\s\S]*))?$/)
      if (m) return m[2] ? `Sighting ${m[1]}. Note: ${m[2]}` : `Sighting ${m[1]}`
      break
    case 'Undo answer': {
      // "ALT-0001 confirmed → to check"
      m = outcome.match(/^(\S+) (\w+) → to check$/)
      const was: Record<string, string> = { confirmed: 'it’s them', rejected: 'someone else' }
      if (m) return `Sighting ${m[1]} was answered “${was[m[2]] ?? m[2]}” and is back in To check`
      break
    }
    case 'Report':
      m = outcome.match(/^(\S+) report opened$/)
      if (m) return `Sighting ${m[1]}, to print or save as PDF`
      break
    case 'Alert':
      m = outcome.match(/^(\S+) raised · (\S+) · ([\d.]+)$/)
      if (m) return `Sighting ${m[1]} on camera ${m[2]}, similarity ${m[3]}`
      break
    case 'Add subject':
      m = outcome.match(/(\d+) photo\(s\).*quality (\d+%)/)
      if (m) return `From ${m[1] === '1' ? 'one photo' : `${m[1]} photos`}, photo quality ${m[2]}`
      break
    case 'Delete subject':
      return 'Removed with all their saved photos'
    case 'Delete subject failed':
      return 'Their saved photos couldn’t be deleted, so they were kept and are still looked for'
    case 'Alert hours': {
      // "CAM-01 · always → Fri, Sat 22:00–06:00"
      m = outcome.match(/^(\S+) · (.+) → (.+)$/)
      if (m) return `Camera ${m[1]}: from ${m[2]} to ${m[3]}`
      break
    }
    case 'Add photo':
      // "Photo 7 added · 3 photos · added although it may be someone else"
      m = outcome.match(/^Photo \d+ added · (\d+) photos( · added although)?/)
      if (m) {
        const total = `They now have ${m[1] === '1' ? 'one photo' : `${m[1]} photos`}`
        return m[2] ? `${total}. Added although the face may be someone else` : total
      }
      break
    case 'Remove photo':
      m = outcome.match(/^Photo \d+ removed · (\d+) photos left$/)
      if (m) return `The photo was deleted. ${m[1] === '1' ? 'One photo is' : `${m[1]} photos are`} left`
      break
    case 'Remove photo failed':
      return 'The photo couldn’t be deleted, so it was kept and nothing changed'
    case 'Main photo':
      return 'This photo is now shown for them around the app'
    case 'Edit subject': {
      // "Changed name, alias, notes": only which details changed, never what they were.
      const names: Record<string, string> = { name: 'name', alias: 'other name', notes: 'notes', tags: 'tags' }
      const fields = outcome.replace(/^Changed /, '').split(', ').map((f) => names[f] ?? f)
      const list = fields.length > 1 ? `${fields.slice(0, -1).join(', ')} and ${fields[fields.length - 1]}` : fields[0]
      return `Changed the ${list}`
    }
    case 'Record consent':
      return 'Consent recorded for someone added before consent was recorded'
    case 'Quick scan':
      if (outcome.includes('discarded')) return 'Stopped looking, photo deleted'
      if (outcome.includes('photo not deleted')) return 'The photo couldn’t be deleted, so it kept looking'
      m = outcome.match(/armed · (.*)$/)
      if (m) return m[1] === 'no live sources' ? 'Started looking, no camera was live' : `Started looking on ${m[1]}`
      break
    case 'Search':
    case 'Search with a photo':
      // Now: "2 appearance(s) · best 52%". Before 24 December 2026 every match was counted on
      // its own and the score was written "0.52": those say "matching pictures".
      m = outcome.match(/^(.*) · (\d+) appearance\(s\) · best (-?[\d.]+%?)$/)
      if (m) return `${m[1]}: ${m[2] === '1' ? 'one possible sighting' : `${m[2]} possible sightings`}, best score ${logPercent(m[3])}`
      m = outcome.match(/^(.*) · (\d+) candidate\(s\) · best (-?[\d.]+%?)$/)
      if (m) return `${m[1]}: ${m[2] === '1' ? 'one matching picture' : `${m[2]} matching pictures`}, best score ${logPercent(m[3])}`
      m = outcome.match(/^(.*) · No match · (\d+) faces · closest (-?[\d.]+%?)$/)
      if (m) return `${m[1]}: no match in ${m[2]} ${m[2] === '1' ? 'face' : 'faces'}, closest score ${logPercent(m[3])}`
      break
    case 'Settings':
      return outcome
        .split(', ')
        .map((pair) => {
          const [key, value] = pair.split('=')
          return SETTING_NAMES[key] ? SETTING_NAMES[key](value) : pair
        })
        .join(', ')
    case 'Clean-up':
      return outcome
        .replace(/^Removed /, 'Deleted ')
        .replace(/\b1 evidence folder\b/, '1 folder of sighting images')
        .replace(/evidence folders/, 'folders of sighting images')
        .replace(/\b1 index cache\b/, '1 file of prepared video')
        .replace(/index caches/, 'files of prepared video')
        .replace(/\b1 quick-scan file\b/, '1 quick look photo')
        .replace(/quick-scan files/, 'quick look photos')
        .replace(/\b1 database copy\b/, '1 old copy of the database')
        .replace(/database copies/, 'old copies of the database')
        .replace(/ · /g, ', ')
    case 'Remove source':
      return `Camera ${outcome}`
    case 'Rename source':
    case 'Rename recording': {
      // "CAM-01 · Back gate → Front door", "REC-0003 · Lobby → Front entrance"
      const renamed = outcome.match(/^(\S+) · (.+) → (.+)$/)
      if (renamed) return `${renamed[2]} is now called ${renamed[3]} (${renamed[1]})`
      break
    }
  }
  // "CAM-01 · Front entrance" and "REC-0003 · empty-corridor"
  m = outcome.match(/^([A-Z]+-[\w-]+) · (.+)$/)
  if (m) return `${m[2]} (${m[1]})`
  return soften(outcome)
}
