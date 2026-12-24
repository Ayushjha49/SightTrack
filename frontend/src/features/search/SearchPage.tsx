// Look for someone in saved videos: choose who and which videos, follow progress, see results.

import { Fragment, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Appearance, Recording, Scan } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { Button, Details, Disclosure, Field, Note, PageTitle, ProgressBar, Select, Switcher, TextInput } from '../../components/ui'
import { countWord, durationWords, formatCount, formatPercent, plural, videoTimeWords } from '../../lib/format'
import { falseAlarmLabel, matchWords } from '../../lib/matching'
import { SCORE_MEANING, scoreTexts } from '../../lib/score'
import { useIsOwner, useStore } from '../../state/context'
import { SearchPhoto } from './SearchPhoto'
import { usePhotoSearch } from './usePhotoSearch'

const QUICK_LOOK_NAME = 'The person in your quick look photo'
const PHOTO_NAME = 'The person in your photo'

type Who = 'saved' | 'photo'
const WHO_OPTIONS: { value: Who; label: string }[] = [
  { value: 'saved', label: 'A saved person' },
  { value: 'photo', label: 'Use a photo' },
]

export function SearchPage() {
  const { state } = useStore()
  const scan = state.search.scanId ? state.scans[state.search.scanId] : undefined
  return (
    <div className="flex flex-col gap-6">
      <PageTitle title="Search video" />
      <div className="flex flex-wrap gap-2.5">
        <SearchSetup running={scan !== undefined && !isFinished(scan)} />
        <section
          aria-label="Results"
          aria-live="polite"
          className="flex min-w-0 flex-[2.4_1_600px] flex-col gap-5 rounded-card bg-card p-[26px] max-md:basis-full"
        >
          {!scan ? <NothingYet /> : !isFinished(scan) ? <Progress scan={scan} /> : <Finished scan={scan} />}
        </section>
      </div>
    </div>
  )
}

const isFinished = (scan: Scan) => scan.status === 'done' || scan.status === 'failed'

function useWhoName() {
  const { state } = useStore()
  return (templateId: string | null) => {
    if (!templateId) return ''
    if (templateId.startsWith('PS-')) return PHOTO_NAME
    if (templateId === state.quickScan.id || templateId.startsWith('QS-')) return QUICK_LOOK_NAME
    return state.subjects.find((s) => s.id === templateId)?.name ?? 'A person who has since been removed'
  }
}

/** Which video a result is in: its recording, so a renamed video shows its new name. */
const keyOf = (x: { video: string; recording_id?: string }) => x.recording_id || x.video

/** "Front entrance and Reception" from the recordings a search covered. */
function useVideoNames() {
  const { state } = useStore()
  // By recording id; a result from before ids were sent has only the file name.
  const one = (key: string) =>
    state.recordings.find((r) => r.id === key || r.name === key || r.name === key.replace(/\.[^.]+$/, ''))?.name ?? key
  const many = (ids: string[]) => {
    const names = ids.map(one)
    return names.length <= 1 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  }
  return { one, many }
}

function SearchSetup({ running }: { running: boolean }) {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const { templateId, recordings } = state.search
  const quickId = state.quickScan.id
  const fileInput = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)
  const [deleting, setDeleting] = useState<Recording | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [who, setWho] = useState<Who>('saved')
  const photoSearch = usePhotoSearch()

  const subject = state.subjects.find((s) => s.id === templateId)
  const photo = templateId && templateId === quickId ? media.quickScanPhoto(quickId) : subject ? media.subjectPhoto(subject) : null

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
    await actions.search.start().catch(() => undefined) // the store shows the reason
    setStarting(false)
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
      aria-label="What to look for"
      className="flex min-w-0 flex-[1_1_320px] flex-col gap-[22px] rounded-card bg-card p-[26px] max-md:basis-full"
    >
      {state.recordings.length === 0 && (
        <div className="flex flex-col items-start gap-3 rounded-photo bg-selected p-4">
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

      <div className="flex flex-col gap-3">
        <h2 className="text-[20px] font-semibold">Who are you looking for?</h2>
        <Switcher
          label="Who are you looking for?"
          options={WHO_OPTIONS}
          value={who}
          wide
          onChange={(next) => {
            setWho(next)
            if (next === 'saved') photoSearch.drop()
            else if (templateId && !templateId.startsWith('PS-')) actions.search.selectTemplate('')
          }}
        />
        {who === 'saved' ? (
          <>
            <div className="flex items-center gap-3.5">
              <span className="relative h-[88px] w-[72px] flex-none overflow-hidden rounded-field bg-second">
                {photo && <Photo src={photo} alt="" />}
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

      <div className="mt-auto flex flex-col gap-2">
        <Button variant="primary" disabled={Boolean(blocked) || running || starting} onClick={() => void start()}>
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

function NothingYet() {
  return (
    <div className="flex flex-col gap-2">
      <h2 className="text-[30px] leading-[1.15] font-medium tracking-[-0.035em]">Results appear here</h2>
      <p className="max-w-[52ch] text-large text-quiet">
        Choose a person and at least one video, then press Search. Every face in the videos is compared with their
        photo.
      </p>
    </div>
  )
}

function Progress({ scan }: { scan: Scan }) {
  const whoName = useWhoName()
  const preparing = scan.status === 'queued' || scan.status === 'indexing'
  return (
    <div className="flex flex-col gap-4" role="status">
      <div>
        <h2 className="text-[30px] leading-[1.15] font-medium tracking-[-0.035em]">Searching…</h2>
        <p className="mt-1.5 text-quiet">
          Looking for {whoName(scan.template_id).replace(/^The person/, 'the person')}
          {scan.current ? `. Now: ${scan.current}` : ''}
        </p>
      </div>
      <ProgressBar value={scan.progress * 100} label="Search progress" />
      <p className="text-large">
        {formatPercent(scan.progress)} done. {formatCount(scan.faces_checked)} {plural(scan.faces_checked, 'face', 'faces')}{' '}
        checked, {formatCount(scan.faces_unclear)} too unclear to use.
      </p>
      {preparing && (
        <p className="text-quiet">The first search of a video takes longest. Searching the same video again is quicker.</p>
      )}
    </div>
  )
}

function Finished({ scan }: { scan: Scan }) {
  const { actions } = useStore()
  const again = (
    <Button variant="text" onClick={actions.search.reset}>
      New search
    </Button>
  )
  if (scan.status === 'failed' || !scan.result) {
    return (
      <div className="flex flex-col gap-4">
        <h2 className="text-[30px] leading-[1.15] font-medium tracking-[-0.035em]">The search stopped</h2>
        <Note tone="block" live>
          {/no such file|not found|missing/i.test(scan.error)
            ? 'A video file is missing, so the search could not finish. Choose other videos, or add the video again.'
            : 'Something went wrong before the search finished.'}
        </Note>
        {scan.error && (
          <Disclosure summary="More details">
            <p className="[overflow-wrap:anywhere] text-quiet">{scan.error}</p>
          </Disclosure>
        )}
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" onClick={() => void actions.search.start().catch(() => undefined)}>
            Try again
          </Button>
          {again}
        </div>
      </div>
    )
  }
  return scan.result.candidates.length > 0 ? <Results key={scan.id} scan={scan} again={again} /> : <NoMatch scan={scan} again={again} />
}

/** "0 s to 10 s", or "4 s" when it starts and ends in the same second. */
function spanWords(a: Appearance): string {
  const from = videoTimeWords(a.start_s)
  const to = videoTimeWords(a.end_s)
  return from === to ? from : `${from} to ${to}`
}

/** The pictures of one possible sighting are opened this many at a time. */
const PICTURE_STEP = 60

function Results({ scan, again }: { scan: Scan; again: ReactNode }) {
  const videos = useVideoNames()
  const result = scan.result!
  const { candidates, appearances } = result
  const byRank = new Map(candidates.map((c) => [c.rank, c]))
  // The closest `limit` at first, best score first; "Show more" adds as many again.
  const step = Math.max(1, result.limit)
  const [showing, setShowing] = useState(step)
  const shown = appearances.slice(0, showing)
  const hidden = appearances.length - shown.length
  // For each opened possible sighting (by its best picture): how many of its pictures show.
  const [open, setOpen] = useState<ReadonlyMap<number, number>>(new Map())
  const videoKeys = [...new Set(appearances.map(keyOf))]
  const severalVideos = videoKeys.length > 1
  const inVideo = (video: string) => (severalVideos ? `, ${videos.one(video)}` : '')
  // The search's own match level: the one this search was decided with.
  const score = (value: number) => scoreTexts(value, result.threshold).score
  const showPictures = (key: number, count: number | null) =>
    setOpen((now) => {
      const next = new Map(now)
      if (count === null) next.delete(key)
      else next.set(key, count)
      return next
    })
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h2 className="text-[30px] leading-[1.15] font-medium tracking-[-0.035em]">
            {countWord(appearances.length)} possible {plural(appearances.length, 'sighting', 'sightings')}
          </h2>
          <p className="mt-1.5 text-quiet">
            {videos.many(videoKeys)}.{hidden > 0 && ` Showing the ${formatCount(shown.length)} closest.`} Check each
            one before you rely on it.
          </p>
        </div>
        {again}
      </div>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-x-2.5 gap-y-4">
        {shown.map((a, i) => {
          const picturesShown = open.get(a.best_rank) ?? 0
          const isOpen = picturesShown > 0
          const allId = `${scan.id}-appearance-${a.best_rank}`
          return (
            <Fragment key={a.best_rank}>
              <li className="flex min-w-0 flex-col gap-2">
                <div className="relative aspect-[4/5] overflow-hidden rounded-card bg-second">
                  <Photo
                    src={media.candidateFace(scan.id, a.best_rank)}
                    alt={`Closest face of possible sighting ${i + 1}, ${spanWords(a)}${severalVideos ? ` in ${videos.one(keyOf(a))}` : ''}`}
                  />
                </div>
                {/* The words go under the picture, so nothing covers the face. */}
                <p className="min-w-0 text-label">
                  <strong className="block font-semibold">{spanWords(a)}</strong>
                  <span className="block [overflow-wrap:anywhere]">
                    {matchWords(a.score, result.threshold)} {score(a.score)}
                    {inVideo(keyOf(a))}
                  </span>
                </p>
                {a.ranks.length > 1 && (
                  <Button
                    variant="text"
                    size="small"
                    className="-ml-1.5 justify-start self-start"
                    aria-expanded={isOpen}
                    aria-controls={allId}
                    onClick={() => showPictures(a.best_rank, isOpen ? null : PICTURE_STEP)}
                  >
                    {isOpen ? 'Hide the pictures' : `Show all ${formatCount(a.ranks.length)} pictures`}
                  </Button>
                )}
              </li>
              {isOpen && (
                <li id={allId} className="col-span-full flex flex-col gap-3 rounded-card bg-selected p-4">
                  <div>
                    <h3 className="font-semibold">
                      All {formatCount(a.ranks.length)} pictures, {spanWords(a)}
                      {inVideo(keyOf(a))}
                    </h3>
                    <p className="text-quiet">In time order. Check each one: someone else could be among them.</p>
                  </div>
                  <ul className="grid grid-cols-[repeat(auto-fill,minmax(112px,1fr))] gap-2.5">
                    {a.ranks.slice(0, picturesShown).map((rank) => {
                      const c = byRank.get(rank)
                      if (!c) return null
                      return (
                        <li key={rank} className="flex min-w-0 flex-col gap-1.5">
                          <div className="relative aspect-[4/5] overflow-hidden rounded-field bg-second">
                            <Photo src={media.candidateFace(scan.id, rank)} alt={`Face found at ${videoTimeWords(c.time_s)}`} />
                          </div>
                          <p className="text-label">
                            <strong className="block font-semibold">{videoTimeWords(c.time_s)}</strong>
                            <span className="block">{score(c.score)}</span>
                          </p>
                        </li>
                      )
                    })}
                  </ul>
                  {picturesShown < a.ranks.length && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <p className="text-quiet">
                        Showing {formatCount(picturesShown)} of {formatCount(a.ranks.length)} pictures.
                      </p>
                      <Button
                        variant="text"
                        size="small"
                        className="-ml-1.5"
                        onClick={() => showPictures(a.best_rank, picturesShown + PICTURE_STEP)}
                      >
                        Show {formatCount(Math.min(PICTURE_STEP, a.ranks.length - picturesShown))} more
                      </Button>
                    </div>
                  )}
                </li>
              )}
            </Fragment>
          )
        })}
      </ul>
      {hidden > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <p className="text-large">
            Showing the {formatCount(shown.length)} closest of {formatCount(appearances.length)} possible sightings.
          </p>
          <Button onClick={() => setShowing((n) => n + step)}>Show more</Button>
        </div>
      )}
      <Disclosure summary="More details">
        <div className="flex flex-col gap-6">
          {[...new Set(shown.map(keyOf))].map((key) => (
            <Timeline key={key} name={videos.one(key)} appearances={shown} video={key} />
          ))}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left">
              <thead className="text-quiet">
                <tr>
                  <th className="py-2 pr-4 font-normal">Possible sighting</th>
                  <th className="py-2 pr-4 font-normal">Time in video</th>
                  <th className="py-2 pr-4 font-normal">Similarity</th>
                  <th className="py-2 pr-4 font-normal">Face clarity</th>
                  <th className="py-2 font-normal">Video</th>
                </tr>
              </thead>
              <tbody>
                {shown.flatMap((a, i) =>
                  a.ranks.map((rank) => {
                    const c = byRank.get(rank)
                    if (!c) return null
                    return (
                      <tr key={rank} className="border-t border-second">
                        <td className="py-2 pr-4">{i + 1}</td>
                        <td className="py-2 pr-4">{videoTimeWords(c.time_s)}</td>
                        <td className="py-2 pr-4">{c.score.toFixed(3)}</td>
                        <td className="py-2 pr-4">{formatPercent(c.quality)}</td>
                        <td className="py-2">{videos.one(keyOf(c))}</td>
                      </tr>
                    )
                  }),
                )}
              </tbody>
            </table>
          </div>
          <SearchNumbers scan={scan} />
        </div>
      </Disclosure>
    </>
  )
}

/** Where in a video the possible sightings are: one numbered mark per appearance. */
function Timeline({ name, appearances, video }: { name: string; appearances: Appearance[]; video: string }) {
  const clamp = (position: number) => Math.min(99, Math.max(1, position * 100))
  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="font-semibold">Where they appear in {name}</figcaption>
      <div className="relative mt-5 h-10 rounded-field bg-selected">
        {appearances.map((a, i) => {
          if (keyOf(a) !== video) return null
          const left = clamp(a.start_position)
          const width = Math.max(0, clamp(a.end_position) - left)
          return (
            <span
              key={a.best_rank}
              role="img"
              aria-label={`Possible sighting ${i + 1}: ${spanWords(a)}`}
              className="absolute -top-5 bottom-0 flex flex-col items-center"
              style={{ left: `${left}%`, width: `${width}%`, minWidth: 8, transform: width ? undefined : 'translateX(-4px)' }}
            >
              {/* The number sits above the band in dark ink, never on the colour. */}
              <span className="text-small leading-5 font-semibold text-ink">{i + 1}</span>
              <span className="flex w-full flex-1 items-center">
                <span className="h-2 w-full rounded-full bg-score" />
              </span>
            </span>
          )
        })}
      </div>
      <div className="flex justify-between text-small text-quiet">
        <span>Start</span>
        <span>End</span>
      </div>
    </figure>
  )
}

function SearchNumbers({ scan }: { scan: Scan }) {
  const result = scan.result!
  return (
    <div className="flex flex-col gap-3">
    <Details
      rows={[
        ['Faces checked', formatCount(result.faces_searched)],
        ['Too unclear to use', formatCount(scan.faces_unclear)],
        [
          'Closest similarity',
          result.best_score !== null
            ? result.best_score.toFixed(3)
            : scan.faces_unclear > 0
              ? 'None compared'
              : 'No faces were found',
        ],
        ['Needed for a match', result.threshold.toFixed(3)],
        ['Wrong alerts allowed', falseAlarmLabel(result.target_fpir)],
        ['Search number', scan.id],
      ]}
    />
    <p className="text-quiet">{SCORE_MEANING}</p>
    </div>
  )
}

function NoMatch({ scan, again }: { scan: Scan; again: ReactNode }) {
  const videos = useVideoNames()
  const owner = useIsOwner()
  const several = scan.recording_ids.length > 1
  const where = `${several ? 'the videos' : 'the video'} ${videos.many(scan.recording_ids)}`
  // Nothing was compared: every face was too unclear, or there were no faces at all.
  const noneCompared = scan.result!.faces_searched === 0
  const allUnclear = noneCompared && scan.faces_unclear > 0
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <h2 className="text-[30px] leading-[1.15] font-medium tracking-[-0.035em]">
          {allUnclear ? 'No face could be compared' : 'No match found'}
        </h2>
        {again}
      </div>
      {allUnclear ? (
        <div className="flex max-w-[60ch] flex-col gap-3">
          <p className="text-large text-quiet">
            {scan.faces_unclear === 1 ? 'The only face' : `All ${formatCount(scan.faces_unclear)} faces`} in {where}{' '}
            {scan.faces_unclear === 1 ? 'was' : 'were'} too unclear to compare, so nobody was compared with the person
            you’re looking for.
          </p>
          {owner ? (
            <Note tone="soft">
              If faces in this video look clear to you, “Minimum face quality” may be set too high. It is in{' '}
              <Link to="/settings/matching" className="font-semibold underline">
                Settings, Matching
              </Link>
              , under Advanced.
            </Note>
          ) : (
            <p className="text-quiet">If faces in this video look clear to you, ask an owner to check the face quality setting.</p>
          )}
        </div>
      ) : noneCompared ? (
        <p className="max-w-[52ch] text-large text-quiet">No faces were found in {where}.</p>
      ) : (
        <>
          {scan.result!.best_score !== null && (
            <p className="text-subheading">
              Closest: {scoreTexts(scan.result!.best_score, scan.result!.threshold).score},{' '}
              {scoreTexts(scan.result!.best_score, scan.result!.threshold).needed} needed
            </p>
          )}
          <p className="max-w-[52ch] text-large text-quiet">
            No face in {where} was close enough. They may still have been there if their face was turned away, covered
            or too small.
          </p>
        </>
      )}
      <Disclosure summary="More details">
        <SearchNumbers scan={scan} />
      </Disclosure>
    </>
  )
}
