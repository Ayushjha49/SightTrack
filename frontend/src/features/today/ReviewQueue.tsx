import { useEffect, useRef } from 'react'

import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { Photo } from '../../components/Photo'
import { useScoreNumber } from '../../components/useScore'
import { cn } from '../../lib/cn'
import { isToday, shortDate, timeOfDay, whenLabel } from '../../lib/format'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { deletionWarning, shortDeletionWarning, sightingName } from '../sightings/words'

/** What is waiting: a column beside the desk, or a row on smaller screens. It scrolls by itself. */
export function ReviewQueue({
  queue,
  shownId,
  isNew,
  busy,
  onOpen,
}: {
  queue: Alert[]
  shownId: string | null
  isNew: Set<string>
  busy: boolean
  onOpen: (id: string) => void
}) {
  const { state } = useStore()
  const score = useScoreNumber()
  const list = useRef<HTMLUListElement>(null)

  // Keep the open one in sight, moving only the list and never the page.
  useEffect(() => {
    const box = list.current
    const row = box?.querySelector<HTMLElement>('[aria-current]')
    if (!box || !row) return
    const [b, r] = [box.getBoundingClientRect(), row.getBoundingClientRect()]
    if (r.top < b.top) box.scrollTop -= b.top - r.top
    else if (r.bottom > b.bottom) box.scrollTop += r.bottom - b.bottom
    if (r.left < b.left) box.scrollLeft -= b.left - r.left
    else if (r.right > b.right) box.scrollLeft += r.right - b.right
  }, [shownId])

  return (
    <section aria-labelledby="to-check" className="flex min-h-0 min-w-0 flex-col rounded-card bg-card p-2.5 md:max-lg:col-span-2">
      <h2 id="to-check" className="mx-2 mt-0.5 mb-1.5 flex-none text-label font-semibold text-quiet">
        To check
      </h2>
      {/* The padding leaves room for the focus ring, which the scrolling box would cut off. */}
      <ul ref={list} className="-m-1.5 flex min-h-0 gap-0.5 p-1.5 max-lg:overflow-x-auto lg:flex-col lg:overflow-y-auto">
        {queue.map((alert) => {
          const name = sightingName(alert, subjectById(state, alert.subject_id))
          const on = alert.id === shownId
          const fresh = isNew.has(alert.id) && !on
          const warning = deletionWarning(alert)
          const unsure = alert.status === 'escalated'
          const label = [
            `Open the sighting of ${name}, ${whenLabel(alert.raised_at)}, ${score(alert.similarity)} similar`,
            fresh && 'New',
            unsure && 'Marked “Not sure”',
            warning,
          ]
          return (
            <li key={alert.id} className="flex-none max-lg:w-[212px]">
              <button
                type="button"
                disabled={busy}
                aria-current={on ? 'true' : undefined}
                aria-label={label.filter(Boolean).join('. ')}
                onClick={() => onOpen(alert.id)}
                className={cn(
                  'flex w-full cursor-pointer items-center gap-3 rounded-photo border-2 p-[7px] text-left disabled:cursor-default',
                  on ? 'border-ink bg-selected' : 'border-transparent hover:bg-selected',
                )}
              >
                <span className="relative h-16 w-12 flex-none overflow-hidden rounded-chip">
                  <Photo src={alert.photos_deleted ? null : media.alertFace(alert.id, alert.updated_at)} alt="" whole />
                </span>
                <span className="min-w-0 flex-1">
                  <strong className="line-clamp-2 leading-tight font-semibold [overflow-wrap:anywhere]">
                    {name.charAt(0).toUpperCase() + name.slice(1)}
                  </strong>
                  <span className="block text-small text-quiet">
                    {isToday(alert.raised_at) ? timeOfDay(alert.raised_at) : shortDate(alert.raised_at)}
                    {unsure && ' · Not sure'}
                    {fresh && <span className="ml-1.5 rounded-[7px] bg-attention-soft px-1.5 py-px font-semibold text-ink">New</span>}
                  </span>
                  {warning && <span className="block text-small font-semibold text-attention-ink">{shortDeletionWarning(alert)}</span>}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
