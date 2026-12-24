import { useId, useMemo, useState, type ReactNode } from 'react'

import { Button, Switcher } from '../../components/ui'
import { cn } from '../../lib/cn'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { cameraChoices, type Filters, filtersOn, narrowed, type Show } from '../sightings/filters'
import { sightingName } from '../sightings/words'

const SHOW_OPTIONS: { value: Show; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'to-check', label: 'To check' },
  { value: 'checked', label: 'Checked' },
]

// Text of 16px on phones: with less, some of them zoom the page in when a field is tapped.
const fieldClass =
  'min-h-[46px] min-w-0 rounded-field border border-field bg-card px-3 text-body text-ink placeholder:text-quiet lg:text-label'
const wideClass = 'flex-[1_1_230px] xl:flex-[1.3_1_0]'

/** A date with its name inside the same box, so all the filters fit in one row. */
function DateField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label
      className={cn(
        fieldClass,
        'flex flex-[1_1_230px] items-center gap-2 md:max-lg:flex-[1_1_190px] lg:flex-none lg:px-2.5 xl:flex-[1_1_0]',
        // Also while the calendar button inside the date has the focus.
        'focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-ink',
      )}
    >
      <span className="flex-none text-quiet">{label}</span>
      {children}
    </label>
  )
}

/**
 * All / To check / Checked, a name, a camera and dates, in one row. In a narrow window all but
 * the first fold away behind "Filters", which says how many are on.
 */
export function FilterBar({
  filters,
  onChange,
  onClear,
}: {
  filters: Filters
  onChange: (changes: Partial<Filters>) => void
  onClear: () => void
}) {
  const { state } = useStore()
  const cameras = useMemo(() => cameraChoices(state.sources, state.alerts), [state.sources, state.alerts])
  const [open, setOpen] = useState(() => narrowed(filters))
  const panel = useId()
  const count = filtersOn(filters)
  const dateClass = 'min-w-0 flex-1 bg-transparent outline-none'
  return (
    <search
      aria-label="Find sightings"
      className="flex flex-none flex-wrap items-center gap-2 lg:flex-nowrap lg:rounded-card lg:bg-card lg:p-2.5"
    >
      <Switcher compact label="Show" options={SHOW_OPTIONS} value={filters.show} onChange={(show) => onChange({ show })} className="flex-none" />
      <Button
        size="small"
        variant={open || count ? 'primary' : 'white'}
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen(!open)}
        className="ml-auto lg:hidden"
      >
        {count ? `Filters · ${count}` : 'Filters'}
      </Button>
      <div
        id={panel}
        className={cn('w-full flex-wrap gap-2.5 rounded-card bg-card p-3.5 lg:contents', open ? 'flex' : 'hidden')}
      >
        {filters.person && <OnePerson id={filters.person} onShowEveryone={() => onChange({ person: '' })} />}
        {(!filters.person || filters.name) && (
          <input
            type="search"
            aria-label="Name"
            placeholder="Name"
            value={filters.name}
            onChange={(e) => onChange({ name: e.target.value })}
            className={cn(fieldClass, wideClass, 'lg:max-xl:flex-[1_1_0]')}
          />
        )}
        <select
          aria-label="Camera"
          value={filters.camera}
          onChange={(e) => onChange({ camera: e.target.value })}
          className={cn(fieldClass, wideClass, 'cursor-pointer text-ellipsis lg:max-xl:flex-[1.3_1_0]')}
        >
          <option value="">All cameras</option>
          {cameras.map((c) => (
            <option key={c.id} value={c.id}>
              {c.removed ? `${c.name} (removed)` : c.name}
            </option>
          ))}
        </select>
        <DateField label="From">
          <input
            type="date"
            value={filters.from}
            max={filters.to || undefined}
            onChange={(e) => onChange({ from: e.target.value })}
            className={dateClass}
          />
        </DateField>
        <DateField label="To">
          <input
            type="date"
            value={filters.to}
            min={filters.from || undefined}
            onChange={(e) => onChange({ to: e.target.value })}
            className={dateClass}
          />
        </DateField>
        <Button size="small" disabled={!narrowed(filters) && filters.show === 'all'} onClick={onClear} className="flex-none lg:px-3 xl:px-4">
          Clear
        </Button>
      </div>
    </search>
  )
}

/** One person chosen on another page ("See all"), in the place of the name. */
function OnePerson({ id, onShowEveryone }: { id: string; onShowEveryone: () => void }) {
  const { state } = useStore()
  const sighting = state.alerts.find((a) => a.subject_id === id)
  const name = subjectById(state, id)?.name ?? (sighting ? sightingName(sighting, undefined) : 'one person')
  return (
    <p className={cn(fieldClass, wideClass, 'flex items-center gap-1 pr-0 lg:max-xl:flex-[1_1_0]')}>
      <span className="sr-only">Only </span>
      <span title={name} className="min-w-0 flex-1 truncate">
        {name}
      </span>
      <button
        type="button"
        aria-label="Show everyone"
        title="Show everyone"
        onClick={onShowEveryone}
        className="grid h-11 w-11 flex-none cursor-pointer place-items-center rounded-field text-quiet hover:text-ink"
      >
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 14 14" fill="none">
          <path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
      </button>
    </p>
  )
}

/** From Review's "were someone else": a choice with no field of its own, so it is always in sight. */
export function OnlySomeoneElse({ onShowAll }: { onShowAll: () => void }) {
  return (
    <p className="flex flex-none flex-wrap items-center gap-x-3 px-1">
      <span className="font-semibold">Only sightings answered “Someone else”</span>
      <Button size="small" variant="quietText" onClick={onShowAll}>
        Show all answers
      </Button>
    </p>
  )
}
