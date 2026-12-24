import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import type { Alert } from '../../api/types'
import { Card } from '../../components/ui'
import { cn } from '../../lib/cn'
import { useIsPhone } from '../../lib/useIsPhone'
import { useStore } from '../../state/context'
import { isPending, subjectById } from '../../state/selectors'
import { DiscardSighting } from '../sightings/Discard'
import { ReportLink } from '../sightings/ReportLink'
import { SightingDetails } from '../sightings/SightingDetails'
import { SightingReview } from '../sightings/SightingReview'
import { sightingName } from '../sightings/words'
import { DeskFaces, DeskScene } from '../today/DeskPictures'
import { EnlargedPictures } from '../today/EnlargedPictures'
import { picturesOf } from '../today/pictures'
import { useEnlargedPicture } from '../today/useEnlargedPicture'

const wall = 'rounded-card bg-ink p-2 md:p-3.5'

/** What both layouts share: the pictures, the large view and the note being typed. */
function useSighting(alert: Alert) {
  const { state, actions } = useStore()
  const isPhone = useIsPhone()
  const [note, setNote] = useState('')
  const [noCrop, setNoCrop] = useState<string | null>(null) // a crop that isn't there
  const [message, setMessage] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    actions.sawSighting(alert.id)
  }, [alert.id, actions])
  const subject = subjectById(state, alert.subject_id)
  const pictures = picturesOf(alert, subject, isPhone, noCrop)
  const { which, enlarge, close } = useEnlargedPicture(alert, (why) => {
    setMessage(why)
    requestAnimationFrame(() => heading.current?.focus({ preventScroll: true }))
  })
  const name = sightingName(alert, subject)
  const question = isPending(alert) ? `Is this ${name}?` : name.charAt(0).toUpperCase() + name.slice(1)
  return {
    review: <SightingReview alert={alert} note={note} title={question} message={message} heading={heading} />,
    details: <SightingDetails alert={alert} note={note} onNote={setNote} className="open:w-full" />,
    faces: <DeskFaces pictures={pictures} short={false} onNoCrop={setNoCrop} onEnlarge={enlarge('faces')} />,
    scene: <DeskScene picture={pictures.scene} onEnlarge={enlarge('scene')} />,
    large: (
      <EnlargedPictures
        open={which}
        title={which === 'scene' ? 'Full camera picture' : question}
        pictures={pictures}
        onNoCrop={setNoCrop}
        onClose={close}
      />
    ),
  }
}

/** Beside the list: the pictures, then the answer, the score and everything else. */
export function OpenSighting({ alert, back }: { alert: Alert; back: string }) {
  const navigate = useNavigate()
  const { review, details, faces, scene, large } = useSighting(alert)
  return (
    <>
      <section aria-label="Pictures" className={cn(wall, 'min-h-0 min-w-0')}>
        <div className="@container-[size] grid h-full grid-rows-[minmax(0,1fr)_auto] gap-3">
          {faces}
          {scene}
        </div>
      </section>
      <section
        aria-label="Chosen sighting"
        className="flex min-w-0 flex-col gap-3 rounded-card bg-card px-[22px] py-[18px] lg:contain-size lg:overflow-y-auto"
      >
        {review}
        <div className="mt-auto flex flex-col gap-1.5 pt-3">
          {details}
          <div className="flex flex-wrap items-start gap-x-4 gap-y-1">
            <ReportLink alert={alert} />
            <DiscardSighting alert={alert} onDone={() => navigate(back, { replace: true })} />
          </div>
        </div>
      </section>
      {large}
    </>
  )
}

/** On a phone a sighting has a page of its own. */
export function PhoneSighting({ alert, loading, back }: { alert: Alert | undefined; loading: boolean; back: string }) {
  const navigate = useNavigate()
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [])
  return (
    <>
      <button
        type="button"
        onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(back))}
        className="-my-1 inline-flex min-h-[44px] cursor-pointer items-center gap-2 self-start font-semibold"
      >
        <svg aria-hidden="true" width="8" height="14" viewBox="0 0 8 14" fill="none">
          <path d="M7 1L1 7l6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        Back
      </button>
      {alert ? (
        <PhoneParts alert={alert} onGone={() => navigate(back, { replace: true })} />
      ) : (
        <p role="status" className="text-large text-quiet">
          {loading ? 'Loading…' : 'This sighting is no longer here.'}
        </p>
      )}
    </>
  )
}

function PhoneParts({ alert, onGone }: { alert: Alert; onGone: () => void }) {
  const { review, details, faces, scene, large } = useSighting(alert)
  return (
    <>
      <div className={wall}>{faces}</div>
      <section aria-label="Chosen sighting" className="flex flex-col gap-3 rounded-card bg-card px-4 py-3.5">
        {review}
      </section>
      <div className={wall}>{scene}</div>
      <Card className="flex flex-wrap items-start gap-x-7 gap-y-1 px-4 py-3.5" label="More about this sighting">
        {details}
        <ReportLink alert={alert} />
        <DiscardSighting alert={alert} onDone={onGone} />
      </Card>
      {large}
    </>
  )
}
