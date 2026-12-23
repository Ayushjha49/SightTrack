import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert, Source } from '../../api/types'
import { LiveStream } from '../../components/LiveStream'
import { Photo } from '../../components/Photo'
import { ScoreBlock } from '../../components/Score'
import { useScoreNumber } from '../../components/useScore'
import { Button, ButtonLink, Card, EmptyState, Note } from '../../components/ui'
import { formatCount, isToday, shortDate, timeOfDay, whenLabel } from '../../lib/format'
import { useIsPhone } from '../../lib/useIsPhone'
import { useNow } from '../../lib/useNow'
import { useIsOwner, useStore } from '../../state/context'
import { useBackupStatus } from '../settings/useBackupStatus'
import { isPending, subjectById } from '../../state/selectors'
import { cameraState, offlineReason, offlineSince } from '../cameras/words'
import { SightingDetails } from '../sightings/SightingDetails'
import { SightingPhotos } from '../sightings/SightingPhotos'
import { SightingReview } from '../sightings/SightingReview'
import { deletionWarning, sightingName, sightingSentence, statusWords } from '../sightings/words'
import { SeenToday } from './SeenToday'

function greeting(now: Date): string {
  const hour = now.getHours()
  if (hour < 12) return 'This morning'
  if (hour < 18) return 'This afternoon'
  return 'This evening'
}

/** The line beside the greeting: "2 to check" or "Nothing left to check". */
function summary(toCheck: number): string {
  return toCheck === 0 ? 'Nothing left to check' : `${formatCount(toCheck)} to check`
}

export function TodayPage() {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const isPhone = useIsPhone()
  const now = useNow()

  // Unanswered sightings from any day, so none is hidden by the date; and today's.
  const pending = useMemo(() => state.alerts.filter(isPending), [state.alerts])
  const today = useMemo(() => state.alerts.filter((a) => isToday(a.raised_at)), [state.alerts])

  // The sighting in the big card stays put once shown: new ones never replace it.
  const [picked, setPicked] = useState<string | null>(null)
  const shown = state.alerts.find((a) => a.id === picked)
  // None shown yet, or the one shown was discarded: show the newest waiting.
  if (!shown && pending[0] && picked !== pending[0].id) setPicked(pending[0].id)
  const waiting = pending.filter((a) => a.id !== shown?.id)

  const [notes, setNotes] = useState<Record<string, string>>({})
  const shownId = shown?.id
  useEffect(() => {
    if (shownId) actions.sawSighting(shownId)
  }, [shownId, actions])

  const loading = state.backend === 'loading'

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-2">
        <h1 className="text-title-phone md:text-title">{greeting(now)}</h1>
        {!loading && <p className="mb-0.5 text-large text-quiet md:text-[18px]">{summary(pending.length)}</p>}
      </div>

      {owner && <BackupWarning />}

      {loading ? (
        <p className="text-large text-quiet">Loading…</p>
      ) : state.subjects.length === 0 && state.alerts.length === 0 ? (
        <EmptyState
          title="Nobody added yet"
          action={
            owner && (
              <ButtonLink to="/add" variant="primary">
                Add a person
              </ButtonLink>
            )
          }
        >
          {owner
            ? 'Add the people you want the cameras to look for. When a camera sees someone like them, they appear here for you to check.'
            : 'An owner adds the people the cameras look for. When a camera sees someone like them, they appear here for you to check.'}
        </EmptyState>
      ) : (
        <>
          {shown &&
            (isPhone ? (
              <PhoneToCheck alert={shown} />
            ) : (
              <>
                <section
                  aria-label="Sighting to check"
                  className="grid min-h-[540px] min-w-0 grid-cols-[2fr_1.05fr] gap-2 rounded-card bg-card p-3"
                >
                  <SightingPhotos alert={shown} />
                  <div className="flex min-w-0 flex-col gap-4 py-[18px] pr-3.5 pb-2.5 pl-4 lg:pl-[22px]">
                    <div className="min-h-0 flex-1">
                      <SightingReview key={shown.id} alert={shown} note={notes[shown.id] ?? ''} layout="column" />
                    </div>
                    {!isPending(shown) && waiting[0] && (
                      <Button variant="primary" onClick={() => setPicked(waiting[0].id)}>
                        Check the next one
                      </Button>
                    )}
                  </div>
                </section>
                <Card className="py-3" label="More about this sighting">
                  <SightingDetails
                    key={shown.id}
                    alert={shown}
                    note={notes[shown.id] ?? ''}
                    onNote={(note) => setNotes((n) => ({ ...n, [shown.id]: note }))}
                  />
                </Card>
              </>
            ))}
          {waiting.length > 0 && <Waiting alerts={waiting} onOpen={isPhone ? undefined : setPicked} />}
          <SeenToday today={today} />
        </>
      )}

      {!loading && <Cameras />}
    </>
  )
}

/** Name and time of a sighting: "Bina Maharjan", "8:47 am" (or the date on earlier days). */
function useSightingLabel(alert: Alert) {
  const { state } = useStore()
  const name = sightingName(alert, subjectById(state, alert.subject_id))
  const when = isToday(alert.raised_at) ? timeOfDay(alert.raised_at) : shortDate(alert.raised_at)
  return { name: name.charAt(0).toUpperCase() + name.slice(1), when }
}

/** On a phone, the sighting to check opens its own page. Its words sit under the picture. */
function PhoneToCheck({ alert }: { alert: Alert }) {
  const { name, when } = useSightingLabel(alert)
  const warning = deletionWarning(alert)
  const score = useScoreNumber()(alert.similarity)
  return (
    <Link to={`/sightings/${alert.id}`} className="flex flex-col gap-3 rounded-card bg-card p-2 pb-4" aria-label={`${isPending(alert) ? `Is this ${name}?` : name} ${score} similar. ${when}, ${sightingSentence(alert)}. Open to answer`}>
      <span className="relative block aspect-[4/5] overflow-hidden rounded-photo bg-second">
        <Photo src={media.alertFace(alert.id, alert.updated_at)} alt="" />
      </span>
      <span className="px-2">
        <strong className="block text-[26px] leading-tight font-medium tracking-[-0.02em] [overflow-wrap:anywhere]">
          {isPending(alert) ? `Is this ${name}?` : name}
        </strong>
        <ScoreBlock score={alert.similarity} className="mt-3" />
        {/* The time of day too: on a phone nothing else on the card shows it. */}
        <span className="mt-2 block text-large text-quiet">
          {when}, {sightingSentence(alert)}
        </span>
        {warning && <span className="mt-1 block font-semibold text-attention-ink">{warning}.</span>}
        <span className="mt-2 block font-semibold underline">Open to answer</span>
      </span>
    </Link>
  )
}

/** Other sightings waiting to be checked, as small pictures with the name and time below. */
function Waiting({ alerts, onOpen }: { alerts: Alert[]; onOpen?: (id: string) => void }) {
  return (
    <section aria-labelledby="also-waiting" className="flex flex-col gap-3">
      <h2 id="also-waiting" className="text-large font-semibold text-quiet">
        Also to check
      </h2>
      <ul className="grid grid-cols-2 gap-3 md:grid-cols-[repeat(auto-fill,minmax(130px,150px))]">
        {alerts.map((alert) => (
          <li key={alert.id} className="min-w-0">
            <WaitingTile alert={alert} onOpen={onOpen} />
          </li>
        ))}
      </ul>
    </section>
  )
}

function WaitingTile({ alert, onOpen }: { alert: Alert; onOpen?: (id: string) => void }) {
  const { name, when } = useSightingLabel(alert)
  const score = useScoreNumber()(alert.similarity)
  // These are the oldest sightings, so they are the ones whose pictures are deleted first.
  const warning = deletionWarning(alert)
  const body = (
    <>
      <span className="relative block aspect-[4/5] overflow-hidden rounded-photo bg-second">
        <Photo src={media.alertFace(alert.id, alert.updated_at)} alt="" />
      </span>
      <span className="mt-2 block font-semibold [overflow-wrap:anywhere]">{name}</span>
      <span className="block text-quiet">
        {when} · {score}
      </span>
      {warning && <span className="mt-0.5 block font-semibold text-attention-ink">{warning}</span>}
    </>
  )
  const label = `Open the sighting of ${name}, ${whenLabel(alert.raised_at)}, ${score} similar, ${statusWords(alert)}${warning ? `. ${warning}` : ''}`
  return onOpen ? (
    <button type="button" onClick={() => onOpen(alert.id)} aria-label={label} className="block w-full cursor-pointer text-left">
      {body}
    </button>
  ) : (
    <Link to={`/sightings/${alert.id}`} aria-label={label} className="block">
      {body}
    </Link>
  )
}

/** The cameras, a slim row each. A live camera shows a small live picture; one that needs
 * reconnecting is an orange block. A camera that is off is calm: it isn't a fault. */
function Cameras() {
  const { state } = useStore()
  if (state.sources.length === 0) {
    return (
      <EmptyState
        title="No cameras yet"
        action={
          <ButtonLink to="/cameras?add=1" variant="primary">
            Add a camera
          </ButtonLink>
        }
      >
        Connect a camera, or play a recorded video, so the app can start looking for the people you’ve added.
      </EmptyState>
    )
  }
  return (
    <section aria-label="Cameras" className="flex flex-col gap-2.5">
      {state.sources.map((source) => (
        <CameraRow key={source.id} source={source} />
      ))}
    </section>
  )
}

function CameraRow({ source }: { source: Source }) {
  const { actions } = useStore()
  const owner = useIsOwner()
  if (source.status === 'offline') {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card bg-attention px-[26px] py-5 text-ink">
        <div className="min-w-0 flex-[1_1_16rem]">
          <strong className="block text-[20px] font-semibold [overflow-wrap:anywhere]">{source.name} is offline</strong>
          {offlineSince(source) && <span className="block font-semibold">{offlineSince(source)}</span>}
          <span className="line-clamp-2">{offlineReason(source)}</span>
        </div>
        <Button variant="white" size="small" onClick={() => void actions.sources.reconnect(source.id)}>
          Reconnect
        </Button>
      </div>
    )
  }
  let action = null
  if (source.status === 'online') {
    action = (
      <ButtonLink to={`/cameras?camera=${source.id}`} size="small">
        Open
      </ButtonLink>
    )
  } else if (source.status === 'ended') {
    action = (
      <Button size="small" onClick={() => void actions.sources.reconnect(source.id)}>
        Play again
      </Button>
    )
  } else if (source.status === 'off' && owner) {
    action = (
      <Button size="small" onClick={() => void actions.sources.reconnect(source.id)}>
        Turn on
      </Button>
    )
  }
  return (
    <div className="flex items-center gap-4 rounded-card bg-card px-4 py-3 max-md:flex-wrap">
      {source.status === 'online' && (
        <span className="relative h-[54px] w-[96px] flex-none overflow-hidden rounded-chip bg-second">
          <LiveStream src={media.stream(source.id)} alt={`Live picture from ${source.name}`} className="h-full w-full object-cover" />
        </span>
      )}
      <span className="min-w-0 flex-1">
        <strong className="block text-[18px] font-semibold [overflow-wrap:anywhere]">{source.name}</strong>
        <span className="block text-quiet">{cameraState(source)}</span>
      </span>
      {action}
    </div>
  )
}

/** Owners only: the last backup failed, or none has worked for 3 days. */
function BackupWarning() {
  const { status } = useBackupStatus()
  if (!status?.warning) return null
  return (
    <Note
      tone="soft"
      live
      action={
        <ButtonLink to="/settings/backups" variant="white" size="small">
          Open backups
        </ButtonLink>
      }
    >
      <strong className="font-semibold">Backups need a look.</strong>
      <span className="block [overflow-wrap:anywhere]">{status.warning}</span>
    </Note>
  )
}
