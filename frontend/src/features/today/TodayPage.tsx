import { useMemo } from 'react'

import { media } from '../../api/client'
import type { Source } from '../../api/types'
import { LiveStream } from '../../components/LiveStream'
import { Button, ButtonLink, EmptyState, Note } from '../../components/ui'
import { isToday } from '../../lib/format'
import { useNow } from '../../lib/useNow'
import { useIsOwner, useStore } from '../../state/context'
import { cameraState, offlineReason, offlineSince } from '../cameras/words'
import { useBackupStatus } from '../settings/useBackupStatus'
import { ReviewDesk } from './ReviewDesk'
import { SeenToday } from './SeenToday'

function greeting(now: Date): string {
  const hour = now.getHours()
  if (hour < 12) return 'This morning'
  if (hour < 18) return 'This afternoon'
  return 'This evening'
}

export function TodayPage() {
  const { state } = useStore()
  const owner = useIsOwner()
  const now = useNow()
  const today = useMemo(() => state.alerts.filter((a) => isToday(a.raised_at)), [state.alerts])
  const loading = state.backend === 'loading'
  const nobodyYet = state.subjects.length === 0 && state.alerts.length === 0

  return (
    <>
      {owner && <BackupWarning />}

      {loading || nobodyYet ? (
        <>
          <h1 className="text-greeting">{greeting(now)}</h1>
          {loading ? <p className="text-large text-quiet">Loading…</p> : <NobodyYet owner={owner} />}
        </>
      ) : (
        <>
          <ReviewDesk greeting={greeting(now)} />
          <SeenToday today={today} />
        </>
      )}

      {!loading && <Cameras />}
    </>
  )
}

function NobodyYet({ owner }: { owner: boolean }) {
  return (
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
