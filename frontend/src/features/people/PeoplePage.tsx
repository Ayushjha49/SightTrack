import { useState } from 'react'
import { Link } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert, Subject } from '../../api/types'
import { Photo } from '../../components/Photo'
import { ButtonLink, EmptyState, Field, PageTitle, TextInput } from '../../components/ui'
import { dayLabel, shortDate, timeOfDay } from '../../lib/format'
import { useIsOwner, useStore } from '../../state/context'
import { QuickLook } from './QuickLook'

/** "Seen today, 9:14 am", "Seen yesterday, 9:14 am", "Seen 21 Dec" or "Not seen yet". */
function lastSeenWords(subject: Subject, alerts: Alert[]): string {
  // Sightings answered "someone else" were not this person.
  const latest = alerts.find((a) => a.subject_id === subject.id && a.status !== 'rejected')
  if (!latest) return 'Not seen yet'
  const day = dayLabel(latest.raised_at)
  if (day === 'Today' || day === 'Yesterday') return `Seen ${day.toLowerCase()}, ${timeOfDay(latest.raised_at)}`
  return `Seen ${shortDate(latest.raised_at)}`
}

function matches(subject: Subject, query: string): boolean {
  const q = query.trim().toLowerCase()
  return !q || subject.name.toLowerCase().includes(q) || subject.alias.toLowerCase().includes(q)
}

export function PeoplePage() {
  const { state } = useStore()
  const [query, setQuery] = useState('')
  const owner = useIsOwner()
  const people = state.subjects.filter((s) => matches(s, query))

  return (
    <>
      <PageTitle
        title="People"
        aside={
          state.subjects.length > 0 && (
            <Field label="Find someone" className="w-full flex-[0_1_340px]">
              <TextInput type="search" value={query} placeholder="Type a name" onChange={(e) => setQuery(e.target.value)} />
            </Field>
          )
        }
      />

      {state.backend === 'loading' ? (
        <p className="text-large text-quiet">Loading…</p>
      ) : state.subjects.length === 0 ? (
        <EmptyState
          title="Nobody added yet"
          action={
            owner && (
              <ButtonLink to="/add" variant="primary">
                Add a person
              </ButtonLink>
            )
          }
        >
          {owner
            ? 'Add the people you want the cameras to look for. One clear photo of each person is enough.'
            : 'An owner adds the people the cameras look for. They will appear here.'}
        </EmptyState>
      ) : people.length === 0 ? (
        <p className="text-[18px] text-quiet">No one with that name. Check the spelling{owner ? ' or add them' : ''}.</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(190px,1fr))] gap-3.5">
          {people.map((subject) => (
            <li key={subject.id}>
              <Link to={`/people/${subject.id}`} className="block h-full rounded-card bg-card px-2.5 pt-2.5 pb-4 hover:bg-selected">
                <span className="relative block h-[250px] overflow-hidden rounded-photo bg-second">
                  <Photo src={media.subjectFace(subject)} instead={media.subjectPhoto(subject)} alt="" className="max-md:object-contain" />
                </span>
                <span className="block px-2 pt-3">
                  <strong className="block text-[19px] leading-tight font-semibold [overflow-wrap:anywhere]">{subject.name}</strong>
                  {subject.alias && <span className="block truncate text-quiet">Also known as {subject.alias}</span>}
                  <span className="block text-quiet">{lastSeenWords(subject, state.alerts)}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}

      <QuickLook />
    </>
  )
}
