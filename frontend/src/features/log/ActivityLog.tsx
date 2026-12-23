import { useEffect, useState } from 'react'

import { api } from '../../api/client'
import type { AuditEntry } from '../../api/types'
import { Button, EmptyState, Note, Switcher } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { formatCount, fullDateTime, plural } from '../../lib/format'
import { useStore } from '../../state/context'
import { actionWords, detailWords, inFilter, LOG_FILTERS, personWords, whoWords } from './words'

/** The activity log, shown as a section of Settings (owners only). */
export function ActivityLog() {
  const { state } = useStore()
  const [entries, setEntries] = useState<AuditEntry[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [filter, setFilter] = useState('All')
  const [attempt, setAttempt] = useState(0)
  // Load again whenever something that writes to the log happens.
  const version = `${state.alerts.map((a) => a.status).join()}|${state.subjects.length}|${state.recordings.length}|${state.sources.length}|${Object.keys(state.scans).length}|${state.system?.model}|${state.system?.target_fpir}|${state.system?.quality_gate}`

  useEffect(() => {
    api.audit().then(
      (list) => {
        setEntries(list)
        setFailed(false)
      },
      () => setFailed(true),
    )
  }, [version, attempt])

  const rows = (entries ?? []).filter((r) => inFilter(r.action, filter))

  return (
    <div className="flex flex-col gap-6">
      <p className="max-w-[70ch] text-quiet">
        Everything that was done, when, and under whose name. Entries can’t be edited or deleted. Things {APP_NAME} did
        by itself, such as noticing a new sighting, show “{APP_NAME} (automatic)”.
      </p>

      <Switcher
        label="Show"
        value={filter}
        onChange={setFilter}
        options={LOG_FILTERS.map((f) => ({ value: f.value, label: f.label }))}
        className="self-start"
      />

      {failed && (
        <Note tone="soft" live action={<Button size="small" variant="white" onClick={() => setAttempt((n) => n + 1)}>Try again</Button>}>
          The log could not be loaded.
        </Note>
      )}

      {entries === null && !failed ? (
        <p className="text-quiet">Loading…</p>
      ) : rows.length === 0 ? (
        entries !== null && (
          <EmptyState title="Nothing here yet">
            {filter === 'All' ? 'Nothing has been done yet.' : 'Nothing of this kind has been done yet.'}
          </EmptyState>
        )
      ) : (
        <section aria-label="Log entries" className="rounded-card bg-card p-[26px] max-md:px-5">
          <p className="mb-3 text-quiet">
            {formatCount(rows.length)} {plural(rows.length, 'entry', 'entries')}, newest first
          </p>
          <table className="w-full border-collapse text-left max-md:hidden">
            <thead className="text-quiet">
              <tr>
                <th scope="col" className="w-[190px] py-2 pr-4 font-normal">When</th>
                <th scope="col" className="w-[180px] py-2 pr-4 font-normal">Who</th>
                <th scope="col" className="w-[210px] py-2 pr-4 font-normal">What</th>
                <th scope="col" className="w-[170px] py-2 pr-4 font-normal">Person</th>
                <th scope="col" className="py-2 font-normal">Details</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.time}-${i}`} className="border-t border-second align-top">
                  <td className="py-2.5 pr-4 text-quiet">{fullDateTime(r.time)}</td>
                  <td className="py-2.5 pr-4 [overflow-wrap:anywhere]">{whoWords(r.operator)}</td>
                  <td className="py-2.5 pr-4 font-semibold">{actionWords(r.action)}</td>
                  <td className="py-2.5 pr-4 [overflow-wrap:anywhere]">{personWords(r.subject, state.subjects)}</td>
                  <td className="py-2.5 [overflow-wrap:anywhere] text-quiet">{detailWords(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ol className="flex flex-col md:hidden">
            {rows.map((r, i) => {
              const person = personWords(r.subject, state.subjects)
              const detail = detailWords(r)
              return (
                <li key={`${r.time}-${i}`} className="border-t border-second py-3 first:border-t-0 [overflow-wrap:anywhere]">
                  <p className="font-semibold">
                    {actionWords(r.action)}
                    {person ? `: ${person}` : ''}
                  </p>
                  {detail && <p className="text-quiet">{detail}</p>}
                  <p className="text-quiet">
                    {fullDateTime(r.time)}, {whoWords(r.operator)}
                  </p>
                </li>
              )
            })}
          </ol>
        </section>
      )}
    </div>
  )
}
