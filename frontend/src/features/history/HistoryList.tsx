import { useState } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { useScoreNumber } from '../../components/useScore'
import { Button, Note } from '../../components/ui'
import { cn } from '../../lib/cn'
import { countWord, dayLabel, formatCount, timeOfDay } from '../../lib/format'
import { useKeepInSight } from '../../lib/useKeepInSight'
import { useStore } from '../../state/context'
import { isPending, subjectById } from '../../state/selectors'
import { type Filters, narrowed, PAGE_SIZE } from '../sightings/filters'
import { markClass } from '../sightings/mark'
import { DISCARD_QUESTION, DISCARD_WORDS, discardResultWords, QUIET_LABEL, shortDeletionWarning, sightingName, statusWords } from '../sightings/words'

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** Group sightings (already newest first) under "Today", "Yesterday", or the date. */
function byDay(alerts: Alert[]): [string, Alert[]][] {
  const groups = new Map<string, Alert[]>()
  for (const alert of alerts) {
    const day = dayLabel(alert.raised_at)
    groups.set(day, [...(groups.get(day) ?? []), alert])
  }
  return [...groups.entries()]
}

export function HistoryList({
  list,
  openId,
  query,
  filters,
  onClear,
}: {
  list: Alert[]
  openId?: string
  query: string
  filters: Filters
  onClear: () => void
}) {
  const score = useScoreNumber()
  const { state, actions } = useStore()
  const [limit, setLimit] = useState(PAGE_SIZE)
  const shown = list.slice(0, limit)
  const more = list.length - shown.length
  const scroller = useKeepInSight<HTMLDivElement>(openId)
  // Owners can choose several sightings and discard them at once.
  const owner = state.role === 'owner'
  const [selecting, setSelecting] = useState(false)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<{ text: string; problem: boolean } | null>(null)
  const picked = list.filter((a) => chosen.has(a.id)).map((a) => a.id) // never one that has left the list
  const toggle = (id: string, on: boolean) => {
    const next = new Set(chosen)
    if (on) next.add(id)
    else next.delete(id)
    setChosen(next)
  }
  const stopSelecting = () => {
    setSelecting(false)
    setChosen(new Set())
  }
  const discard = async () => {
    setBusy(true)
    try {
      const result = await actions.discardAlerts(picked)
      setOutcome({ text: discardResultWords(result), problem: result.kept.length > 0 })
      setChosen(new Set(result.kept)) // what's left chosen is what couldn't be discarded
      if (!result.kept.length) setSelecting(false)
    } catch (error) {
      setOutcome({ text: error instanceof Error ? error.message : String(error), problem: true })
    } finally {
      setBusy(false)
      setAsking(false)
    }
  }
  const nameOf = (alert: Alert) => capital(sightingName(alert, subjectById(state, alert.subject_id)))
  return (
    <section
      aria-label="Sightings list"
      // Beside the open sighting it takes that one's height and scrolls by itself.
      className="flex min-h-0 min-w-0 flex-col rounded-card bg-card p-2.5 md:contain-size md:max-lg:row-span-2"
    >
      {list.length === 0 &&
        (narrowed(filters) ? (
          <div className="m-3 flex flex-col items-start gap-3">
            <p className="text-large">No sightings match these choices.</p>
            <Button size="small" onClick={onClear}>
              Clear
            </Button>
          </div>
        ) : (
          <p className="m-3 text-large text-quiet">
            {filters.show === 'to-check' ? 'Nothing left to check.' : 'Nothing to show here.'}
          </p>
        ))}
      {list.length > 0 && (
        <div className={cn('flex flex-none flex-wrap items-center justify-between gap-x-3 px-2', owner && 'min-h-[44px]')}>
          {/* The number found is beside the title; here only what that doesn't say. */}
          <p className="text-label text-quiet" aria-live="polite">
            {selecting
              ? picked.length
                ? `${countWord(picked.length)} chosen`
                : 'Choose sightings to discard'
              : more > 0 && `${formatCount(shown.length)} of ${formatCount(list.length)}`}
          </p>
          {owner &&
            (selecting ? (
              <span className="flex flex-wrap gap-2 py-1">
                <Button size="small" variant="primary" disabled={!picked.length || busy} onClick={() => setAsking(true)}>
                  Discard
                </Button>
                <Button size="small" variant="quietText" onClick={stopSelecting}>
                  Cancel
                </Button>
              </span>
            ) : (
              <Button
                size="small"
                variant="text"
                onClick={() => {
                  setOutcome(null)
                  setSelecting(true)
                }}
              >
                Select
              </Button>
            ))}
        </div>
      )}
      {outcome && (
        <Note tone={outcome.problem ? 'soft' : 'plain'} live className="mx-2 my-1.5 flex-none">
          {outcome.text}
        </Note>
      )}
      {/* The padding leaves room for the focus ring, which the scrolling box would cut off. */}
      <div ref={scroller} className="@container -mx-1.5 min-h-0 px-1.5 md:overflow-y-auto md:pb-1.5">
        {byDay(shown).map(([day, alerts]) => (
          <div key={day}>
            <h2 className="mx-2 mt-1.5 mb-0.5 text-small font-semibold text-quiet">{day}</h2>
            <ul>
              {alerts.map((alert) => {
                const on = alert.id === openId
                const rowClass = cn(
                  'flex min-h-[54px] items-center gap-3 rounded-photo border-2 px-2 py-1',
                  (selecting ? chosen.has(alert.id) : on) ? 'border-ink bg-selected' : 'border-transparent hover:bg-selected',
                )
                const row = <Row alert={alert} name={nameOf(alert)} score={score(alert.similarity)} />
                return (
                  <li key={alert.id}>
                    {selecting ? (
                      <label className={cn(rowClass, 'cursor-pointer')}>
                        <input
                          type="checkbox"
                          checked={chosen.has(alert.id)}
                          onChange={(e) => toggle(alert.id, e.target.checked)}
                          aria-label={`${nameOf(alert)}, ${day}, ${timeOfDay(alert.raised_at)}, ${alert.camera_name}, ${score(alert.similarity)} similar`}
                          className="h-6 w-6 flex-none cursor-pointer"
                        />
                        {row}
                      </label>
                    ) : (
                      <Link to={`/history/${alert.id}${query}`} aria-current={on ? 'true' : undefined} className={rowClass}>
                        {row}
                      </Link>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        ))}
        {more > 0 && (
          <Button size="small" className="mx-2 my-3" onClick={() => setLimit(limit + PAGE_SIZE)}>
            Show more ({formatCount(more)} left)
          </Button>
        )}
      </div>
      <ConfirmDialog
        open={asking}
        title={picked.length === 1 ? DISCARD_QUESTION : `Discard these ${formatCount(picked.length)} sightings?`}
        confirmLabel={busy ? 'Discarding…' : 'Discard'}
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void discard()}
      >
        {picked.length === 1 ? DISCARD_WORDS : 'Their pictures are deleted for good.'}
      </ConfirmDialog>
    </section>
  )
}

/** Who, where and when, then the answer and the score: beside them, or under them in a narrow list. */
function Row({ alert, name, score }: { alert: Alert; name: string; score: string }) {
  const pending = isPending(alert)
  const warning = shortDeletionWarning(alert)
  return (
    <>
      <span className="relative h-[45px] w-9 flex-none overflow-hidden rounded-chip bg-second">
        <Photo src={alert.photos_deleted ? null : media.alertFace(alert.id, alert.updated_at)} alt="" />
      </span>
      <span className="grid min-w-0 flex-1 items-center gap-x-3 text-small leading-[1.35] text-quiet @min-[310px]:grid-cols-[minmax(0,1fr)_auto]">
        <span className="min-w-0">
          <strong title={name} className="block truncate text-body leading-tight font-semibold text-ink">
            {name}
          </strong>
          <span className="flex">
            <span className="truncate">{alert.camera_name}</span>
            <span className="flex-none whitespace-pre"> · {timeOfDay(alert.raised_at)}</span>
          </span>
          {warning && <span className="block font-semibold text-attention-ink">{warning}</span>}
          {alert.quiet && <span className="block">{QUIET_LABEL}</span>}
        </span>
        <span className="flex flex-wrap gap-x-2.5 @min-[310px]:flex-col @min-[310px]:items-end">
          <span className={cn('flex items-center gap-2 font-semibold', pending ? 'text-attention-ink' : 'text-ink')}>
            <span aria-hidden="true" className={cn('flex-none', markClass(alert, 'small'))} />
            {statusWords(alert)}
          </span>
          <span>{score} similar</span>
        </span>
      </span>
    </>
  )
}
