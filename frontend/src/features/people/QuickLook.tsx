// Quick look: use one photo to have the live cameras look for someone without saving them,
// optionally look through recorded videos too, then save them as a person or stop and delete.

import { Link, useNavigate } from 'react-router-dom'

import { media } from '../../api/client'
import { Photo } from '../../components/Photo'
import { PhotoDropZone } from '../../components/PhotoDropZone'
import { Button, Card, Checkbox, ProgressBar } from '../../components/ui'
import { countWord, durationWords, formatCount, timeOfDay } from '../../lib/format'
import { qualityWords } from '../../lib/matching'
import { useIsOwner, useStore } from '../../state/context'
import { isQuickScanWatching, onlineSources } from '../../state/selectors'

export function QuickLook() {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const navigate = useNavigate()
  const { phase, id, photoUrl, quality, armedAt, recordings, scanId, problem } = state.quickScan
  const scan = scanId ? state.scans[scanId] : undefined
  const watching = isQuickScanWatching(state)
  const cameras = onlineSources(state)
  const photo = photoUrl ?? (id ? media.quickScanPhoto(id) : null)

  return (
    <Card className="flex flex-col gap-5" label="Quick look">
      <div>
        <h2 className="text-subheading">Look for someone without saving them</h2>
        <p className="mt-1 max-w-[70ch] text-quiet">
          Use one photo to have the live cameras look for someone. They are not added to People, and the photo is
          deleted when you stop, unless you choose to save them.
        </p>
      </div>

      {phase === 'idle' ? (
        <PhotoDropZone
          title="Drop a photo here, or choose one"
          hint="One person, facing the camera, in good light"
          onPhoto={(file) => void actions.quickScan.start(file)}
          className="min-h-[168px]"
        />
      ) : (
        <div className="flex flex-wrap items-start gap-5">
          <div className="relative h-[150px] w-[120px] flex-none overflow-hidden rounded-photo bg-second">
            <Photo src={photo} alt="The photo being looked for" />
          </div>
          <div className="flex min-w-0 flex-[1_1_280px] flex-col gap-1.5" role="status">
            {phase === 'analyzing' ? (
              <p className="text-large font-semibold">Checking the photo…</p>
            ) : (
              <>
                <p className="text-large font-semibold">
                  {cameras.length
                    ? `Looking on ${cameras.length === 1 ? 'one live camera' : `${cameras.length} live cameras`} since ${armedAt ? timeOfDay(armedAt) : 'now'}`
                    : 'No camera is live right now. They will be looked for as soon as one is.'}
                </p>
                {cameras.length > 0 && <p className="text-quiet">{cameras.map((c) => c.name).join(', ')}</p>}
                {quality !== null && <p>{qualityWords(quality)}</p>}
                <p className="text-quiet">
                  If a camera sees them, the sighting appears in{' '}
                  <Link to="/" className="underline">
                    Review
                  </Link>{' '}
                  like any other.
                </p>
              </>
            )}
          </div>
        </div>
      )}

      {phase === 'picker' && (
        <fieldset className="flex flex-col gap-1 rounded-photo bg-selected p-4">
          <legend className="float-left mb-2 text-large font-semibold">Which recordings?</legend>
          {state.recordings.length === 0 ? (
            <p className="clear-left text-quiet">
              No recorded videos yet. Add one on the{' '}
              <Link to="/search" className="underline">
                Search
              </Link>{' '}
              page.
            </p>
          ) : (
            <div className="clear-left flex flex-col">
              {state.recordings.map((r) => (
                <Checkbox
                  key={r.id}
                  className="items-center"
                  checked={recordings.includes(r.id)}
                  disabled={!r.available}
                  onChange={() => actions.quickScan.toggleRecording(r.id)}
                  label={<span className="font-normal">{r.name}</span>}
                  hint={r.available ? durationWords(r.duration_s) : 'The video file is missing'}
                />
              ))}
            </div>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="primary" disabled={recordings.length === 0} onClick={() => void actions.quickScan.run()}>
              {recordings.length === 0
                ? 'Look through recordings'
                : `Look through ${recordings.length === 1 ? 'one recording' : `${recordings.length} recordings`}`}
            </Button>
            <Button onClick={actions.quickScan.closePicker}>Cancel</Button>
          </div>
        </fieldset>
      )}

      {phase === 'scanning' && (
        <div className="flex flex-col gap-2 rounded-photo bg-selected p-4" role="status">
          <p className="flex justify-between gap-3 font-semibold">
            <span>Looking through the recordings…</span>
            <span>{Math.round((scan?.progress ?? 0) * 100)}%</span>
          </p>
          <ProgressBar value={(scan?.progress ?? 0) * 100} label="Looking through the recordings" />
          {scan && <p className="text-quiet">{formatCount(scan.faces_checked)} faces checked so far</p>}
        </div>
      )}

      {phase === 'no-match' && scan?.result && (
        <div className="rounded-photo bg-selected p-4" role="status">
          <p className="text-large font-semibold">No match found in the recordings</p>
          <p className="text-quiet">
            {formatCount(scan.result.faces_searched)} faces checked. They may still have been there if their face was turned
            away or too small. The live cameras keep looking.
          </p>
        </div>
      )}

      {phase === 'found' && scan?.result && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-photo bg-selected p-4" role="status">
          <p className="text-large font-semibold">
            {countWord(scan.result.candidates.length)} possible{' '}
            {scan.result.candidates.length === 1 ? 'sighting' : 'sightings'} in the recordings
          </p>
          <Button
            variant="primary"
            size="small"
            onClick={() => {
              actions.search.showScan(scan.id)
              navigate('/search')
            }}
          >
            See them
          </Button>
        </div>
      )}

      {watching && problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}

      {watching && (
        <div className="flex flex-wrap gap-2">
          {owner && (
            <Button variant="primary" onClick={() => navigate('/add', { state: { fromQuickScan: true } })}>
              Save as a person
            </Button>
          )}
          {phase !== 'picker' && phase !== 'scanning' && (
            <Button onClick={actions.quickScan.openPicker}>Also look through recordings</Button>
          )}
          <Button variant="text" onClick={() => void actions.quickScan.discard()}>
            Stop and delete the photo
          </Button>
        </div>
      )}
    </Card>
  )
}
