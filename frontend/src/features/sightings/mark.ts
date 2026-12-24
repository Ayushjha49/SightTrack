import type { Alert } from '../../api/types'
import { isPending } from '../../state/selectors'

/** An orange diamond while a sighting needs an answer, a neutral dot once it has one, and a ring if nobody answered in time. */
export function markClass(alert: Pick<Alert, 'status'>, size: 'small' | 'large' = 'large'): string {
  const box = size === 'small' ? 'h-2.5 w-2.5' : 'h-3.5 w-3.5'
  if (isPending(alert as Alert)) return `${box} rotate-45 border-2 border-ink bg-attention`
  return alert.status === 'unanswered' ? `${box} rounded-full border-2 border-quiet` : `${box} rounded-full bg-quiet`
}
