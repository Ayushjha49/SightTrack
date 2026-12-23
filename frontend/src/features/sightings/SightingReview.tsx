import { useRef, useState } from 'react'

import type { Alert } from '../../api/types'
import { ScoreBlock } from '../../components/Score'
import { Button } from '../../components/ui'
import { cn } from '../../lib/cn'
import { useStore } from '../../state/context'
import { isPending, subjectById } from '../../state/selectors'
import { answeredBy, deletionWarning, sightingName, sightingSentence } from './words'

type Answer = 'confirmed' | 'rejected'

const SAVED_WORDS: Record<Answer, string> = { confirmed: 'it’s them', rejected: 'someone else' }

/**
 * The question and the answers. "It's them" and "Someone else" look the same on purpose, so
 * nothing leans towards a match. An answer saves straight away; "Undo" right after, or
 * "Change answer" later, puts the sighting back in To check while its photos still exist.
 */
export function SightingReview({
  alert,
  note,
  layout,
  titleSize = 'heading',
}: {
  alert: Alert
  note: string
  /** column: buttons stacked under the text; row: text on the left, buttons on the right. */
  layout: 'column' | 'row'
  titleSize?: 'heading' | 'subheading' | 'phone'
}) {
  const { state, actions } = useStore()
  const subject = subjectById(state, alert.subject_id)
  const name = sightingName(alert, subject)
  const pending = isPending(alert)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  // The revision this view just saved or undid: its message shows only while nobody has changed it since.
  const [mine, setMine] = useState<{ revision: number; undone: boolean } | null>(null)
  const messageRef = useRef<HTMLDivElement>(null)

  const run = async (change: () => Promise<Alert>, undone: boolean) => {
    setBusy(true)
    setProblem('')
    try {
      const saved = await change()
      setMine({ revision: saved.revision, undone })
      // Keyboard and screen reader users land on the message, next to "Undo".
      requestAnimationFrame(() => messageRef.current?.focus())
    } catch (error) {
      setMine(null)
      setProblem(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }
  const save = (status: Answer | 'escalated') => run(() => actions.decideAlert(alert, status, note), false)
  const undo = () => run(() => actions.undoAnswer(alert), true)
  const justSaved = mine !== null && mine.revision === alert.revision

  const title = pending ? `Is this ${name}?` : name.charAt(0).toUpperCase() + name.slice(1)
  const titleClass = {
    heading: 'text-[28px] leading-[1.1] font-medium tracking-[-0.025em] lg:text-heading',
    subheading: 'text-[30px] leading-[1.15] font-medium tracking-[-0.02em]',
    phone: 'text-[36px] leading-[1.08] font-medium tracking-[-0.03em]',
  }[titleSize]

  const warning = deletionWarning(alert)
  let answers
  if (alert.status === 'unanswered') {
    answers = (
      <p role="status" className="text-large">
        <strong className="block font-semibold">Not answered.</strong>
        <span className="block text-quiet">Nobody answered in time, so its pictures were deleted and it can’t be answered any more.</span>
      </p>
    )
  } else if (!pending) {
    const answer = alert.status as Answer
    answers = (
      <div ref={messageRef} tabIndex={-1} role="status" className="flex flex-col gap-3 outline-none">
        <p className="text-large">
          <strong className="block font-semibold">
            {justSaved ? `Saved: ${SAVED_WORDS[answer]}.` : `Answered: ${SAVED_WORDS[answer]}.`}
          </strong>
          <span className="block text-quiet">{answeredBy(alert)}</span>
        </p>
        {alert.photos_deleted ? (
          <p className="text-quiet">Its photos have been deleted, so this answer can’t be changed any more.</p>
        ) : (
          <div className={cn('flex gap-2', layout === 'column' ? 'flex-col' : 'flex-wrap')}>
            <Button disabled={busy} onClick={() => void undo()}>
              {busy ? 'Saving…' : justSaved ? 'Undo' : 'Change answer'}
            </Button>
          </div>
        )}
      </div>
    )
  } else {
    answers = (
      <div className="flex flex-col gap-3">
        {justSaved && mine?.undone && (
          <p ref={messageRef} tabIndex={-1} role="status" className="text-large font-semibold outline-none">
            Back in To check. Answer it again when you’re ready.
          </p>
        )}
        <div className={cn('flex gap-2', layout === 'column' ? 'flex-col' : 'flex-wrap items-center')}>
          <Button disabled={busy} onClick={() => void save('confirmed')} className={layout === 'row' ? 'px-[26px]' : undefined}>
            It’s them
          </Button>
          <Button disabled={busy} onClick={() => void save('rejected')} className={layout === 'row' ? 'px-[22px]' : undefined}>
            Someone else
          </Button>
          {alert.status === 'unverified' && (
            <Button variant="quietText" disabled={busy} onClick={() => void save('escalated')}>
              Not sure
            </Button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div
      className={cn(
        'flex min-w-0 gap-6',
        layout === 'column' ? 'h-full flex-col justify-between' : 'flex-wrap items-center justify-between gap-x-7 gap-y-[18px]',
      )}
    >
      <div className={cn('min-w-0', layout === 'row' && 'flex-[1_1_260px]')}>
        <h2 className={cn('[overflow-wrap:anywhere] [text-wrap:balance]', titleClass)}>{title}</h2>
        <ScoreBlock score={alert.similarity} className="mt-4" />
        <p className="mt-3 text-large text-quiet">{sightingSentence(alert)}</p>
        {alert.status === 'escalated' && (
          <p className="mt-2 font-semibold text-attention-ink">Needs a second look. Anyone can still answer it.</p>
        )}
        {warning && <p className="mt-2 font-semibold text-attention-ink">{warning}.</p>}
      </div>
      <div className={cn('flex flex-col gap-2', layout === 'row' && 'flex-[0_1_auto]')}>
        {answers}
        {problem && (
          <p role="alert" className="font-semibold text-attention-ink">
            {problem}
          </p>
        )}
      </div>
    </div>
  )
}
