import { type RefObject, useRef, useState } from 'react'

import type { Alert } from '../../api/types'
import { ScoreBlock } from '../../components/Score'
import { Button } from '../../components/ui'
import { durationWords, seenLabel } from '../../lib/format'
import { useStore } from '../../state/context'
import type { Answer } from '../../state/review'
import { isPending } from '../../state/selectors'
import { AnswerButtons } from './AnswerButtons'
import { answeredBy, deletionWarning } from './words'

const SAVED_WORDS: Record<'confirmed' | 'rejected', string> = { confirmed: 'it’s them', rejected: 'someone else' }

/**
 * The question and the answers, then the score, so the faces are compared before the number
 * is read. An answer saves straight away; "Undo" right after, or
 * "Change answer" later, puts the sighting back in To check while its photos still exist.
 */
export function SightingReview({
  alert,
  note,
  title,
  message,
  heading,
}: {
  alert: Alert
  note: string
  /** The question, or who it was once answered. */
  title: string
  /** One plain line about the page itself, such as why the large picture closed. */
  message: string
  heading: RefObject<HTMLHeadingElement | null>
}) {
  const { actions } = useStore()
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
  const save = (status: Answer) => run(() => actions.decideAlert(alert, status, note), false)
  const undo = () => run(() => actions.undoAnswer(alert), true)
  const justSaved = mine !== null && mine.revision === alert.revision

  const warning = deletionWarning(alert)
  let answers
  if (alert.status === 'unanswered') {
    answers = (
      <p role="status">
        <strong className="block font-semibold">Not answered.</strong>
        <span className="block text-quiet">Nobody answered in time, so its pictures were deleted and it can’t be answered any more.</span>
      </p>
    )
  } else if (!pending) {
    const answer = alert.status as 'confirmed' | 'rejected'
    answers = (
      <div ref={messageRef} tabIndex={-1} role="status" className="flex flex-none flex-col gap-3 outline-none">
        <p>
          <strong className="block font-semibold">
            {justSaved ? `Saved: ${SAVED_WORDS[answer]}.` : `Answered: ${SAVED_WORDS[answer]}.`}
          </strong>
          <span className="block text-quiet">{answeredBy(alert)}</span>
        </p>
        {alert.photos_deleted ? (
          <p className="text-quiet">Its photos have been deleted, so this answer can’t be changed any more.</p>
        ) : (
          <Button size="small" disabled={busy} onClick={() => void undo()} className="self-start">
            {busy ? 'Saving…' : justSaved ? 'Undo' : 'Change answer'}
          </Button>
        )}
      </div>
    )
  } else {
    answers = (
      <div className="flex flex-col gap-3">
        {justSaved && mine?.undone && (
          <p ref={messageRef} tabIndex={-1} role="status" className="font-semibold outline-none">
            Back in To check. Answer it again when you’re ready.
          </p>
        )}
        <AnswerButtons busy={busy} notSure={alert.status === 'unverified'} onAnswer={(answer) => void save(answer)} />
      </div>
    )
  }

  return (
    <>
      <div className="flex-none">
        <h2 ref={heading} tabIndex={-1} className="text-question [overflow-wrap:anywhere] outline-none">
          {title}
        </h2>
        {message && (
          <p role="status" className="mt-1.5 text-label">
            {message}
          </p>
        )}
        {alert.status === 'escalated' && <p className="mt-1.5 text-label text-quiet">Marked “Not sure”. Anyone can still answer it.</p>}
        {warning && <p className="mt-1.5 text-label font-semibold text-attention-ink">{warning}.</p>}
      </div>
      {answers}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex-none border-t border-rule pt-3.5">
        <ScoreBlock score={alert.similarity} />
        <p className="mt-3 text-label text-quiet">
          <strong className="block font-semibold text-ink [overflow-wrap:anywhere]">{alert.camera_name}</strong>
          {seenLabel(alert.raised_at)}, seen for {durationWords(alert.in_view_s)}
        </p>
      </div>
    </>
  )
}
