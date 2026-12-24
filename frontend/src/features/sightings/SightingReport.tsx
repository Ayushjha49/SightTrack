import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { api, media } from '../../api/client'
import type { Alert } from '../../api/types'
import { Button } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { cn } from '../../lib/cn'
import { fullDateTime } from '../../lib/format'
import { scoreTexts } from '../../lib/score'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { isQuickLook, savedPhoto, sightingName } from './words'

const ANSWERS: Record<Alert['status'], string> = {
  confirmed: 'It’s them',
  rejected: 'Someone else',
  unverified: 'Not answered yet',
  escalated: 'Not answered yet (marked “Not sure”)',
  unanswered: 'Not answered',
}

type Picture = {
  key: string
  src: string | null
  /** Used when `src` can't be loaded: the whole saved photo, when it isn't cropped. */
  instead?: string
  alt: string
  caption: string
}

/**
 * A sighting on one page, for A4 or Letter paper. It opens the browser's print window once
 * every photo has loaded (or failed); there the person picks "Save as PDF". Notes, tags and
 * camera addresses are left out, and a person who has been removed is not named.
 */
export function SightingReport() {
  const { alertId = '' } = useParams()
  const { state, threshold } = useStore()
  const [alert, setAlert] = useState<Alert | null>(null)
  const [problem, setProblem] = useState('')
  const [settled, setSettled] = useState<Set<string>>(new Set())
  const [madeAt] = useState(() => new Date().toISOString()) // when this report was made
  const logged = useRef(false)
  const printed = useRef(false)

  useEffect(() => {
    api.alert(alertId).then(setAlert, (error: unknown) =>
      setProblem(error instanceof Error ? error.message : String(error)),
    )
    if (!logged.current) {
      logged.current = true // once, even when React runs effects twice while developing
      void api.reportOpened(alertId).catch(() => undefined)
    }
  }, [alertId])

  const subject = alert ? subjectById(state, alert.subject_id) : undefined
  const saved = alert && savedPhoto(alert, subject)
  const pictures: Picture[] = alert
    ? [
        {
          key: 'saved',
          src: saved?.face ?? null,
          instead: saved?.whole,
          alt: 'The saved photo',
          caption: isQuickLook(alert) ? 'Quick look photo' : subject ? 'Saved photo' : 'Saved photo (removed with the person)',
        },
        {
          key: 'face',
          src: alert.photos_deleted ? null : media.alertFace(alert.id, alert.updated_at),
          alt: 'The face the camera saw',
          caption: 'Face seen by the camera',
        },
        {
          key: 'frame',
          src: alert.photos_deleted ? null : media.alertFrame(alert.id, alert.updated_at),
          alt: 'The full camera picture',
          caption: 'Full camera picture at the clearest moment',
        },
      ]
    : []
  const waiting = pictures.filter((p) => p.src && !settled.has(p.key)).length
  const ready = alert !== null && state.backend === 'ready' && waiting === 0

  useEffect(() => {
    if (ready && !printed.current) {
      printed.current = true
      // Let the browser lay out the loaded photos before the print window takes a copy.
      requestAnimationFrame(() => requestAnimationFrame(() => window.print()))
    }
  }, [ready])

  const settle = (key: string) => setSettled((done) => new Set(done).add(key))

  if (problem || state.backend === 'error') {
    return (
      <main className="mx-auto flex max-w-[720px] flex-col gap-4 p-6">
        <p className="text-large">This sighting couldn’t be loaded{problem ? `: ${problem}` : '. Check that the server is running.'}</p>
        <Link to={`/sightings/${alertId}`} className="font-semibold underline">
          Back to the sighting
        </Link>
      </main>
    )
  }
  // Wait for the people too: without them a saved person would look removed.
  if (!alert || state.backend !== 'ready') return <p className="p-6 text-large text-quiet">Loading…</p>

  const name = sightingName(alert, subject)
  const rows: [string, string][] = [
    ['Who it may be', name.charAt(0).toUpperCase() + name.slice(1)],
    ['Camera', alert.camera_name],
    ['Date and time', fullDateTime(alert.raised_at)],
    ['Match score', `${scoreTexts(alert.similarity, threshold).score} similar, ${scoreTexts(alert.similarity, threshold).needed} needed (exactly ${alert.similarity.toFixed(3)}, needed ${threshold.toFixed(3)})`],
    ['Answer', ANSWERS[alert.status]],
    // A full date: "today" means nothing on paper. Older answers didn't record who gave them.
    ...(alert.status === 'confirmed' || alert.status === 'rejected'
      ? [['Answered by', `${alert.answered_by ?? 'not recorded'}, ${alert.answered_at ? fullDateTime(alert.answered_at) : 'time not recorded'}`] as [string, string]]
      : []),
    ['Sighting number', alert.id],
    ['Report made by', `${state.operator}, ${fullDateTime(madeAt)}`],
  ]

  return (
    <div className="report min-h-screen bg-page print:bg-card">
      <div className="mx-auto flex max-w-[820px] flex-wrap items-center justify-between gap-3 px-4 pt-4 print:hidden">
        <Link to={`/sightings/${alert.id}`} className="inline-flex min-h-[44px] items-center font-semibold">
          Back
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-quiet">{ready ? 'In the print window, choose “Save as PDF”.' : 'Loading the photos…'}</p>
          <Button variant="primary" size="small" disabled={!ready} onClick={() => window.print()}>
            Print or save as PDF
          </Button>
        </div>
      </div>

      <main className="mx-auto my-4 flex max-w-[820px] flex-col gap-5 rounded-card bg-card p-6 print:m-0 print:max-w-none print:rounded-none print:p-0">
        <header className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <h1 className="text-heading">Sighting report</h1>
          <p className="font-semibold">
            {APP_NAME} · {alert.id}
          </p>
        </header>

        <p className="rounded-field bg-attention-soft px-4 py-3 text-large font-semibold print:border-2 print:border-ink print:bg-card">
          This is a possible match made by a computer. It is not proof of who the person is.
        </p>

        {/* One row on paper (it fits A4 and Letter on one page); two rows on a phone. */}
        <div className="grid grid-cols-2 items-start gap-3 sm:grid-cols-4 print:grid-cols-4">
          {pictures.slice(0, 2).map((p) => (
            <ReportPicture key={p.key} picture={p} boxClass="aspect-[4/5]" onSettled={() => settle(p.key)} />
          ))}
          <ReportPicture picture={pictures[2]} boxClass="aspect-video" fit="object-contain" className="col-span-2" onSettled={() => settle('frame')} />
        </div>
        {alert.photos_deleted && (
          <p className="font-semibold">The photos from the camera were deleted by the clean-up, so they can’t be shown.</p>
        )}

        {/* Label beside its value on paper and wide screens; above it on a phone. */}
        <dl className="grid grid-cols-1 gap-x-4 border-t border-second sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)] print:grid-cols-[minmax(0,11rem)_minmax(0,1fr)]">
          {rows.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="pt-2 text-quiet sm:border-b sm:border-second sm:pb-2 print:border-b print:border-second print:pb-2">{label}</dt>
              <dd className="border-b border-second pb-2 [overflow-wrap:anywhere] sm:pt-2 print:pt-2">{value}</dd>
            </div>
          ))}
        </dl>
      </main>
    </div>
  )
}

function ReportPicture({
  picture,
  boxClass,
  fit = 'object-cover',
  className,
  onSettled,
}: {
  picture: Picture
  boxClass: string
  fit?: string
  className?: string
  onSettled: () => void
}) {
  const [failed, setFailed] = useState<string[]>([])
  const src = [picture.src, picture.instead].find((s) => s && !failed.includes(s))
  const missing = !src
  return (
    <figure className={cn('flex min-w-0 flex-col gap-1.5 [break-inside:avoid]', className)}>
      <div className={cn('relative overflow-hidden rounded-photo bg-second', missing && 'print:border print:border-field', boxClass)}>
        {missing ? (
          <p className="absolute inset-0 flex items-center justify-center p-3 text-center text-quiet">Photo not available</p>
        ) : (
          <img
            src={src}
            alt={picture.alt}
            className={cn('absolute inset-0 h-full w-full', src === picture.instead ? 'object-contain' : fit)}
            onLoad={onSettled}
            onError={() => {
              setFailed([...failed, src])
              if (src === picture.instead || !picture.instead) onSettled() // nothing left to try
            }}
          />
        )}
      </div>
      <figcaption className="text-quiet">{picture.caption}</figcaption>
    </figure>
  )
}
