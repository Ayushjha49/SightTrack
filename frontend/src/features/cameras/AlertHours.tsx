import { useState, type FormEvent } from 'react'

import type { Source } from '../../api/types'
import { Button, Field, Switcher, TextInput } from '../../components/ui'
import { cn } from '../../lib/cn'
import { useStore } from '../../state/context'
import { clockWords, DAYS, QUIET_EXPLAINED, WEEKDAYS } from './hours'

type Mode = 'always' | 'chosen'

export function AlertHoursForm({ source, onDone }: { source: Source; onDone: () => void }) {
  const { actions } = useStore()
  const saved = source.alert_hours
  const [mode, setMode] = useState<Mode>(saved ? 'chosen' : 'always')
  const [days, setDays] = useState<number[]>(saved?.days ?? WEEKDAYS)
  const [start, setStart] = useState(saved?.start ?? '08:00')
  const [end, setEnd] = useState(saved?.end ?? '18:00')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  // The same checks as the server, so the answer comes straight away.
  const mistake =
    mode === 'always'
      ? ''
      : days.length === 0
        ? 'Choose at least one day.'
        : !start || !end
          ? 'Give a start and an end time.'
          : start === end
            ? 'The start and end times are the same. Choose different times, or “Always”.'
            : ''
  const overnight = mode === 'chosen' && start && end && end < start

  const toggle = (day: number) =>
    setDays((now) => (now.includes(day) ? now.filter((d) => d !== day) : [...now, day].sort((a, b) => a - b)))

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (mistake) return
    setBusy(true)
    setProblem('')
    try {
      await actions.sources.alertHours(source.id, mode === 'always' ? null : { days, start, end })
      onDone()
    } catch (error) {
      setProblem(`Not saved: ${error instanceof Error ? error.message : String(error)}`)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex max-w-[560px] flex-col gap-4" aria-label={`Alert hours for ${source.name}`}>
      <div className="flex flex-col gap-1.5">
        <h3 className="font-semibold">When should new sightings from {source.name} ring?</h3>
        <Switcher
          label="Alert hours"
          className="self-start"
          value={mode}
          onChange={setMode}
          options={[
            { value: 'always', label: 'Always' },
            { value: 'chosen', label: 'Chosen hours' },
          ]}
        />
      </div>

      {mode === 'chosen' && (
        <>
          <fieldset className="flex flex-col gap-1.5">
            <legend className="mb-1.5 font-semibold">Days</legend>
            <div className="flex flex-wrap gap-2">
              {DAYS.map((name, day) => {
                const on = days.includes(day)
                return (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={on}
                    aria-label={name}
                    onClick={() => toggle(day)}
                    className={cn(
                      'min-h-[44px] min-w-[52px] cursor-pointer rounded-button px-3 font-semibold transition-colors',
                      on ? 'bg-ink text-card' : 'bg-second text-ink hover:bg-switcher',
                    )}
                  >
                    {name.slice(0, 3)}
                  </button>
                )
              })}
            </div>
          </fieldset>
          <div className="flex flex-wrap gap-3">
            <Field label="From" className="w-[150px]">
              <TextInput type="time" value={start} onChange={(e) => setStart(e.target.value)} required />
            </Field>
            <Field label="To" className="w-[150px]">
              <TextInput type="time" value={end} onChange={(e) => setEnd(e.target.value)} required />
            </Field>
          </div>
          {overnight && (
            <p className="text-quiet">
              These hours go past midnight. They belong to the day they start: Friday chosen means Friday{' '}
              {clockWords(start)} to Saturday {clockWords(end)}.
            </p>
          )}
        </>
      )}

      <p className="text-quiet">{QUIET_EXPLAINED}</p>
      {mistake && <p className="font-semibold text-attention-ink">{mistake}</p>}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={Boolean(mistake) || busy}>
          {busy ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onDone} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
