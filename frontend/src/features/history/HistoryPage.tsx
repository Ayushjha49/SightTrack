import { useMemo } from 'react'
import { Navigate, useParams, useSearchParams } from 'react-router-dom'

import { EmptyState } from '../../components/ui'
import { cn } from '../../lib/cn'
import { formatCount, plural } from '../../lib/format'
import { useIsPhone } from '../../lib/useIsPhone'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import { filterQuery, type Filters, matchesFilters, readFilters } from '../sightings/filters'
import { FilterBar, OnlySomeoneElse } from './FilterBar'
import { HistoryList } from './HistoryList'
import { OpenSighting, PhoneSighting } from './OpenSighting'

/** Every sighting, found by who, where, when and whether it was answered, with one of them open. */
export function HistoryPage() {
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
  const loading = state.backend === 'loading'

  // On a wide screen with nothing chosen, open the newest sighting in the list.
  if (!alertId && !isPhone && list.length > 0) {
    return <Navigate to={`/history/${list[0].id}${query}`} replace />
  }
  if (isPhone && alertId) {
    return <PhoneSighting key={alertId} alert={open} loading={loading} back={`/history${query}`} />
  }

  const nothing = !loading && state.alerts.length === 0
  return (
    <>
      <div className="flex min-h-[34px] flex-none flex-wrap items-baseline gap-x-3 md:-mb-1 md:min-h-11 md:items-center">
        <h1 className="text-greeting">History</h1>
        {!loading && !nothing && (
          <p aria-live="polite" aria-atomic="true" className="text-large text-quiet">
            {formatCount(list.length)} {plural(list.length, 'sighting', 'sightings')}
          </p>
        )}
      </div>
      {loading ? (
        <p className="text-large text-quiet">Loading…</p>
      ) : nothing ? (
        <EmptyState title="No sightings yet">
          When a camera sees someone you’ve added, the sighting appears here for you to check.
        </EmptyState>
      ) : (
        <>
          <FilterBar filters={filters} onChange={setFilters} onClear={clear} />
          {filters.answer === 'someone-else' && <OnlySomeoneElse onShowAll={() => setFilters({ answer: '' })} />}
          <div
            className={cn(
              'grid min-w-0 gap-2.5 md:gap-2',
              'md:grid-cols-[282px_minmax(0,1fr)] md:grid-rows-[520px_minmax(360px,auto)]',
              // Fills the rest of the window; each part scrolls by itself.
              'lg:min-h-[460px] lg:flex-1 lg:grid-cols-[276px_minmax(0,1fr)_262px] lg:grid-rows-[minmax(0,1fr)]',
              'xl:grid-cols-[356px_minmax(0,1fr)_290px] min-[87.5rem]:grid-cols-[420px_minmax(0,1fr)_310px]',
            )}
          >
            {/* A new key starts again at the first 50 whenever the choices change. */}
            <HistoryList key={query} list={list} openId={alertId} query={query} filters={filters} onClear={clear} />
            {!isPhone &&
              (open ? (
                <OpenSighting key={open.id} alert={open} back={`/history${query}`} />
              ) : (
                <p role="status" className="rounded-card bg-card p-[26px] text-large text-quiet md:row-span-2 lg:col-span-2 lg:row-span-1">
                  {alertId ? 'This sighting is no longer here. Choose another from the list.' : 'Choose a sighting from the list.'}
                </p>
              ))}
          </div>
        </>
      )}
    </>
  )
}
