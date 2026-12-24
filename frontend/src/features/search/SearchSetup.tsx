import { useRef, useState, type FormEvent } from 'react'

import { media } from '../../api/client'
import type { Recording } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { Button, Field, Select, Switcher, TextInput } from '../../components/ui'
import { durationWords } from '../../lib/format'
import { useIsOwner, useStore } from '../../state/context'
import { SearchPhoto } from './SearchPhoto'
import type { usePhotoSearch } from './usePhotoSearch'
import { QUICK_LOOK_NAME } from './names'

export type Who = 'saved' | 'photo'
const WHO_OPTIONS: { value: Who; label: string }[] = [
  { value: 'saved', label: 'A saved person' },
  { value: 'photo', label: 'Use a photo' },
]

/** Who to look for and in which videos, with adding, renaming and deleting a video. */
export function SearchSetup({
  running,
  who,
  onWho,
  photoSearch,
  onStarted,
}: {
  running: boolean
  who: Who
  onWho: (who: Who) => void
  /** Kept by the page, so closing this doesn't delete the photo. */
  photoSearch: ReturnType<typeof usePhotoSearch>
  onStarted: () => void
}) {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const { templateId, recordings } = state.search
  const quickId = state.quickScan.id
  const fileInput = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)
  const [deleting, setDeleting] = useState<Recording | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  const subject = state.subjects.find((s) => s.id === templateId)
  const photo =
    templateId && templateId === quickId
      ? { face: media.quickScanFace(quickId), whole: media.quickScanPhoto(quickId) }
      : subject
        ? { face: media.subjectFace(subject), whole: media.subjectPhoto(subject) }
        : null

  const upload = async (file: File | undefined) => {
    if (fileInput.current) fileInput.current.value = ''
    if (!file) return
    setUploading(true)
    try {
      const recording = await actions.uploadRecording(file, file.name.replace(/\.[^.]+$/, ''), '')
      actions.search.toggleRecording(recording.id)
    } catch {
      // the store shows the reason
    } finally {
      setUploading(false)
    }
  }

  const start = async () => {
    setStarting(true)
    try {
      await actions.search.start()
      onStarted()
    } catch {
      // the store shows the reason
    } finally {
      setStarting(false)
    }
  }

  const blocked = !templateId
    ? who === 'photo'
      ? photoSearch.search && photoSearch.search.face === null
        ? 'Choose the face to look for.'
        : 'Give a photo of the person.'
      : 'Choose who to look for.'
    : recordings.length === 0
      ? 'Choose at least one video.'
      : ''

  return (
    <section
      id="search-setup"
      aria-label="What to look for"
      className="grid min-w-0 gap-x-10 gap-y-[22px] rounded-card bg-card p-4 md:p-[26px] lg:grid-cols-2"
    >
      {state.recordings.length === 0 && (
        <div className="flex flex-col items-start gap-3 rounded-photo bg-selected p-4 lg:col-span-2">
          <p className="text-large font-semibold">No videos yet</p>
          <p className="text-quiet">
            {owner ? 'Add a video from a camera to search it.' : 'An owner adds the videos to search.'}
          </p>
          {owner && (
            <Button variant="primary" disabled={uploading} onClick={() => fileInput.current?.click()}>
              {uploading ? 'Adding the video…' : 'Add a video'}
            </Button>
          )}
        </div>
      )}

      <div className="flex min-w-0 flex-col gap-3">
        <h2 className="text-[20px] font-semibold">Who are you looking for?</h2>
        <Switcher
          label="Who are you looking for?"
          options={WHO_OPTIONS}
          value={who}
          wide
          onChange={(next) => {
            onWho(next)
            if (next === 'saved') photoSearch.drop()
            else if (templateId && !templateId.startsWith('PS-')) actions.search.selectTemplate('')
          }}
        />
        {who === 'saved' ? (
          <>
            <div className="flex items-center gap-3.5">
              <span className="relative h-[88px] w-[72px] flex-none overflow-hidden rounded-field bg-second">
                {photo && <Photo src={photo.face} instead={photo.whole} alt="" />}
              </span>
              <label className="min-w-0 flex-1">
                <span className="sr-only">Person</span>
                <Select value={templateId && !templateId.startsWith('PS-') ? templateId : ''} onChange={(e) => actions.search.selectTemplate(e.target.value)}>
                  <option value="" disabled>
                    Choose a person
                  </option>
                  {quickId && <option value={quickId}>{QUICK_LOOK_NAME}</option>}
                  {state.subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              </label>
            </div>
            {state.subjects.length === 0 && !quickId && (
              <p className="text-quiet">Nobody saved yet. Use a photo instead, or add a person.</p>
            )}
          </>
        ) : (
          <SearchPhoto photoSearch={photoSearch} />
        )}
      </div>

      <fieldset className="min-w-0">
        <legend className="mb-2 text-[20px] font-semibold">In which videos?</legend>
        <ul className="flex flex-col">
          {state.recordings.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-2">
              <label className="flex min-h-[48px] min-w-0 flex-1 cursor-pointer items-center gap-3 text-large has-[:disabled]:cursor-not-allowed">
                <input
                  type="checkbox"
                  className="h-[22px] w-[22px] flex-none cursor-pointer disabled:cursor-not-allowed"
                  disabled={!r.available}
                  checked={recordings.includes(r.id)}
                  onChange={() => actions.search.toggleRecording(r.id)}
                />
                <span className="min-w-0">
                  <span className="block truncate">{r.name}</span>
                  <span className={r.available ? 'block text-body text-quiet' : 'block text-body font-semibold text-attention-ink'}>
                    {r.available ? `${durationWords(r.duration_s)}${r.camera ? `, ${r.camera}` : ''}` : 'File missing'}
                  </span>
                </span>
              </label>
              {owner && renaming !== r.id && (
                <span className="flex flex-none">
                  <Button variant="quietText" onClick={() => setRenaming(r.id)} aria-label={`Rename ${r.name}`}>
                    Rename
                  </Button>
                  <Button variant="quietText" onClick={() => setDeleting(r)} aria-label={`Delete ${r.name}`}>
                    Delete
                  </Button>
                </span>
              )}
              {owner && renaming === r.id && <RenameVideo recording={r} onDone={() => setRenaming(null)} />}
            </li>
          ))}
        </ul>
        {owner && (
          <>
            <input
              ref={fileInput}
              type="file"
              accept="video/*"
              className="hidden"
              tabIndex={-1}
              aria-hidden="true"
              onChange={(e) => void upload(e.target.files?.[0])}
            />
            {state.recordings.length > 0 && (
              <Button variant="text" disabled={uploading} onClick={() => fileInput.current?.click()} className="mt-1">
                {uploading ? 'Adding the video…' : 'Add a video'}
              </Button>
            )}
          </>
        )}
      </fieldset>

      <div className="flex flex-col items-start gap-2 max-md:items-stretch lg:col-span-2">
        <Button variant="primary" disabled={Boolean(blocked) || running || starting} onClick={() => void start()} className="md:min-w-[200px]">
          {running || starting ? 'Searching…' : 'Search'}
        </Button>
        {blocked && <p className="text-quiet">{blocked}</p>}
      </div>

      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting?.name ?? 'this video'}?`}
        confirmLabel="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          const id = deleting?.id
          setDeleting(null)
          if (id) void actions.deleteRecording(id).catch(() => undefined)
        }}
      >
        The uploaded video and everything found in it for searches are deleted. If it is playing as a camera, it stops.
      </ConfirmDialog>
    </section>
  )
}

/** A new name for a video. Only the name shown changes, never the file. */
function RenameVideo({ recording, onDone }: { recording: Recording; onDone: () => void }) {
  const { actions } = useStore()
  const [name, setName] = useState(recording.name)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const empty = !name.trim()

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (empty) return
    setBusy(true)
    setProblem('')
    try {
      await actions.renameRecording(recording.id, name.trim())
      onDone()
    } catch (error) {
      setProblem(`Not saved: ${error instanceof Error ? error.message : String(error)}`)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex basis-full flex-col gap-3 pt-1 pb-3" aria-label={`Rename ${recording.name}`}>
      <Field label="Video name">
        <TextInput value={name} maxLength={60} onChange={(e) => setName(e.target.value)} required autoFocus />
      </Field>
      <p className="text-quiet">Only the name shown changes. The video file stays as it is.</p>
      {empty && <p className="font-semibold text-attention-ink">The name can’t be empty.</p>}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="small" disabled={empty || busy}>
          {busy ? 'Saving…' : 'Save'}
        </Button>
        <Button size="small" onClick={onDone} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
