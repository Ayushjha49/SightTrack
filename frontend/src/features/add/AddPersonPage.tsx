// Add a person from one photo, on one page. Also saves a quick look photo as a person.

import { useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { api, media } from '../../api/client'
import type { PhotoAnalysis, Subject } from '../../api/types'
import { PhotoDropZone } from '../../components/PhotoDropZone'
import { Button, ButtonLink, Disclosure, Field, PageTitle, PhotoLabel, TextInput } from '../../components/ui'
import { fullDateTime } from '../../lib/format'
import { useStore } from '../../state/context'

export function AddPersonPage() {
  // Start fresh on every visit to /add.
  const location = useLocation()
  const fromQuickLook = Boolean((location.state as { fromQuickScan?: boolean } | null)?.fromQuickScan)
  return <AddPerson key={location.key} fromQuickLook={fromQuickLook} />
}

type Check =
  | { state: 'none' }
  | { state: 'checking' }
  | { state: 'failed'; message: string }
  | { state: 'done'; analysis: PhotoAnalysis }

/** Plain feedback about the chosen photo, and whether it can be used. */
function photoFeedback(check: Check, quickQuality: number | null): { text: string; usable: boolean } | null {
  if (quickQuality !== null) {
    return quickQuality >= 0.35
      ? { text: 'Good photo, one face found', usable: true }
      : { text: 'Not a very clear photo, matches may be less reliable', usable: true }
  }
  if (check.state === 'checking') return { text: 'Checking the photo…', usable: false }
  if (check.state === 'failed') return { text: check.message, usable: false }
  if (check.state !== 'done') return null
  const { faces } = check.analysis
  if (faces.length === 0) return { text: 'No face found', usable: false }
  if (faces.length > 1) return { text: 'More than one person, the largest face will be used', usable: true }
  const { sharpness, face_size } = faces[0].breakdown
  if (sharpness < 0.5) return { text: 'Blurry photo, try a clearer one', usable: true }
  if (face_size < 0.5) return { text: 'The face is small, try a closer photo', usable: true }
  return { text: 'Good photo, one face found', usable: true }
}

function AddPerson({ fromQuickLook }: { fromQuickLook: boolean }) {
  const { state, actions } = useStore()
  const navigate = useNavigate()
  const quickId = fromQuickLook ? state.quickScan.id : null
  const [file, setFile] = useState<File | null>(null)
  const [check, setCheck] = useState<Check>({ state: 'none' })
  const [name, setName] = useState('')
  const [why, setWhy] = useState('')
  const [alias, setAlias] = useState('')
  const [tags, setTags] = useState('')
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [added, setAdded] = useState<Subject | null>(null)

  const photoUrl = useMemo(() => (file ? URL.createObjectURL(file) : null), [file])
  useEffect(() => () => {
    if (photoUrl) URL.revokeObjectURL(photoUrl)
  }, [photoUrl])
  const shownPhoto = photoUrl ?? (quickId ? media.quickScanPhoto(quickId) : null)

  const choose = async (chosen: File) => {
    setFile(chosen)
    setCheck({ state: 'checking' })
    setProblem('')
    try {
      setCheck({ state: 'done', analysis: await api.analyzePhoto(chosen) })
    } catch (error) {
      setCheck({ state: 'failed', message: error instanceof Error ? error.message : 'The photo could not be checked' })
    }
  }

  const operator = state.operator ?? ''
  const feedback = photoFeedback(check, quickId ? state.quickScan.quality : null)
  const hasPhoto = Boolean(quickId || file)
  const blocker = !hasPhoto
    ? 'Choose a photo to continue.'
    : !feedback?.usable
      ? check.state === 'checking'
        ? 'Waiting for the photo check…'
        : 'Choose a photo with a face in it to continue.'
      : !name.trim()
        ? 'Add their full name to continue.'
        : !consent
          ? 'Tick the box above to continue.'
          : ''

  const save = async () => {
    if (blocker) return
    setBusy(true)
    setProblem('')
    const fields = { name: name.trim(), alias: alias.trim(), notes: why.trim(), tags, consent }
    try {
      setAdded(quickId ? await actions.quickScan.save(fields) : await actions.enrol(file as File, fields))
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  if (fromQuickLook && !quickId) {
    return (
      <>
        <PageTitle title="Add a person" />
        <p className="text-large text-quiet">The quick look photo is no longer available. Choose a photo instead.</p>
        <ButtonLink to="/add" replace className="self-start">
          Start again
        </ButtonLink>
      </>
    )
  }

  return (
    <>
      <PageTitle title="Add a person" />
      <div className="flex flex-wrap gap-x-10 gap-y-3 rounded-card bg-card p-3">
        <div className="relative flex min-h-[360px] min-w-0 flex-[1_1_340px] overflow-hidden rounded-photo md:min-h-[520px]">
          {shownPhoto ? (
            <>
              <img src={shownPhoto} alt="The chosen photo" className="absolute inset-0 h-full w-full object-cover" />
              {feedback && <PhotoLabel className="whitespace-normal max-md:hidden">{feedback.text}</PhotoLabel>}
              {!quickId && !added && (
                <span className="absolute bottom-3.5 left-3.5 z-[1]">
                  <PhotoDropZone
                    title="Choose another"
                    onPhoto={(f) => void choose(f)}
                    asButton
                  />
                </span>
              )}
            </>
          ) : (
            <PhotoDropZone
              title="Drop a photo here, or choose one"
              hint="One person, facing the camera, in good light"
              onPhoto={(f) => void choose(f)}
              className="flex-1"
            />
          )}
        </div>
        {/* On a phone the words about the photo go under it, so nothing covers the face. */}
        {shownPhoto && feedback && <p className="basis-full px-2 font-semibold md:hidden">{feedback.text}</p>}

        <div className="flex min-w-0 flex-[1.3_1_380px] flex-col justify-between gap-6 py-5 pr-5 pl-2 md:pl-0">
          {added ? (
            <div role="status" className="flex flex-col gap-4">
              <h2 className="text-heading [overflow-wrap:anywhere]">{added.name} is added</h2>
              <p className="text-large text-quiet">
                You’ll get a sighting to check when a camera sees someone like them. Their consent is recorded under
                your name, {added.consent_by ?? operator}, on {fullDateTime(added.consent_at)}.
              </p>
              <div className="flex flex-wrap gap-2">
                <ButtonLink to="/" variant="primary">
                  Go to Review
                </ButtonLink>
                <Button
                  onClick={() => {
                    actions.search.selectTemplate(added.id)
                    actions.search.reset()
                    navigate('/search')
                  }}
                >
                  Search recorded video
                </Button>
                <ButtonLink to="/add" variant="text" replace>
                  Add another person
                </ButtonLink>
              </div>
            </div>
          ) : (
            <form
              noValidate
              className="flex flex-1 flex-col justify-between gap-6"
              onSubmit={(e) => {
                e.preventDefault()
                void save()
              }}
            >
              <div className="flex flex-col gap-5">
                <Field label="Full name">
                  <TextInput value={name} maxLength={120} required onChange={(e) => setName(e.target.value)} />
                </Field>
                <Field label="Why are you adding them?">
                  <TextInput value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
                </Field>
                <Disclosure summary="More">
                  <div className="flex flex-col gap-5">
                    <Field label="Other name they go by (optional)">
                      <TextInput value={alias} maxLength={120} onChange={(e) => setAlias(e.target.value)} />
                    </Field>
                    <Field label="Tags (optional)" hint="Separate tags with commas, for example: staff, glasses">
                      <TextInput value={tags} maxLength={200} onChange={(e) => setTags(e.target.value)} />
                    </Field>
                  </div>
                </Disclosure>
                <label className="flex cursor-pointer items-start gap-3.5 rounded-photo bg-selected p-[18px]">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsent(e.target.checked)}
                    className="mt-px h-6 w-6 flex-none cursor-pointer"
                  />
                  <span>
                    <strong className="block text-large font-semibold">They have agreed to be recognised by the cameras</strong>
                    <span className="text-quiet">
                      Saved under your name, {operator}, with the date and time.
                    </span>
                  </span>
                </label>
              </div>
              <div>
                <Button type="submit" variant="primary" className="w-full" disabled={Boolean(blocker) || busy}>
                  {busy ? 'Adding…' : 'Start watching for them'}
                </Button>
                {(blocker || problem) && (
                  <p className={problem ? 'mt-2.5 font-semibold text-attention-ink' : 'mt-2.5 text-quiet'} role={problem ? 'alert' : undefined}>
                    {problem || blocker}
                  </p>
                )}
              </div>
            </form>
          )}
        </div>
      </div>
    </>
  )
}
