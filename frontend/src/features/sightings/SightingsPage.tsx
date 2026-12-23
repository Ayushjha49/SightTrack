import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { media } from '../../api/client'
import type { Alert } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { useScoreNumber } from '../../components/useScore'
import { Button, ButtonLink, Disclosure, EmptyState, Field, Note, PageTitle, Select, Switcher, TextInput } from '../../components/ui'
import { cn } from '../../lib/cn'
import { countWord, dayLabel, formatCount, timeOfDay } from '../../lib/format'
import { useIsPhone } from '../../lib/useIsPhone'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { DiscardSighting } from './Discard'
import { cameraChoices, filterQuery, type Filters, matchesFilters, narrowed, PAGE_SIZE, readFilters, type Show } from './filters'
import { SightingDetails } from './SightingDetails'
import { SightingPhotos } from './SightingPhotos'
import { SightingReview } from './SightingReview'
import { DISCARD_QUESTION, DISCARD_WORDS, deletionWarning, discardResultWords, QUIET_LABEL, sightingName, statusTone, statusWords } from './words'

const SHOW_OPTIONS: { value: Show; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'to-check', label: 'To check' },
  { value: 'checked', label: 'Checked' },
]

/** Group sightings (already newest first) under "Today", "Yesterday", or the date. */
function byDay(alerts: Alert[]): [string, Alert[]][] {
  const groups = new Map<string, Alert[]>()
  for (const alert of alerts) {
    const day = dayLabel(alert.raised_at)
    groups.set(day, [...(groups.get(day) ?? []), alert])
  }
  return [...groups.entries()]
}

export function SightingsPage() {
  const { alertId } = useParams()
  const [params, setParams] = useSearchParams()
  const { state } = useStore()
  const isPhone = useIsPhone()
  const filters = readFilters(params)
  const query = filterQuery(filters)
  // Built from the address as it is right now (not as at the last render), so quick
  // changes in a row don't undo each other.
  const setFilters = (changes: Partial<Filters>) => {
    const now = readFilters(new URLSearchParams(window.location.search))
    setParams(new URLSearchParams(filterQuery({ ...now, ...changes })), { replace: true })
  }
  const clear = () => setParams({}, { replace: true })

  const list = useMemo(
    () => state.alerts.filter((a) => matchesFilters(a, filters, subjectById(state, a.subject_id))),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- filters is rebuilt from `query` on every render
    [state.alerts, state.subjects, query],
  )
  const open = alertId ? state.alerts.find((a) => a.id === alertId) : undefined

  // On a wide screen with nothing chosen, open the newest sighting in the list.
  if (!alertId && !isPhone && list.length > 0) {
    return <Navigate to={`/sightings/${list[0].id}${query}`} replace />
  }

  if (isPhone && alertId) {
    return <PhoneSighting alert={open} loading={state.backend === 'loading'} back={`/sightings${query}`} />
  }

  return (
    <>
      <PageTitle
        title="Sightings"
        aside={<Switcher label="Show" options={SHOW_OPTIONS} value={filters.show} onChange={(show) => setFilters({ show })} />}
      />
      {state.backend === 'loading' ? (
        <p className="text-large text-quiet">Loading…</p>
      ) : state.alerts.length === 0 ? (
        <EmptyState title="No sightings yet">
          When a camera sees someone you’ve added, the sighting appears here for you to check.
        </EmptyState>
      ) : (
        <>
          <FilterBar filters={filters} onChange={setFilters} onClear={clear} />
          <div className="flex flex-1 flex-wrap gap-2.5">
            {/* A new key starts again at the first 50 whenever the choices change. */}
            <SightingList key={query} list={list} openId={alertId} query={query} filters={filters} onClear={clear} />
            {!isPhone && (
              <section aria-label="Chosen sighting" className="flex min-w-0 flex-[2_1_560px] flex-col gap-5 rounded-card bg-card p-3">
                {open ? (
                  <OpenSighting key={open.id} alert={open} back={`/sightings${query}`} />
                ) : (
                  <p className="p-3 text-large text-quiet">
                    {alertId ? 'This sighting is no longer here. Choose another from the list.' : 'Choose a sighting from the list.'}
                  </p>
                )}
              </section>
            )}
          </div>
        </>
      )}
    </>
  )
}

function FilterBar({
  filters,
  onChange,
  onClear,
}: {
  filters: Filters
  onChange: (changes: Partial<Filters>) => void
  onClear: () => void
}) {
  const { state } = useStore()
  const isPhone = useIsPhone()
  const cameras = useMemo(() => cameraChoices(state.sources, state.alerts), [state.sources, state.alerts])
  const anything = narrowed(filters) || filters.show !== 'all'
  const person = filters.person ? state.alerts.find((a) => a.subject_id === filters.person) : undefined
  const personName = person ? sightingName(person, subjectById(state, person.subject_id)) : 'one person'
  const only = [
    filters.person && `Only ${personName}`,
    filters.answer === 'someone-else' && 'Only sightings answered “Someone else”',
  ].filter(Boolean)
  const fields = (
    <div className="flex flex-wrap items-end gap-x-3 gap-y-3">
      {only.length > 0 && (
        <p className="flex w-full flex-wrap items-center gap-x-3">
          <span className="font-semibold [overflow-wrap:anywhere]">{only.join(' · ')}</span>
          <Button size="small" variant="quietText" onClick={() => onChange({ person: '', answer: '' })}>
            Show everyone
          </Button>
        </p>
      )}
      <Field label="Name" className="min-w-[200px] flex-[2_1_220px]">
        <TextInput
          type="search"
          value={filters.name}
          placeholder="Who was seen"
          onChange={(e) => onChange({ name: e.target.value })}
        />
      </Field>
      <Field label="Camera" className="min-w-[200px] flex-[2_1_220px]">
        <Select value={filters.camera} onChange={(e) => onChange({ camera: e.target.value })}>
          <option value="">All cameras</option>
          {cameras.map((c) => (
            <option key={c.id} value={c.id}>
              {c.removed ? `${c.name} (removed)` : c.name}
            </option>
          ))}
        </Select>
      </Field>
      <div className="flex min-w-0 flex-[3_1_300px] flex-wrap gap-3">
        <Field label="From" className="min-w-[140px] flex-1">
          <TextInput type="date" value={filters.from} max={filters.to || undefined} onChange={(e) => onChange({ from: e.target.value })} />
        </Field>
        <Field label="To" className="min-w-[140px] flex-1">
          <TextInput type="date" value={filters.to} min={filters.from || undefined} onChange={(e) => onChange({ to: e.target.value })} />
        </Field>
      </div>
      <Button size="small" disabled={!anything} onClick={onClear} className="min-h-[52px]">
        Clear
      </Button>
    </div>
  )
  // On a phone the choices fold away, so the sightings come first.
  return (
    <search aria-label="Find sightings" className="rounded-card bg-card p-4 max-md:py-2">
      {isPhone ? (
        <Disclosure summary={narrowed(filters) ? 'Find sightings (choices on)' : 'Find sightings'} defaultOpen={narrowed(filters)}>
          <div className="pb-2">{fields}</div>
        </Disclosure>
      ) : (
        fields
      )}
    </search>
  )
}

function SightingList({
  list,
  openId,
  query,
  filters,
  onClear,
}: {
  list: Alert[]
  openId?: string
  query: string
  filters: Filters
  onClear: () => void
}) {
  const score = useScoreNumber()
  const { state, actions } = useStore()
  const [limit, setLimit] = useState(PAGE_SIZE)
  const shown = list.slice(0, limit)
  const more = list.length - shown.length
  // Owners can choose several sightings and discard them at once.
  const owner = state.role === 'owner'
  const [selecting, setSelecting] = useState(false)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState('')
  const picked = list.filter((a) => chosen.has(a.id)).map((a) => a.id) // never one that has left the list
  const toggle = (id: string, on: boolean) => {
    const next = new Set(chosen)
    if (on) next.add(id)
    else next.delete(id)
    setChosen(next)
  }
  const stopSelecting = () => {
    setSelecting(false)
    setChosen(new Set())
  }
  const discard = async () => {
    setBusy(true)
    try {
      const result = await actions.discardAlerts(picked)
      setOutcome(discardResultWords(result))
      setChosen(new Set(result.kept)) // what's left chosen is what couldn't be discarded
      if (!result.kept.length) setSelecting(false)
    } catch (error) {
      setOutcome(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
      setAsking(false)
    }
  }
  return (
    <section aria-label="Sightings list" className="flex min-w-0 flex-[1_1_360px] flex-col rounded-card bg-card p-3 md:max-h-[calc(100vh-200px)] md:overflow-y-auto">
      {list.length === 0 &&
        (narrowed(filters) ? (
          <div className="m-3 flex flex-col items-start gap-3">
            <p className="text-large">No sightings match these choices.</p>
            <Button size="small" onClick={onClear}>
              Clear
            </Button>
          </div>
        ) : (
          <p className="m-3 text-large text-quiet">
            {filters.show === 'to-check' ? 'Nothing left to check.' : 'Nothing to show here.'}
          </p>
        ))}
      {list.length > 0 && (
        <div className="mx-3 mt-1 flex min-h-[44px] flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <p className="text-quiet" aria-live="polite">
            {selecting
              ? picked.length
                ? `${countWord(picked.length)} chosen`
                : 'Choose sightings to discard'
              : list.length === 1
                ? 'One sighting'
                : `${shown.length < list.length ? `${shown.length} of ` : ''}${formatCount(list.length)} sightings`}
          </p>
          {owner &&
            (selecting ? (
              <span className="flex flex-wrap gap-2">
                <Button size="small" variant="primary" disabled={!picked.length || busy} onClick={() => setAsking(true)}>
                  Discard
                </Button>
                <Button size="small" variant="quietText" onClick={stopSelecting}>
                  Cancel
                </Button>
              </span>
            ) : (
              <Button
                size="small"
                variant="quietText"
                onClick={() => {
                  setOutcome('')
                  setSelecting(true)
                }}
              >
                Select
              </Button>
            ))}
        </div>
      )}
      {outcome && (
        <Note tone="soft" live className="mx-3 my-1.5">
          {outcome}
        </Note>
      )}
      {byDay(shown).map(([day, alerts]) => (
        <div key={day}>
          <h2 className="mx-3 mt-2.5 mb-2 text-large font-semibold text-quiet">{day}</h2>
          <ul>
            {alerts.map((alert) => {
              const name = sightingName(alert, subjectById(state, alert.subject_id))
              const on = alert.id === openId
              const warning = deletionWarning(alert)
              const row = (
                <>
                  <span className="relative h-[78px] w-16 flex-none overflow-hidden rounded-chip bg-second">
                    <Photo src={alert.photos_deleted ? null : media.alertFace(alert.id, alert.updated_at)} alt="" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <strong className="block text-[18px] font-semibold [overflow-wrap:anywhere]">
                      {name.charAt(0).toUpperCase() + name.slice(1)}
                    </strong>
                    <span className="block truncate text-quiet">{alert.camera_name}</span>
                    <span className={cn('block', statusTone(alert))}>{statusWords(alert)}</span>
                    {warning && <span className="block text-attention-ink">{warning}</span>}
                    {alert.quiet && <span className="block text-quiet">{QUIET_LABEL}</span>}
                  </span>
                  <span className="flex flex-col items-end self-start text-quiet">
                    <span>{timeOfDay(alert.raised_at)}</span>
                    <span>{score(alert.similarity)}</span>
                  </span>
                </>
              )
              return (
                <li key={alert.id}>
                  {selecting ? (
                    <label
                      className={cn(
                        'mb-1 flex cursor-pointer items-center gap-4 rounded-photo p-2.5',
                        chosen.has(alert.id) ? 'bg-selected' : 'hover:bg-selected',
                      )}
                    >
                      <input
                        type="checkbox"
                        checked={chosen.has(alert.id)}
                        onChange={(e) => toggle(alert.id, e.target.checked)}
                        aria-label={`${name.charAt(0).toUpperCase() + name.slice(1)}, ${timeOfDay(alert.raised_at)}, ${alert.camera_name}, ${score(alert.similarity)} similar`}
                        className="h-6 w-6 flex-none cursor-pointer"
                      />
                      {row}
                    </label>
                  ) : (
                    <Link
                      to={`/sightings/${alert.id}${query}`}
                      aria-current={on ? 'true' : undefined}
                      className={cn('mb-1 flex items-center gap-4 rounded-photo p-2.5', on ? 'bg-selected' : 'hover:bg-selected')}
                    >
                      {row}
                    </Link>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      ))}
      {more > 0 && (
        <Button size="small" className="m-3 self-start" onClick={() => setLimit(limit + PAGE_SIZE)}>
          Show more ({formatCount(more)} left)
        </Button>
      )}
      <ConfirmDialog
        open={asking}
        title={picked.length === 1 ? DISCARD_QUESTION : `Discard these ${formatCount(picked.length)} sightings?`}
        confirmLabel={busy ? 'Discarding…' : 'Discard'}
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void discard()}
      >
        {picked.length === 1 ? DISCARD_WORDS : 'Their pictures are deleted for good.'}
      </ConfirmDialog>
    </section>
  )
}

function OpenSighting({ alert, back }: { alert: Alert; back: string }) {
  const { actions } = useStore()
  const navigate = useNavigate()
  const [note, setNote] = useState('')
  useEffect(() => actions.sawSighting(alert.id), [alert.id, actions])
  return (
    <>
      <SightingPhotos alert={alert} photoClassName="h-[300px] lg:h-[420px]" />
      <div className="flex flex-col gap-4 px-3 pb-3">
        <SightingReview alert={alert} note={note} layout="row" titleSize="subheading" />
        <SightingDetails alert={alert} note={note} onNote={setNote} />
        <ReportLink alert={alert} />
        <DiscardSighting alert={alert} onDone={() => navigate(back, { replace: true })} />
      </div>
    </>
  )
}

/** Phone layout for checking one sighting, as in the phone picture. */
function PhoneSighting({ alert, loading, back }: { alert: Alert | undefined; loading: boolean; back: string }) {
  const navigate = useNavigate()
  const { actions } = useStore()
  const [note, setNote] = useState('')
  const id = alert?.id
  useEffect(() => {
    if (id) actions.sawSighting(id)
  }, [id, actions])

  const backLink = (
    <button
      type="button"
      onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(back))}
      className="-mb-3.5 inline-flex min-h-[44px] cursor-pointer items-center self-start font-semibold"
    >
      Back
    </button>
  )
  if (!alert) {
    return (
      <>
        {backLink}
        <p className="text-large text-quiet">{loading ? 'Loading…' : 'This sighting is no longer here.'}</p>
      </>
    )
  }
  return (
    <>
      {backLink}
      <div className="rounded-card bg-card p-2">
        <SightingPhotos alert={alert} className="gap-1.5" photoClassName="h-[290px] rounded-[16px]" />
      </div>
      <div className="flex flex-1 flex-col gap-6">
        <SightingReview key={alert.id} alert={alert} note={note} layout="column" titleSize="phone" />
      </div>
      <div className="rounded-card bg-card px-4 py-2">
        <SightingDetails alert={alert} note={note} onNote={setNote} />
      </div>
      <ReportLink alert={alert} />
      <DiscardSighting alert={alert} onDone={() => navigate(back, { replace: true })} />
    </>
  )
}

/** Opens the printable report; the browser's print window offers "Save as PDF". */
function ReportLink({ alert }: { alert: Alert }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <ButtonLink to={`/sightings/${alert.id}/report`} size="small">
        Save as PDF
      </ButtonLink>
      <p className="min-w-0 flex-[1_1_14rem] text-quiet">A printable report of this sighting, for A4 or Letter paper.</p>
    </div>
  )
}
