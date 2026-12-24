// Look for someone in saved videos: choose who and which videos, follow progress, see results.

import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import type { Scan } from '../../api/types'
import { Photo } from '../../components/Photo'
import { Button, Disclosure, Note, ProgressBar } from '../../components/ui'
import { countWord, formatCount, formatPercent, plural } from '../../lib/format'
import { scoreTexts } from '../../lib/score'
import { useIsPhone } from '../../lib/useIsPhone'
import { useIsOwner, useStore } from '../../state/context'
import { useLookedFor, useVideoNames } from './names'
import { Results } from './Results'
import { SearchNumbers } from './SearchNumbers'
import { SearchSetup, type Who } from './SearchSetup'
import { usePhotoSearch } from './usePhotoSearch'

const isFinished = (scan: Scan) => scan.status === 'done' || scan.status === 'failed'
const card = 'flex min-w-0 flex-col gap-4 rounded-card bg-card p-4 md:p-[26px]'

export function SearchPage() {
  const { state } = useStore()
  const scan = state.search.scanId ? state.scans[state.search.scanId] : undefined
  const [changing, setChanging] = useState(false)
  // Kept here and not in the setup, which closes while the results show.
  const [who, setWho] = useState<Who>('saved')
  const photoSearch = usePhotoSearch()
  const results = useRef<HTMLElement>(null)
  // The button that was pressed goes away, so the focus moves to where the results come.
  const started = () => {
    setChanging(false)
    requestAnimationFrame(() => {
      results.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    })
  }
  return (
    <>
      <h1 className="flex-none text-greeting md:-mb-1 md:flex md:min-h-11 md:items-center">Search video</h1>
      {scan && <Summary scan={scan} changing={changing} onChange={() => setChanging(!changing)} />}
      {(!scan || changing) && (
        <SearchSetup
          running={scan !== undefined && !isFinished(scan)}
          who={who}
          onWho={setWho}
          photoSearch={photoSearch}
          onStarted={started}
        />
      )}
      {!scan && (
        <p className="max-w-[72ch] px-4 text-large text-quiet md:px-[26px]">
          Results appear here. Every face in the videos is compared with the person’s photo.
        </p>
      )}
      <p role="status" className="sr-only">
        {scan && isFinished(scan) ? outcome(scan) : ''}
      </p>
      <section ref={results} tabIndex={-1} aria-label="Results" className="flex min-w-0 flex-col gap-2.5 outline-none md:gap-3">
        {!scan ? null : !isFinished(scan) ? (
          <Progress scan={scan} />
        ) : scan.status === 'failed' || !scan.result ? (
          <Stopped scan={scan} onStarted={started} />
        ) : scan.result.candidates.length > 0 ? (
          <Results key={scan.id} scan={scan} />
        ) : (
          <NoMatch scan={scan} />
        )}
      </section>
    </>
  )
}

/** What a screen reader hears when the search ends. */
function outcome(scan: Scan): string {
  if (scan.status === 'failed' || !scan.result) return 'The search stopped.'
  const count = scan.result.appearances.length
  return count ? `${countWord(count)} possible ${plural(count, 'sighting', 'sightings')}.` : `${noMatchTitle(scan)}.`
}

/** Who was looked for, in which videos, and the way back to change it. */
function Summary({ scan, changing, onChange }: { scan: Scan; changing: boolean; onChange: () => void }) {
  const person = useLookedFor()(scan.template_id)
  const videos = useVideoNames()
  const isPhone = useIsPhone()
  const count = scan.recording_ids.length
  const names = videos.many(scan.recording_ids)
  const { result } = scan
  return (
    <section aria-label="This search" className="flex min-w-0 items-center gap-3 rounded-card bg-card px-3 py-2.5 md:gap-4 md:px-[18px] md:py-3">
      <span className="relative h-[60px] w-12 flex-none overflow-hidden rounded-chip bg-second">
        <Photo src={person.face ?? person.whole} instead={person.whole} whole={person.face === null} alt="" />
      </span>
      <p className="min-w-0 flex-1 [overflow-wrap:anywhere] text-quiet">
        <strong className="font-semibold text-ink max-md:line-clamp-2">{person.name}</strong>{' '}
        {isPhone
          ? count > 1
            ? `${formatCount(count)} videos`
            : names
          : `in ${count > 1 ? `${formatCount(count)} videos: ` : ''}${names}.`}
        {!isPhone && result && (
          <>
            {' '}
            {formatCount(result.faces_searched)} {plural(result.faces_searched, 'face', 'faces')} checked
            {scan.faces_unclear > 0 && `, ${formatCount(scan.faces_unclear)} too unclear to use`}.
          </>
        )}
      </p>
      <Button
        size="small"
        aria-expanded={changing}
        aria-controls={changing ? 'search-setup' : undefined}
        aria-label="Change search"
        onClick={onChange}
        className="flex-none max-md:px-4"
      >
        {isPhone ? 'Change' : 'Change search'}
      </Button>
    </section>
  )
}

function Progress({ scan }: { scan: Scan }) {
  const preparing = scan.status === 'queued' || scan.status === 'indexing'
  return (
    <div className={card} role="status">
      <div>
        <h2 className="text-greeting">Searching…</h2>
        {scan.current && <p className="mt-1 text-quiet">Now: {scan.current}</p>}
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

function Stopped({ scan, onStarted }: { scan: Scan; onStarted: () => void }) {
  const { actions } = useStore()
  return (
    <div className={card}>
      <h2 className="text-greeting">The search stopped</h2>
      <Note tone="block">
        {/no such file|not found|missing/i.test(scan.error)
          ? 'A video file is missing, so the search could not finish. Choose other videos, or add the video again.'
          : 'Something went wrong before the search finished.'}
      </Note>
      {scan.error && (
        <Disclosure summary="More details">
          <p className="[overflow-wrap:anywhere] text-quiet">{scan.error}</p>
        </Disclosure>
      )}
      <Button
        variant="primary"
        className="self-start"
        onClick={() => void actions.search.start().then(onStarted, () => undefined) /* the store shows the reason */}
      >
        Try again
      </Button>
    </div>
  )
}

/** Nothing was compared when every face was too unclear, or there were no faces at all. */
function noMatchTitle(scan: Scan): string {
  return scan.result!.faces_searched === 0 && scan.faces_unclear > 0 ? 'No face could be compared' : 'No match found'
}

function NoMatch({ scan }: { scan: Scan }) {
  const videos = useVideoNames()
  const owner = useIsOwner()
  const several = scan.recording_ids.length > 1
  const where = `${several ? 'the videos' : 'the video'} ${videos.many(scan.recording_ids)}`
  const noneCompared = scan.result!.faces_searched === 0
  const allUnclear = noneCompared && scan.faces_unclear > 0
  return (
    <div className={card}>
      <h2 className="text-greeting">{noMatchTitle(scan)}</h2>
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
    </div>
  )
}
