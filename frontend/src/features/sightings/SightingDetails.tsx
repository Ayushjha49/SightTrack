import { useEffect } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { Photo } from '../../components/Photo'
import { Details, Disclosure, Field, Tag, TextInput } from '../../components/ui'
import { durationWords, formatPercent, fullDateTime } from '../../lib/format'
import { modelLabel } from '../../lib/matching'
import { SCORE_MEANING } from '../../lib/score'
import { useStore } from '../../state/context'
import { isPending, subjectById } from '../../state/selectors'
import { QUIET_LABEL, sightingName } from './words'

/** Everything behind a sighting, closed until asked for. The note is saved with the answer. */
export function SightingDetails({
  alert,
  note,
  onNote,
  className,
  picture = true,
}: {
  alert: Alert
  note: string
  onNote: (note: string) => void
  className?: string
  /** The full camera picture; left out where it already shows on the page. */
  picture?: boolean
}) {
  const { state, actions, threshold } = useStore()
  const subject = subjectById(state, alert.subject_id)
  const name = sightingName(alert, subject)
  const provisional = state.system?.threshold_source === 'provisional'
  const pending = isPending(alert)
  // Lists leave out the estimated appearance; load this sighting in full.
  const needsDetails = alert.attributes === null
  useEffect(() => {
    if (needsDetails) void actions.loadAlert(alert.id).catch(() => undefined)
  }, [needsDetails, alert.id, actions])

  return (
    <Disclosure summary="More details" className={className}>
      <div className="flex flex-col gap-6">
        {picture && (
          <figure className="flex flex-col gap-2">
            <div className="relative aspect-video overflow-hidden rounded-photo bg-second">
              <Photo
                src={media.alertFrame(alert.id, alert.updated_at)}
                alt={`Full picture from ${alert.camera_name}`}
                whole
              />
            </div>
            <figcaption className="text-quiet">The full camera picture at the clearest moment.</figcaption>
          </figure>
        )}

        <div className="flex flex-col gap-3">
        <Details
          rows={[
            ['Similarity', alert.similarity.toFixed(3)],
            ['Match level', `${threshold.toFixed(3)}${provisional ? ', a standard setting not yet tested on your cameras' : ''}`],
            ['Face clarity', formatPercent(alert.quality)],
            ['Camera', `${alert.camera_name} (${alert.source_id})`],
            ['First seen', fullDateTime(alert.raised_at)],
            ...(alert.quiet
              ? [[QUIET_LABEL, 'Saved without the sound, the notification or the “New sighting” bar'] as [string, string]]
              : []),
            ['Last updated', fullDateTime(alert.updated_at)],
            ['Time in view', durationWords(alert.in_view_s)],
            ['Frames', String(alert.frames_seen)],
            ['Matching engine', modelLabel(state.system?.model)],
            ['Sighting number', alert.id],
          ]}
        />
        <p className="text-quiet">{SCORE_MEANING}</p>
        </div>

        <section className="flex flex-col gap-2">
          <h3 className="font-semibold">Estimated appearance</h3>
          <p className="text-quiet">A guess made by the computer from the picture. It can be wrong.</p>
          {alert.attributes === null ? (
            <p className="text-quiet">Loading…</p>
          ) : alert.attributes.length === 0 ? (
            <p>Not enough of the person was visible to guess.</p>
          ) : (
            <ul className="flex flex-wrap gap-2">
              {alert.attributes.map((a) => (
                <li key={a.label} className="rounded-chip bg-second px-3 py-1">
                  {a.label} <span className="text-quiet">({formatPercent(a.confidence)} sure)</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        {subject ? (
          <section className="flex flex-col gap-2">
            <h3 className="font-semibold">About {name}</h3>
            {subject.notes ? <p className="whitespace-pre-line">{subject.notes}</p> : <p className="text-quiet">No notes.</p>}
            {subject.tags.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {subject.tags.map((t) => (
                  <Tag key={t}>{t}</Tag>
                ))}
              </div>
            )}
            <Link to={`/people/${subject.id}`} className="inline-flex min-h-[44px] items-center self-start font-semibold underline">
              Open {name}’s page
            </Link>
          </section>
        ) : (
          <p className="text-quiet">
            {name.charAt(0).toUpperCase() + name.slice(1)} has no saved details.
          </p>
        )}

        <Field
          label="Note for the activity log (optional)"
          hint={pending ? 'Saved with your answer.' : 'This sighting has been answered.'}
        >
          <TextInput
            value={note}
            disabled={!pending}
            maxLength={300}
            placeholder="For example: checked in person at reception"
            onChange={(e) => onNote(e.target.value)}
          />
        </Field>
      </div>
    </Disclosure>
  )
}
