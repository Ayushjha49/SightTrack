import { useEffect, useState, type ReactNode } from 'react'
import { Navigate, NavLink, useNavigate, useParams } from 'react-router-dom'

import { api } from '../../api/client'
import type { Calibration, ModelName } from '../../api/types'
import { Disclosure, Field, Note, PageTitle, Select, Switcher } from '../../components/ui'
import { cn } from '../../lib/cn'
import { formatCount } from '../../lib/format'
import { FALSE_ALARM_OPTIONS, falseAlarmLabel, MODEL_LABELS } from '../../lib/matching'
import { SCORE_MEANING, scoreTexts } from '../../lib/score'
import { useIsOwner, useStore } from '../../state/context'
import { ActivityLog } from '../log/ActivityLog'
import { PeopleWhoCanSignIn } from './Accounts'
import { AlertSettings } from './AlertSettings'
import { BackupSettings } from './BackupSettings'
import { SETTINGS_SECTIONS, type SettingsSection } from './sections'
import { StoredImages } from './StoredImages'

const MODELS: ModelName[] = ['arcface_r50', 'sface', 'adaface_ir101']
const BINS = 28

function SettingsCard({ title, children, className }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={cn('min-w-0 rounded-card bg-card p-[26px] max-md:px-5', className)}>
      {title && <h3 className="mb-1.5 text-subheading">{title}</h3>}
      {children}
    </section>
  )
}

/**
 * Settings, one section at a time, each at its own address (/settings/alerts and so on).
 * A list on the left, or a dropdown on a phone. Staff see only the sections they may use.
 */
export function SettingsPage() {
  const { section = '' } = useParams()
  const owner = useIsOwner()
  const navigate = useNavigate()
  const sections = SETTINGS_SECTIONS.filter((s) => owner || !s.ownersOnly)
  const shown = SETTINGS_SECTIONS.find((s) => s.path === section)
  if (!shown) return <Navigate to="/settings/alerts" replace />

  return (
    <div className="flex flex-col gap-6">
      <PageTitle title="Settings" />
      <div className="grid items-start gap-x-10 gap-y-5 md:grid-cols-[220px_minmax(0,1fr)]">
        <nav aria-label="Settings sections" className="hidden flex-col md:flex">
          {sections.map((s) => (
            <NavLink
              key={s.path}
              to={`/settings/${s.path}`}
              className={({ isActive }) =>
                cn(
                  'flex min-h-[48px] items-center rounded-photo px-4',
                  isActive ? 'bg-card font-semibold text-ink' : 'text-quiet hover:text-ink',
                )
              }
            >
              {s.label}
            </NavLink>
          ))}
        </nav>
        <Field label="Section" className="md:hidden">
          <Select value={shown.path} onChange={(e) => navigate(`/settings/${e.target.value}`)}>
            {/* Staff who open an owner section by its address: the dropdown says where they
                are, and choosing any of their own sections works. */}
            {!sections.includes(shown) && (
              <option value={shown.path} disabled>
                {shown.label} (owners only)
              </option>
            )}
            {sections.map((s) => (
              <option key={s.path} value={s.path}>
                {s.label}
              </option>
            ))}
          </Select>
        </Field>
        <div className="flex min-w-0 flex-col gap-4">
          <h2 className="text-heading">{shown.label}</h2>
          {shown.ownersOnly && !owner ? (
            <p>Only an owner can change these. Ask an owner of SightTrack if something here needs changing.</p>
          ) : (
            <SectionContent section={shown.path} />
          )}
        </div>
      </div>
    </div>
  )
}

function SectionContent({ section }: { section: SettingsSection }) {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const [error, setError] = useState('')
  const change = async (changes: Parameters<typeof actions.updateSettings>[0]) => {
    setError('')
    try {
      await actions.updateSettings(changes)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }
  const problem = error && (
    <Note tone="soft" live>
      The change was not saved: {error}
    </Note>
  )

  switch (section) {
    case 'alerts':
      return (
        <SettingsCard>
          <AlertSettings />
        </SettingsCard>
      )
    case 'matching':
      return (
        <>
          <Matching onChange={change} />
          {problem}
        </>
      )
    case 'pictures':
      return (
        <>
          <SettingsCard>
            <StoredImages system={state.system} owner={owner} onChange={(changes) => void change(changes)} />
          </SettingsCard>
          {problem}
        </>
      )
    case 'backups':
      return (
        <SettingsCard>
          <BackupSettings />
        </SettingsCard>
      )
    case 'people':
      return (
        <SettingsCard>
          <PeopleWhoCanSignIn />
        </SettingsCard>
      )
    case 'log':
      return <ActivityLog />
  }
}

/** Owners: how careful matching is, and the advanced settings under it. */
function Matching({ onChange }: { onChange: (changes: { target_fpir?: number; model?: ModelName; quality_gate?: number }) => Promise<void> }) {
  const { state } = useStore()
  const system = state.system
  const [calibration, setCalibration] = useState<Calibration | null>(null)

  useEffect(() => {
    api.calibration().then(setCalibration, () => setCalibration(null))
  }, [system?.model, system?.target_fpir, system?.quality_gate])

  const currentLevel = system
    ? (FALSE_ALARM_OPTIONS.find((o) => Math.abs(o.fpir - system.target_fpir) < 1e-9)?.key ?? null)
    : null
  const provisional = system?.threshold_source === 'provisional'
  const anyTested = (calibration?.calibrations.length ?? 0) > 0

  return (
    <>
      <SettingsCard title="How careful should matching be?">
        <p className="mb-4 text-quiet">Stricter means fewer wrong alerts, but more missed people.</p>
        {system ? (
          <>
            <Switcher
              wide
              label="How careful matching should be"
              value={currentLevel}
              onChange={(key) => {
                const option = FALSE_ALARM_OPTIONS.find((o) => o.key === key)
                if (option) void onChange({ target_fpir: option.fpir })
              }}
              options={FALSE_ALARM_OPTIONS.map((o) => ({ value: o.key, label: o.name }))}
            />
            <p className="mt-3 text-quiet">
              {currentLevel
                ? `About ${falseAlarmLabel(system.target_fpir)} searches for someone who isn’t there gives a wrong alert.`
                : `Currently set to ${falseAlarmLabel(system.target_fpir)} wrong alerts.`}
            </p>
            {provisional && (
              <Note tone="soft" className="mt-4">
                {anyTested
                  ? 'This level hasn’t been tested on your cameras yet, so it uses a standard setting.'
                  : 'Not tested on your cameras yet, so all three currently behave the same.'}
              </Note>
            )}
          </>
        ) : (
          <p className="text-quiet">Loading…</p>
        )}
      </SettingsCard>
      <SettingsCard title="The match score">
        <p>
          {SCORE_MEANING}
          {system && ` A sighting needs ${scoreTexts(system.threshold, system.threshold).needed} or more now.`}
        </p>
      </SettingsCard>
      <SettingsCard>
        <Disclosure summary={<span className="text-subheading font-medium">Advanced</span>}>
          {system && <Advanced calibration={calibration} onChange={onChange} />}
        </Disclosure>
        <p className="mt-1.5 text-quiet">Matching engine, match level and face quality. Most people never need these.</p>
      </SettingsCard>
    </>
  )
}

function Advanced({
  calibration,
  onChange,
}: {
  calibration: Calibration | null
  onChange: (changes: { model?: ModelName; quality_gate?: number }) => Promise<void>
}) {
  const { state } = useStore()
  const system = state.system!
  const [gate, setGate] = useState<number | null>(null)
  const gateValue = gate ?? Math.round(system.quality_gate * 100)
  const saveGate = () => {
    if (gate !== null) void onChange({ quality_gate: gate / 100 }).then(() => setGate(null))
  }

  return (
    <div className="flex flex-col gap-6">
      <fieldset className="min-w-0">
        <legend className="mb-2 font-semibold">Face matching engine</legend>
        <div className="flex flex-col gap-1">
          {MODELS.map((model) => {
            const installed = system.models_installed[model]
            return (
              <label
                key={model}
                className={cn(
                  'flex min-h-[44px] items-start gap-3 py-1.5',
                  installed ? 'cursor-pointer' : 'cursor-not-allowed text-quiet',
                )}
              >
                <input
                  type="radio"
                  name="model"
                  className="mt-0.5 h-6 w-6 flex-none cursor-pointer disabled:cursor-not-allowed"
                  checked={system.model === model}
                  disabled={!installed}
                  onChange={() => void onChange({ model })}
                />
                <span className="min-w-0">
                  <span className="block font-semibold">
                    {MODEL_LABELS[model].name}
                    {installed ? '' : ', not installed'}
                  </span>
                  <span className="block text-quiet">{MODEL_LABELS[model].description}</span>
                </span>
              </label>
            )
          })}
        </div>
        <p className="mt-2 text-quiet">Changing the engine prepares everyone you’ve added again from their saved photo.</p>
      </fieldset>

      <div>
        <h3 className="font-semibold">Match level</h3>
        <p>
          {system.threshold.toFixed(3)},{' '}
          {system.threshold_source === 'provisional' ? 'a standard setting, not yet tested on your cameras' : 'tested on your cameras'}
        </p>
        <p className="text-quiet">A sighting is made when a face is at least this similar to a saved photo.</p>
      </div>

      <div>
        <label htmlFor="quality-gate" className="flex flex-wrap justify-between gap-2 font-semibold">
          <span>Minimum face quality</span>
          <span>{gateValue}%</span>
        </label>
        <input
          id="quality-gate"
          type="range"
          min={0}
          max={100}
          value={gateValue}
          onChange={(e) => setGate(Number(e.target.value))}
          onPointerUp={saveGate}
          onKeyUp={saveGate}
          onBlur={saveGate}
          className="mt-2 h-11 w-full cursor-pointer accent-ink"
        />
        <p className="text-quiet">Faces less clear than this are skipped and never compared.</p>
      </div>

      <StrangerScores calibration={calibration} threshold={system.threshold} rate={falseAlarmLabel(system.target_fpir)} />
    </div>
  )
}

function StrangerScores({ calibration, threshold, rate }: { calibration: Calibration | null; threshold: number; rate: string }) {
  const scores = calibration?.non_mated_scores ?? []
  if (scores.length === 0) {
    return (
      <div>
        <h3 className="font-semibold">How strangers score</h3>
        <p className="text-quiet">
          This chart appears once matching has been tested on your cameras. It shows how similar the faces of different
          people score, and where the match level cuts them off.
        </p>
      </div>
    )
  }

  const min = Math.min(...scores, threshold) - 0.02
  const max = Math.max(...scores, threshold) + 0.02
  const width = (max - min) / BINS
  const counts = Array.from({ length: BINS }, (_, i) =>
    scores.filter((s) => s >= min + i * width && s < min + (i + 1) * width).length,
  )
  const peak = Math.max(...counts, 1)
  const percent = (value: number) => ((value - min) / (max - min)) * 100
  const searches = calibration?.calibrations[0]?.non_mated_searches ?? scores.length

  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="font-semibold">How strangers score</figcaption>
      <div
        role="img"
        aria-label={`Bar chart of ${formatCount(scores.length)} similarity scores between different people, with the match level at ${threshold.toFixed(2)}`}
        className="relative mt-6 h-[220px] border-b border-l border-field"
      >
        <div className="absolute inset-0 flex items-end gap-0.5 px-0.5">
          {counts.map((count, i) => (
            <span
              key={i}
              className={cn('flex-1', min + (i + 0.5) * width >= threshold ? 'bg-ink' : 'bg-field')}
              style={{ height: `${Math.max(1, (count / peak) * 96)}%` }}
            />
          ))}
        </div>
        <div className="absolute -top-6 bottom-0 w-0.5 bg-ink" style={{ left: `${percent(threshold)}%` }}>
          <span
            className={cn(
              'absolute top-0 text-small font-semibold whitespace-nowrap',
              percent(threshold) > 60 ? 'right-1.5' : 'left-1.5',
            )}
          >
            Match level {threshold.toFixed(2)}
          </span>
        </div>
      </div>
      <div className="flex justify-between text-small text-quiet">
        <span>{min.toFixed(2)}</span>
        <span>{((min + max) / 2).toFixed(2)}</span>
        <span>{max.toFixed(2)}</span>
      </div>
      <p className="text-quiet">
        Each bar counts similarity scores between faces of different people ({formatCount(searches)} searches). Only the
        dark bars to the right of the line would give a wrong alert, about {rate}. A higher match level means fewer wrong
        alerts but more missed sightings.
      </p>
    </figure>
  )
}
