import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'

import type { Alert } from '../../api/types'
import { ScoreBlock } from '../../components/Score'
import { Button, Card, Note } from '../../components/ui'
import { cn } from '../../lib/cn'
import { durationWords, formatCount, seenLabel } from '../../lib/format'
import { useIsPhone } from '../../lib/useIsPhone'
import { useStillPointer } from '../../lib/useStillPointer'
import { useStore } from '../../state/context'
import { reviewQueue, type Answer, type LastAnswer } from '../../state/review'
import { isPending, newSightings, subjectById } from '../../state/selectors'
import { computerCameraOn } from '../cameras/words'
import { AnswerButtons, KeyHint } from '../sightings/AnswerButtons'
import { DiscardSighting } from '../sightings/Discard'
import { ReportLink } from '../sightings/ReportLink'
import { SightingDetails } from '../sightings/SightingDetails'
import { answeredBy, deletionWarning, sightingName } from '../sightings/words'
import { DeskFaces, DeskScene } from './DeskPictures'
import { EnlargedPictures, type Enlarged } from './EnlargedPictures'
import { picturesOf } from './pictures'
import { ReviewQueue } from './ReviewQueue'
import { useReviewKeys } from './useReviewKeys'

const ANSWER_WORDS: Record<Answer, string> = { confirmed: 'It’s them', rejected: 'Someone else', escalated: 'Not sure' }

/** Presses this soon after another sighting opens are ignored: they were meant for the one before. */
const SETTLE_MS = 400

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** What a picture was opened from, so it can close with a reason when that changes. */
interface OpenPicture {
  which: Enlarged
  id: string
  revision: number
  named: boolean
}

/**
 * Compare the faces, see the whole scene, answer, and the next one opens. The sighting on screen
 * changes only by an answer, by choosing another, or if it is discarded.
 */
export function ReviewDesk({ greeting }: { greeting: string }) {
  const { state, actions } = useStore()
  const { review } = state
  const isPhone = useIsPhone()
  const queue = useMemo(() => reviewQueue(state.alerts, review), [state.alerts, review])
  const shown = state.alerts.find((a) => a.id === review.shownId)
  const shownId = shown?.id ?? null
  const nameOf = (alert: Alert) => sightingName(alert, subjectById(state, alert.subject_id))

  const [saving, setSaving] = useState<Answer | 'undo' | null>(null)
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null)
  const [spoken, setSpoken] = useState('')
  const top = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const openedAt = useRef(0)
  const holdPointer = useStillPointer()

  // Coming back to Today after the open sighting was answered on another page: go on.
  useEffect(() => {
    if (shown && !isPending(shown)) actions.review.next()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when Today opens
  }, [])
  useLayoutEffect(() => {
    openedAt.current = performance.now()
  }, [shownId])
  useEffect(() => {
    if (shownId) actions.sawSighting(shownId)
  }, [shownId, actions])

  // New sightings: marked in the queue and read out. The open one stays.
  const fresh = newSightings(state).filter((a) => a.id !== shownId)
  const freshIds = fresh.map((a) => a.id).join(' ')
  useEffect(() => {
    if (freshIds) actions.review.shownAsNew(freshIds.split(' '))
  }, [freshIds, actions])
  const unread = fresh.filter((a) => !review.shownAsNew.includes(a.id))
  const news = unread.length === 0 ? '' : unread.length === 1 ? `New sighting to check: ${nameOf(unread[0])}.` : `${unread.length} new sightings to check.`
  useEffect(() => {
    if (news) setSpoken(news)
  }, [news])

  const { message } = review
  useEffect(() => {
    if (message) setSpoken(message)
  }, [message])

  /** After the open sighting changes by an answer: focus its question, at the top of the desk. */
  const goToQuestion = () => {
    holdPointer()
    requestAnimationFrame(() => {
      heading.current?.focus({ preventScroll: true })
      const at = top.current?.getBoundingClientRect().top ?? 0
      if (at < 0 || at > window.innerHeight / 2) top.current?.scrollIntoView({ block: 'start' })
    })
  }

  const answer = async (choice: Answer) => {
    if (saving || !shown || !isPending(shown) || performance.now() - openedAt.current < SETTLE_MS) return
    const name = capital(nameOf(shown))
    setSaving(choice)
    setProblem(null)
    try {
      await actions.review.answer(shown, choice, name)
      setSpoken(
        choice !== 'escalated'
          ? `Saved. ${name}: ${ANSWER_WORDS[choice]}.`
          : shown.status === 'escalated'
            ? `${name}: moved to the end.`
            : `Saved. ${name}: Not sure. Still waiting.`,
      )
      goToQuestion()
    } catch (error) {
      setProblem({ id: shown.id, text: error instanceof Error ? error.message : String(error) })
      // The buttons were off while saving, so the focus was lost: put it back.
      requestAnimationFrame(() => {
        if (document.activeElement === document.body) document.querySelector<HTMLElement>(`[data-answer="${choice}"]`)?.focus()
      })
    } finally {
      setSaving(null)
    }
  }

  const undo = async () => {
    if (saving || !review.last || review.last.answer === 'escalated' || !canUndo(review.last, state.alerts)) return
    const { name } = review.last
    setSaving('undo')
    setProblem(null)
    if (await actions.review.undo()) {
      setSpoken(`Undone. ${name} is back to check.`)
      goToQuestion()
    }
    setSaving(null)
  }

  /** Put a sighting answered by someone else back in To check. */
  const changeAnswer = async (alert: Alert) => {
    setSaving('undo')
    setProblem(null)
    try {
      await actions.undoAnswer(alert)
      goToQuestion()
    } catch (error) {
      setProblem({ id: alert.id, text: error instanceof Error ? error.message : String(error) })
    } finally {
      setSaving(null)
    }
  }

  const open = (id: string) => {
    actions.review.open(id)
    setProblem(null)
    goToQuestion()
  }
  const next = () => {
    actions.review.next()
    goToQuestion()
  }

  useReviewKeys(
    (choice) => void answer(choice),
    () => void undo(),
  )

  // The large picture. If its sighting is answered, discarded or loses its person, it closes and says why.
  const [picture, setPicture] = useState<OpenPicture | null>(null)
  const openedFrom = useRef<HTMLElement | null>(null)
  const now = picture && state.alerts.find((a) => a.id === picture.id)
  const named = now ? subjectById(state, now.subject_id) !== undefined : false
  const stale = picture && (!now ? 'discarded' : now.revision !== picture.revision ? 'answered' : named !== picture.named ? 'person' : null)
  const { say } = actions.review
  useEffect(() => {
    if (!stale) return
    const why = {
      discarded: 'That sighting was discarded, so its large picture was closed.',
      answered: 'Someone else changed this sighting, so its large picture was closed.',
      person: 'The person’s details changed, so the large picture was closed.',
    }[stale]
    setPicture(null)
    say(why)
    requestAnimationFrame(() => heading.current?.focus({ preventScroll: true }))
  }, [stale, say])
  const enlarge = (which: Enlarged) => (from: HTMLButtonElement) => {
    if (!shown) return
    openedFrom.current = from
    setPicture({ which, id: shown.id, revision: shown.revision, named: subjectById(state, shown.subject_id) !== undefined })
  }
  const closePicture = () => {
    setPicture(null)
    requestAnimationFrame(() => openedFrom.current?.focus({ preventScroll: true }))
  }

  // A long question together with the Undo line: slightly shorter faces, so the menu at the
  // bottom of a phone stays clear of the camera and time.
  const [lines, setLines] = useState(1)
  const measure = useCallback((element: HTMLHeadingElement | null) => {
    heading.current = element
    if (!element) return
    const observer = new ResizeObserver(() => setLines(Math.round(element.clientHeight / parseFloat(getComputedStyle(element).lineHeight))))
    observer.observe(element)
    return () => {
      observer.disconnect()
      heading.current = null
    }
  }, [])

  const count = queue.length
  const newCount = fresh.length
  const cameraBars = state.sources.filter(computerCameraOn).length
  const subject = shown && subjectById(state, shown.subject_id)
  const [noCrop, setNoCrop] = useState<string | null>(null) // a crop that isn't there
  const pictures = shown && picturesOf(shown, subject, isPhone, noCrop)
  const wall = 'rounded-card bg-ink p-2 md:p-3.5'

  return (
    <>
      <div ref={top} className="flex min-h-[34px] scroll-mt-3 flex-wrap items-center justify-between gap-x-6 gap-y-2 md:-mb-1 md:min-h-11 md:flex-nowrap">
        <div className="flex flex-none items-baseline gap-x-3">
          <h1 className="text-greeting">{greeting}</h1>
          <p className="text-large text-quiet">
            {count === 0 ? 'Nothing left to check' : `${formatCount(count)} to check`}
            {newCount > 0 && <span className="font-semibold text-attention-ink"> · {formatCount(newCount)} new</span>}
          </p>
        </div>
        {review.last && <LastAnswerLine last={review.last} alerts={state.alerts} busy={saving !== null} onUndo={() => void undo()} />}
      </div>
      {review.last?.problem && (
        <Note tone="soft" live>
          {review.last.problem}
        </Note>
      )}
      <p role="status" className="sr-only">
        {spoken}
      </p>

      {!shown || !pictures ? (
        <NothingOpen heading={measure} waiting={count} message={review.message} people={state.subjects.length > 0} onLookAgain={() => {
          actions.review.lookAgain()
          goToQuestion()
        }}>
          {count > 0 && <ReviewQueue queue={queue} shownId={null} isNew={new Set()} busy={saving !== null} onOpen={open} />}
        </NothingOpen>
      ) : (
        <>
          <section
            aria-label="Sighting to check"
            // The desk fills the window under the title. "Camera on" bars take their part of it.
            style={{ '--above': `${152 + (cameraBars ? 8 + 78 * cameraBars : 0)}px` } as CSSProperties}
            className={cn(
              'grid min-w-0 gap-2.5 md:grid-cols-[minmax(0,1fr)_284px] md:grid-rows-[auto_560px] md:gap-2',
              'lg:h-[clamp(460px,calc(100dvh-var(--above)),900px)] lg:grid-cols-[204px_minmax(0,1fr)_290px] lg:grid-rows-[minmax(0,1fr)] xl:grid-cols-[232px_minmax(0,1fr)_330px]',
            )}
          >
            {!isPhone && <ReviewQueue queue={queue} shownId={shownId} isNew={new Set(fresh.map((a) => a.id))} busy={saving !== null} onOpen={open} />}
            {isPhone ? (
              <div className={wall}>
                <DeskFaces pictures={pictures} short={lines > 2 && review.last !== null} onNoCrop={setNoCrop} onEnlarge={enlarge('faces')} />
              </div>
            ) : (
              <div className={cn(wall, 'min-h-0 min-w-0')}>
                <div className="@container-[size] grid h-full grid-rows-[minmax(0,1fr)_auto] gap-3">
                  <DeskFaces pictures={pictures} short={false} onNoCrop={setNoCrop} onEnlarge={enlarge('faces')} />
                  <DeskScene picture={pictures.scene} onEnlarge={enlarge('scene')} />
                </div>
              </div>
            )}
            <div className="flex min-h-0 min-w-0 flex-col gap-3 rounded-card bg-card px-4 py-3.5 md:overflow-y-auto md:px-[22px] md:py-[18px]">
              <Question
                heading={measure}
                alert={shown}
                name={nameOf(shown)}
                message={review.message}
                problem={problem?.id === shown.id ? problem.text : ''}
                saving={saving}
                more={count > 0}
                onAnswer={(choice) => void answer(choice)}
                onChange={() => void changeAnswer(shown)}
                onNext={next}
              />
            </div>
            {isPhone && (
              <>
                <div className={wall}>
                  <DeskScene picture={pictures.scene} onEnlarge={enlarge('scene')} />
                </div>
                <ReviewQueue queue={queue} shownId={shownId} isNew={new Set(fresh.map((a) => a.id))} busy={saving !== null} onOpen={open} />
              </>
            )}
          </section>
          <Card className="flex flex-wrap items-start gap-x-7 gap-y-1 py-3.5 max-md:px-4" label="More about this sighting">
            <SightingDetails
              key={shown.id}
              alert={shown}
              note={review.notes[shown.id] ?? ''}
              onNote={(note) => actions.review.note(shown.id, note)}
              picture={false}
              className="open:w-full"
            />
            <ReportLink alert={shown} short />
            <DiscardSighting alert={shown} onDone={goToQuestion} />
          </Card>
          <EnlargedPictures
            open={picture && !stale ? picture.which : null}
            title={picture?.which === 'scene' ? 'Full camera picture' : `Is this ${nameOf(shown)}?`}
            pictures={pictures}
            onNoCrop={setNoCrop}
            onClose={closePicture}
          />
        </>
      )}
    </>
  )
}

/** Undo is offered while the sighting exists; the server has the last word, and says why not. */
const canUndo = (last: LastAnswer, alerts: Alert[]) => last.answer !== 'escalated' && alerts.some((a) => a.id === last.alert.id)

/** "Mira Okafor: It's them. Undo", until the next answer. */
function LastAnswerLine({ last, alerts, busy, onUndo }: { last: LastAnswer; alerts: Alert[]; busy: boolean; onUndo: () => void }) {
  const gone = !alerts.some((a) => a.id === last.alert.id)
  let after = ''
  if (gone) after = ' It has since been discarded.'
  else if (last.answer === 'escalated') {
    after = last.saved ? ' Still waiting.' : last.note ? ' Moved to the end. Your note isn’t saved yet.' : ' Moved to the end.'
  }
  return (
    <div className="flex min-h-11 min-w-0 items-center justify-between gap-x-3.5 max-md:w-full max-md:rounded-photo max-md:bg-card max-md:px-3.5">
      <p className="flex min-w-0 flex-wrap">
        <strong className="max-w-full min-w-0 truncate font-semibold">{last.name}:</strong>
        <span className="ml-1">
          {ANSWER_WORDS[last.answer]}.{after}
        </span>
      </p>
      {canUndo(last, alerts) && (
        <button
          type="button"
          disabled={busy}
          aria-keyshortcuts="U"
          aria-label={`Undo: ${last.name}, ${ANSWER_WORDS[last.answer]}`}
          onClick={onUndo}
          className="inline-flex min-h-11 flex-none cursor-pointer items-center gap-2 font-semibold underline disabled:cursor-not-allowed disabled:text-quiet"
        >
          Undo
          <KeyHint className="max-lg:hidden">U</KeyHint>
        </button>
      )}
    </div>
  )
}

const headingClass = 'line-clamp-3 flex-none text-question [overflow-wrap:anywhere] outline-none focus-visible:underline focus-visible:decoration-2 focus-visible:underline-offset-4'

function Question({
  heading,
  alert,
  name,
  message,
  problem,
  saving,
  more,
  onAnswer,
  onChange,
  onNext,
}: {
  heading: (element: HTMLHeadingElement | null) => void
  alert: Alert
  name: string
  message: string
  problem: string
  saving: Answer | 'undo' | null
  more: boolean
  onAnswer: (answer: Answer) => void
  onChange: () => void
  onNext: () => void
}) {
  // While an answer is being saved, the page may already know it: nothing changes until it is done.
  const asking = isPending(alert) || (saving !== null && saving !== 'undo')
  const warning = deletionWarning(alert)
  const answered = alert.status === 'confirmed' || alert.status === 'rejected'
  return (
    <>
      <div className="flex-none">
        <h2 ref={heading} tabIndex={-1} className={headingClass}>
          {asking ? `Is this ${name}?` : capital(name)}
        </h2>
        {message && <p className="mt-1.5 text-label">{message}</p>}
        {asking && alert.status === 'escalated' && <p className="mt-1.5 text-label text-quiet">Marked “Not sure”. Anyone can still answer it.</p>}
        {asking && warning && <p className="mt-1.5 text-label font-semibold text-attention-ink">{warning}.</p>}
      </div>
      {asking ? (
        <AnswerButtons layout="desk" busy={saving !== null} onAnswer={onAnswer} />
      ) : (
        <div className="flex flex-none flex-col gap-2">
          <div className="mb-1">
            <p className="font-semibold">{answered ? `Answered: ${alert.status === 'confirmed' ? 'it’s them' : 'someone else'}.` : 'Not answered.'}</p>
            <p className="text-quiet">
              {answered ? answeredBy(alert) : 'Nobody answered in time, so its pictures were deleted and it can’t be answered any more.'}
            </p>
          </div>
          <Button variant="primary" onClick={onNext}>
            {more ? 'Check the next one' : 'Done'}
          </Button>
          {answered && !alert.photos_deleted && (
            <Button disabled={saving !== null} onClick={onChange}>
              {saving === 'undo' ? 'Saving…' : 'Change answer'}
            </Button>
          )}
        </div>
      )}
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

/** Nothing is open: all answered, or only ones someone wasn't sure about are left. */
function NothingOpen({
  heading,
  waiting,
  message,
  people,
  onLookAgain,
  children,
}: {
  heading: (element: HTMLHeadingElement | null) => void
  waiting: number
  message: string
  people: boolean
  onLookAgain: () => void
  children: ReactNode
}) {
  return (
    <>
      <section className="flex flex-col items-center gap-2 rounded-card bg-card px-[26px] py-14 text-center">
        <h2 ref={heading} tabIndex={-1} className="text-question outline-none">
          {waiting ? 'You’ve been through them all' : 'Nothing left to check'}
        </h2>
        {message && <p className="text-large">{message}</p>}
        <p className="max-w-[56ch] text-large text-quiet">
          {waiting
            ? `${waiting === 1 ? 'One sighting you weren’t sure about is' : `${formatCount(waiting)} sightings you weren’t sure about are`} still waiting. Anyone can answer ${waiting === 1 ? 'it' : 'them'} later.`
            : people
              ? 'When a camera sees someone like the people you’ve added, they appear here.'
              : 'Nobody is added now, so the cameras aren’t looking for anyone.'}
        </p>
        {waiting > 0 && (
          <Button onClick={onLookAgain} className="mt-3">
            Look again
          </Button>
        )}
      </section>
      {children}
    </>
  )
}
