import { useId, useState } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { Photo } from '../../components/Photo'
import { useScoreNumber } from '../../components/useScore'
import { ButtonLink } from '../../components/ui'
import { cn } from '../../lib/cn'
import { formatCount, timeOfDay } from '../../lib/format'
import { useStore } from '../../state/context'
import { isPending, subjectById } from '../../state/selectors'
import { DiscardSighting } from '../sightings/Discard'
import { filterQuery, readFilters } from '../sightings/filters'
import { savedPhoto, sightingName, statusTone, statusWords } from '../sightings/words'
import { type DayScale, dayScale, placeOnLine } from './dayLine'

const FIRST_PICTURES = 10

interface PersonDay {
  subjectId: string
  alerts: Alert[] // newest first
}

/** "YYYY-MM-DD" of today, as the server writes dates (local time). */
function todayKey(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}

/** A Sightings address for today, with more choices. */
function sightingsToday(changes: { person?: string; answer?: 'someone-else' }): string {
  const day = todayKey()
  return `/sightings${filterQuery({ ...readFilters(new URLSearchParams()), ...changes, from: day, to: day })}`
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** "5 times, last at 7:15 pm" or "Once, at 8:47 am". */
function timesWords(alerts: Alert[]): string {
  const last = timeOfDay(alerts[0].raised_at)
  return alerts.length === 1 ? `Once, at ${last}` : `${formatCount(alerts.length)} times, last at ${last}`
}

/**
 * Everyone seen today, one row per person, newest first, each with the line of their day.
 * Sightings answered "Someone else" don't count as that person being seen: one quiet line
 * says how many there were, linking to them.
 */
export function SeenToday({ today }: { today: Alert[] }) {
  const seen = today.filter((a) => a.status !== 'rejected')
  const someoneElse = today.length - seen.length
  const people: PersonDay[] = []
  for (const alert of seen) {
    const person = people.find((p) => p.subjectId === alert.subject_id)
    if (person) person.alerts.push(alert)
    else people.push({ subjectId: alert.subject_id, alerts: [alert] })
  }
  const scale = dayScale(seen)
  const [open, setOpen] = useState<Set<string>>(new Set())
  const toggle = (id: string) => {
    const next = new Set(open)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setOpen(next)
  }

  return (
    <section aria-labelledby="seen-today" className="min-w-0 rounded-card bg-card p-[26px] max-md:px-4 max-md:py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h2 id="seen-today" className="text-subheading">
          Seen today
        </h2>
        {seen.length > 0 && <DayKey pending={seen.some(isPending)} answered={seen.some((a) => !isPending(a))} />}
      </div>
      {people.length === 0 ? (
        <p className="mt-1.5 text-large text-quiet">Nobody yet.</p>
      ) : (
        <ul className="mt-2">
          {people.map((person) => (
            <PersonRow
              key={person.subjectId}
              person={person}
              scale={scale}
              open={open.has(person.subjectId)}
              onToggle={() => toggle(person.subjectId)}
            />
          ))}
        </ul>
      )}
      {someoneElse > 0 && (
        <p className="mt-3">
          <Link to={sightingsToday({ answer: 'someone-else' })} className="inline-flex min-h-[44px] items-center text-quiet underline">
            {someoneElse === 1 ? '1 sighting was someone else' : `${formatCount(someoneElse)} sightings were someone else`}
          </Link>
        </p>
      )}
    </section>
  )
}

function PersonRow({
  person,
  scale,
  open,
  onToggle,
}: {
  person: PersonDay
  scale: DayScale
  open: boolean
  onToggle: () => void
}) {
  const { state } = useStore()
  const first = person.alerts[0]
  const subject = subjectById(state, person.subjectId)
  const name = capital(sightingName(first, subject))
  const saved = savedPhoto(first, subject)
  const panel = useId()
  return (
    <li className="border-t border-rule first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={onToggle}
        className="flex w-full cursor-pointer flex-wrap items-center gap-x-3.5 gap-y-3 py-4 text-left md:flex-nowrap md:gap-x-5"
      >
        <span className="relative h-[88px] w-[72px] flex-none overflow-hidden rounded-photo bg-second">
          <Photo src={saved?.face} instead={saved?.whole} alt="" />
        </span>
        {/* On a phone the name takes the rest of the first line; the day line and "Open" go under it. */}
        <span className="min-w-0 basis-[calc(100%-86px)] md:w-[260px] md:flex-none md:basis-auto">
          <strong className="block text-[20px] leading-tight font-semibold [overflow-wrap:anywhere]">{name}</strong>
          <span className="mt-1 block text-quiet">{timesWords(person.alerts)}</span>
        </span>
        <DayLine alerts={person.alerts} scale={scale} />
        <span className="flex-none self-center font-semibold">{open ? 'Close' : 'Open'}</span>
      </button>
      {open && (
        <div id={panel} className="pb-5 md:pl-[92px]">
          <PersonPictures person={person} name={name} />
        </div>
      )}
    </li>
  )
}

/** A sighting on the line: an orange diamond while it needs an answer, then a neutral dot. */
const markClass = (pending: boolean) =>
  pending ? 'h-3.5 w-3.5 rotate-45 border-2 border-ink bg-attention' : 'h-3.5 w-3.5 rounded-full bg-quiet'

/** What the marks mean; only those on the lines now. The lines say it in words to screen readers. */
function DayKey({ pending, answered }: { pending: boolean; answered: boolean }) {
  return (
    <p aria-hidden="true" className="flex flex-wrap gap-x-5 text-small text-quiet">
      {pending && (
        <span className="flex items-center gap-2">
          <span className={markClass(true)} />
          Not answered yet
        </span>
      )}
      {answered && (
        <span className="flex items-center gap-2">
          <span className={markClass(false)} />
          Answered
        </span>
      )}
    </p>
  )
}

/** A thin line through the day with a mark at each sighting. */
function DayLine({ alerts, scale, className }: { alerts: Alert[]; scale: DayScale; className?: string }) {
  const oldestFirst = [...alerts].reverse()
  const spoken = oldestFirst.map((a) => `${timeOfDay(a.raised_at)}${isPending(a) ? ' (not answered yet)' : ''}`)
  return (
    <span className={cn('block min-w-0 flex-1 px-2', className)}>
      <span className="sr-only">Seen at {spoken.join(', ')}.</span>
      <span aria-hidden="true" className="relative block h-4">
        <span className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-day-line" />
        {oldestFirst.map((a) => (
          <span
            key={a.id}
            style={{ left: `${placeOnLine(a, scale) * 100}%` }}
            className={cn('absolute top-px -translate-x-1/2', markClass(isPending(a)))}
          />
        ))}
      </span>
      <span aria-hidden="true" className="relative mt-1.5 block h-5">
        {scale.labels.map((label, i) => {
          // The first and last labels line up with the ends instead of running past them.
          const end = i === scale.labels.length - 1
          return (
            <span
              key={i}
              style={i === 0 ? { left: -8 } : end ? { right: -8 } : { left: `${label.at * 100}%` }}
              className={cn(
                'absolute top-0 text-small whitespace-nowrap text-quiet',
                i > 0 && !end && '-translate-x-1/2',
                i % 2 === 1 && 'max-[379px]:hidden', // very narrow screens: first, middle and last only
              )}
            >
              {label.text}
            </span>
          )
        })}
      </span>
    </span>
  )
}

/** That person's sightings today, newest first: the first 10, then "See all". */
function PersonPictures({ person, name }: { person: PersonDay; name: string }) {
  const shown = person.alerts.slice(0, FIRST_PICTURES)
  const more = person.alerts.length - shown.length
  const score = useScoreNumber()
  return (
    <div className="flex flex-col items-start gap-4">
      <ul className="grid w-full grid-cols-2 gap-3 md:grid-cols-[repeat(auto-fill,minmax(130px,170px))] md:gap-4">
        {shown.map((alert) => (
          <li key={alert.id} className="flex min-w-0 flex-col">
            <Link
              to={`/sightings/${alert.id}`}
              aria-label={`Open the sighting of ${name} at ${timeOfDay(alert.raised_at)}, ${alert.camera_name}, ${score(alert.similarity)} similar, ${statusWords(alert)}`}
              className="relative block aspect-[4/5] overflow-hidden rounded-photo bg-second"
            >
              <Photo src={alert.photos_deleted ? null : media.alertFace(alert.id, alert.updated_at)} alt="" />
            </Link>
            <span className="mt-2 font-semibold">
              {timeOfDay(alert.raised_at)} <span className="font-normal text-quiet">· {score(alert.similarity)}</span>
            </span>
            <span className="truncate text-quiet">{alert.camera_name}</span>
            {alert.status !== 'confirmed' && <span className={statusTone(alert)}>{statusWords(alert)}</span>}
            <DiscardSighting alert={alert} onDone={() => undefined} />
          </li>
        ))}
      </ul>
      {more > 0 && (
        <ButtonLink to={sightingsToday({ person: person.subjectId })} size="small">
          See all {formatCount(person.alerts.length)} in Sightings
        </ButtonLink>
      )}
    </div>
  )
}
