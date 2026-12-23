import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

import { media } from '../../api/client'
import type { Source } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { LiveStream } from '../../components/LiveStream'
import { Button, Checkbox, Disclosure, EmptyState, Field, PageTitle, PhotoLabel, TextInput } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { cn } from '../../lib/cn'
import { formatCount, plural } from '../../lib/format'
import { useIsOwner, useStore } from '../../state/context'
import { ActivityFeed } from './ActivityFeed'
import { AddCamera } from './AddCamera'
import { AlertHoursForm } from './AlertHours'
import { hoursWords } from './hours'
import {
  cameraState,
  KEEPS_WATCHING,
  kindWords,
  needsAttention,
  offlineReason,
  offlineSince,
  computerCameraOn,
  ONLY_WHEN_ASKED,
} from './words'

export function CamerasPage() {
  const { state } = useStore()
  const owner = useIsOwner()
  const [params, setParams] = useSearchParams()
  const adding = params.get('add') === '1'
  const wanted = params.get('camera')
  const selected = state.sources.find((s) => s.id === wanted) ?? state.sources[0]

  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value === null) next.delete(key)
      else next.set(key, value)
    }
    setParams(next, { replace: true })
  }

  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="Cameras"
        aside={
          owner && (
            <Button variant="primary" aria-expanded={adding} onClick={() => update({ add: adding ? null : '1' })}>
              {adding ? 'Close' : 'Add a camera'}
            </Button>
          )
        }
      />
      <p className="-mt-2 max-w-[70ch] text-quiet">
        Cameras you add are remembered, and each camera’s settings are under its picture.
      </p>

      {owner && adding && (
        <AddCamera
          onAdded={(source) => update({ add: null, camera: source.id })}
          onClose={() => update({ add: null })}
        />
      )}

      {state.backend === 'ready' && state.sources.length === 0 && !adding && (
        <EmptyState
          title="No cameras yet"
          action={
            owner && (
              <Button variant="primary" onClick={() => update({ add: '1' })}>
                Add a camera
              </Button>
            )
          }
        >
          {owner
            ? 'Connect this computer’s camera or a network camera, or play a recorded video as if it were live.'
            : 'An owner adds the cameras. They will appear here.'}
        </EmptyState>
      )}

      {selected && (
        <div className="flex flex-col gap-2.5">
          <CameraView key={selected.id} source={selected} />
          {state.sources.length > 0 && (
            <div
              role="group"
              aria-label="Choose a camera"
              className="grid grid-cols-[repeat(auto-fit,minmax(min(240px,100%),1fr))] gap-2.5"
            >
              {state.sources.map((source) => (
                <CameraChoice
                  key={source.id}
                  source={source}
                  selected={source.id === selected.id}
                  onPick={() => update({ camera: source.id })}
                />
              ))}
            </div>
          )}
        </div>
      )}

      <ActivityFeed />
    </div>
  )
}

function CameraChoice({ source, selected, onPick }: { source: Source; selected: boolean; onPick: () => void }) {
  const attention = needsAttention(source)
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onPick}
      className={cn(
        'min-h-[84px] min-w-0 cursor-pointer rounded-card border-2 px-[22px] py-3 text-left text-ink',
        attention ? 'bg-attention' : 'bg-card',
        selected ? 'border-ink' : attention ? 'border-attention' : 'border-card',
      )}
    >
      <strong className="block truncate text-[18px] font-semibold">{source.name}</strong>
      <span className={source.status === 'online' && source.kind !== 'replay' ? 'text-good' : 'text-ink'}>
        {cameraState(source)}
      </span>
    </button>
  )
}

/** The chosen camera, large, with its controls. */
function CameraView({ source }: { source: Source }) {
  const { actions } = useStore()
  const owner = useIsOwner()
  const box = useRef<HTMLDivElement>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [choosingHours, setChoosingHours] = useState(false)

  useEffect(() => {
    const sync = () => setFullscreen(document.fullscreenElement === box.current)
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])

  const toggleFullscreen = () => {
    // The browser may refuse (for example inside a frame); the button then does nothing.
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined)
    else void box.current?.requestFullscreen().catch(() => undefined)
  }

  const online = source.status === 'online'
  const replay = source.kind === 'replay'
  const run = (call: () => Promise<unknown>) => void call().catch(() => undefined) // errors are shown as a message

  // This computer's camera already has "Turn off" in the bar at the top of every page.
  const offHere = owner && !computerCameraOn(source)
  const controls = (className: string) => (
    <div className={cn('flex-wrap gap-1.5', className)}>
      {offHere && (
        <Button size="small" variant="white" onClick={() => run(() => actions.sources.stop(source.id))}>
          {replay ? 'Stop' : 'Turn off'}
        </Button>
      )}
      <Button size="small" variant="white" onClick={toggleFullscreen}>
        {fullscreen ? 'Leave full screen' : 'Full screen'}
      </Button>
    </div>
  )

  return (
    <section aria-label={`${source.name} camera`} className="flex flex-col gap-2.5">
      {/* On a phone the name goes above the picture, so nothing covers a face. */}
      <h2 className="text-subheading [overflow-wrap:anywhere] md:hidden">{source.name}</h2>
      <div
        ref={box}
        className={cn(
          'relative flex flex-col overflow-hidden bg-switcher',
          fullscreen
            ? 'h-screen w-screen bg-ink'
            : online
              ? 'h-[260px] rounded-card sm:h-[380px] md:h-[500px]'
              : 'min-h-[260px] rounded-card sm:min-h-[380px] md:min-h-[500px]', // grows to fit the message
        )}
      >
        {online && (
          <LiveStream
            src={media.stream(source.id)}
            alt={`Live view of ${source.name}`}
            className="h-full w-full object-contain"
          />
        )}
        {!online && (
          <div className="flex flex-1 flex-col items-center justify-center gap-3.5 px-6 pt-16 pb-8 text-center">
            {source.status === 'connecting' ? (
              <strong className="text-subheading font-medium" role="status">
                Connecting…
              </strong>
            ) : source.status === 'off' ? (
              <>
                <strong className="text-subheading font-medium">Off</strong>
                <span className="max-w-[60ch] text-quiet">{source.error || 'It isn’t watching now.'}</span>
                {owner && (
                  <Button variant="primary" onClick={() => run(() => actions.sources.reconnect(source.id))}>
                    Turn on
                  </Button>
                )}
              </>
            ) : source.status === 'ended' ? (
              <>
                <strong className="text-subheading font-medium">Finished playing the video</strong>
                <span className="text-quiet">
                  {facesWords(source.faces_seen)} seen. Any sightings are on the Sightings page.
                </span>
                <Button variant="primary" onClick={() => run(() => actions.sources.reconnect(source.id))}>
                  Play again
                </Button>
              </>
            ) : (
              <>
                <strong className="text-subheading font-medium">No picture</strong>
                {offlineSince(source) && <span className="font-semibold">{offlineSince(source)}</span>}
                <span className="max-w-[60ch] text-quiet [overflow-wrap:anywhere]">{offlineReason(source)}</span>
                {(owner || source.status !== 'stopped') && (
                  <Button variant="primary" onClick={() => run(() => actions.sources.reconnect(source.id))}>
                    {replay ? 'Play again' : 'Reconnect'}
                  </Button>
                )}
              </>
            )}
          </div>
        )}
        <PhotoLabel className={cn('text-large', !fullscreen && 'max-md:hidden')}>{source.name}</PhotoLabel>
        {online && controls(cn('absolute right-3.5 bottom-3.5', fullscreen ? 'flex' : 'hidden md:flex'))}
      </div>
      {online && !fullscreen && controls('flex md:hidden')}

      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1">
        <p className="min-w-0 text-quiet">
          {kindWords(source)}
          {online && source.resolution ? `, ${source.resolution}` : ''}
          {online && source.fps ? `, ${source.fps} ${source.fps === 1 ? 'picture' : 'pictures'} a second` : ''}
          {`, ${facesWords(source.faces_seen)} seen so far`}
        </p>
      </div>

      <div className="rounded-card bg-card px-[26px] py-2 max-md:px-4">
        <Disclosure summary="Camera settings" className="min-w-0">
          <div className="flex flex-col gap-4 pb-3">
            <p>
              <span className="font-semibold">Alert hours:</span> {hoursWords(source.alert_hours)}
              {source.alert_hours && (
                <span className="text-quiet">. Outside them the camera still watches and saves sightings quietly.</span>
              )}
            </p>
            {!replay &&
              (owner ? (
                <Checkbox
                  checked={source.keep_watching}
                  onChange={(keep) => run(() => actions.sources.keepWatching(source.id, keep))}
                  label={`Keep watching when ${APP_NAME} is closed`}
                  hint={source.keep_watching ? KEEPS_WATCHING : ONLY_WHEN_ASKED}
                />
              ) : (
                <p className="text-quiet">{source.keep_watching ? KEEPS_WATCHING : ONLY_WHEN_ASKED}</p>
              ))}
            {owner && (
              <div className="flex flex-wrap gap-2">
                <Button size="small" onClick={() => setRenaming(true)} aria-expanded={renaming}>
                  Rename
                </Button>
                <Button size="small" onClick={() => setChoosingHours(true)} aria-expanded={choosingHours}>
                  Alert hours
                </Button>
                <Button
                  size="small"
                  aria-pressed={source.mirror}
                  onClick={() => run(() => actions.sources.orient(source.id, !source.mirror, source.rotate180))}
                >
                  Flip
                </Button>
                <Button
                  size="small"
                  aria-pressed={source.rotate180}
                  onClick={() => run(() => actions.sources.orient(source.id, source.mirror, !source.rotate180))}
                >
                  Turn upside down
                </Button>
                <Button size="small" variant="quietText" onClick={() => setRemoving(true)}>
                  Remove this camera
                </Button>
              </div>
            )}
            {renaming && <RenameCamera source={source} onDone={() => setRenaming(false)} />}
            {choosingHours && <AlertHoursForm source={source} onDone={() => setChoosingHours(false)} />}
          </div>
        </Disclosure>
      </div>

      <ConfirmDialog
        open={removing}
        title={`Remove ${source.name}?`}
        confirmLabel="Remove"
        onCancel={() => setRemoving(false)}
        onConfirm={() => {
          setRemoving(false)
          run(() => actions.sources.remove(source.id))
        }}
      >
        The app stops looking through this camera, and it won’t come back when the app starts again. Sightings it has already made are kept.
      </ConfirmDialog>
    </section>
  )
}

function RenameCamera({ source, onDone }: { source: Source; onDone: () => void }) {
  const { actions } = useStore()
  const [name, setName] = useState(source.name)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    setBusy(true)
    setProblem('')
    try {
      await actions.sources.rename(source.id, name.trim())
      onDone()
    } catch (error) {
      setProblem(`Not saved: ${error instanceof Error ? error.message : String(error)}`)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex max-w-[480px] flex-col gap-3" aria-label={`Rename ${source.name}`}>
      <Field label="Camera name">
        <TextInput value={name} maxLength={60} onChange={(e) => setName(e.target.value)} required autoFocus />
      </Field>
      {!name.trim() && <p className="font-semibold text-attention-ink">The name can’t be empty.</p>}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={!name.trim() || busy}>
          {busy ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onDone} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

const facesWords = (n: number) => `${formatCount(n)} ${plural(n, 'face', 'faces')}`
