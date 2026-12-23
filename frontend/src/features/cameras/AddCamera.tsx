import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../../api/client'
import type { CameraDevice, Recording, Source } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Button, Card, Field, Note, Select, Switcher, TextInput } from '../../components/ui'
import { durationWords } from '../../lib/format'
import { useStore } from '../../state/context'
import { withoutLogin } from './words'

type Kind = 'computer' | 'network' | 'video'

/** The in-page panel behind "Add a camera". */
export function AddCamera({ onAdded, onClose }: { onAdded: (source: Source) => void; onClose: () => void }) {
  const [kind, setKind] = useState<Kind>('network')
  const [error, setError] = useState('')
  const { actions } = useStore()

  const add = async (sourceKind: Source['kind'], target: string, name: string) => {
    setError('')
    try {
      onAdded(await actions.sources.add(sourceKind, target, name))
    } catch (e) {
      setError(withoutLogin(e instanceof Error ? e.message : String(e)))
    }
  }

  return (
    <Card label="Add a camera" className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-subheading">Add a camera</h2>
        <Button variant="text" onClick={onClose}>
          Close
        </Button>
      </div>
      <Switcher<Kind>
        label="What kind of camera?"
        value={kind}
        onChange={(k) => {
          setKind(k)
          setError('')
        }}
        options={[
          { value: 'network', label: 'A network camera' },
          { value: 'computer', label: 'This computer’s camera' },
          { value: 'video', label: 'A recorded video' },
        ]}
        className="self-start"
      />
      {kind === 'computer' && <ComputerCamera onAdd={add} />}
      {kind === 'network' && <NetworkCamera onAdd={add} />}
      {kind === 'video' && <RecordedVideo onAdd={add} />}
      {error && (
        <Note tone="soft" live>
          The camera was not added: {error}
        </Note>
      )}
    </Card>
  )
}

type OnAdd = (kind: Source['kind'], target: string, name: string) => Promise<void>

function ComputerCamera({ onAdd }: { onAdd: OnAdd }) {
  const { state } = useStore()
  const [devices, setDevices] = useState<CameraDevice[] | null>(null)
  const connected = state.sources.find((s) => s.kind === 'live')

  useEffect(() => {
    // Only lists the cameras by name; nothing is switched on until one is chosen.
    // Virtual cameras (from video-call apps) show other video, so only real ones are offered.
    api.cameras().then(
      (all) => setDevices(all.filter((d) => !d.virtual)),
      () => setDevices([]),
    )
  }, [])

  if (connected)
    return (
      <p className="text-quiet">
        {connected.name} is already added. To use a different camera on this computer, remove that one first.
      </p>
    )
  if (devices === null) return <p className="text-quiet">Looking for cameras…</p>
  if (devices.length === 0) return <p className="text-quiet">No camera was found on this computer.</p>
  return (
    <div className="flex flex-col gap-2">
      <p className="text-quiet">Choose a camera to switch it on. The computer may ask for permission the first time.</p>
      {devices.map((d) => (
        <Button
          key={d.index}
          className="justify-between text-left"
          onClick={() => void onAdd('live', String(d.index), d.built_in ? 'This computer’s camera' : d.name)}
        >
          <span className="min-w-0 truncate">{d.name}</span>
          <span className="flex-none font-normal text-quiet">
            {d.built_in ? 'Built into this computer' : `Camera ${d.index + 1}`}
          </span>
        </Button>
      ))}
    </div>
  )
}

/** Stream paths for each brand; the channel is the camera's number on a recorder (1 for a single camera). */
const BRANDS: Record<string, { label: string; path: (channel: number, smooth: boolean) => string }> = {
  hikvision: {
    label: 'Hikvision or HiLook',
    path: (ch, smooth) => `/Streaming/Channels/${ch}0${smooth ? 2 : 1}`,
  },
  dahua: {
    label: 'Dahua or CP Plus',
    path: (ch, smooth) => `/cam/realmonitor?channel=${ch}&subtype=${smooth ? 1 : 0}`,
  },
}

/** rtsp://user:pass@ip:port/path with the login encoded (passwords often contain @). */
function withLogin(address: string, user: string, password: string): string {
  if (!user) return address
  const login = `${encodeURIComponent(user)}:${encodeURIComponent(password)}@`
  const [scheme, rest] = address.split('://')
  return rest === undefined ? address : `${scheme}://${login}${rest}`
}

function NetworkCamera({ onAdd }: { onAdd: OnAdd }) {
  const [mode, setMode] = useState<'cctv' | 'address'>('cctv')
  const [form, setForm] = useState({
    brand: 'hikvision',
    ip: '',
    port: '554',
    user: 'admin',
    password: '',
    channel: '1',
    smooth: true,
    address: '',
    name: '',
  })
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }))
  const ready = mode === 'cctv' ? form.ip.trim() !== '' : /^\w+:\/\/\S+$/.test(form.address.trim())
  const typedLogin = mode === 'address' && /:\/\/[^/\s]*@/.test(form.address)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!ready || typedLogin) return
    const target =
      mode === 'cctv'
        ? withLogin(
            `rtsp://${form.ip.trim()}:${form.port.trim() || '554'}${BRANDS[form.brand].path(Math.max(1, Number(form.channel) || 1), form.smooth)}`,
            form.user.trim(),
            form.password,
          )
        : withLogin(form.address.trim(), form.user.trim(), form.password)
    setBusy(true)
    await onAdd('network', target, form.name.trim())
    setBusy(false)
  }

  const login = (
    <>
      <Field label="Username" hint={mode === 'cctv' ? 'The camera’s own login, often admin. Not the phone app account.' : 'Leave empty if there is none.'}>
        <TextInput value={form.user} onChange={(e) => set({ user: e.target.value })} autoComplete="off" />
      </Field>
      <Field label="Password">
        <TextInput type="password" value={form.password} onChange={(e) => set({ password: e.target.value })} autoComplete="new-password" />
      </Field>
    </>
  )

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <Switcher
        label="How does it connect?"
        value={mode}
        onChange={(m) => {
          setMode(m)
          set({ user: m === 'cctv' ? 'admin' : '', password: '' })
        }}
        options={[
          { value: 'cctv', label: 'CCTV camera' },
          { value: 'address', label: 'Phone or stream address' },
        ]}
        className="self-start"
      />
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(240px,100%),1fr))] gap-4">
        {mode === 'cctv' ? (
          <>
            <Field label="Brand">
              <Select value={form.brand} onChange={(e) => set({ brand: e.target.value })}>
                {Object.entries(BRANDS).map(([key, b]) => (
                  <option key={key} value={key}>
                    {b.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Camera’s address on your network" hint="For example 192.168.1.64">
              <TextInput value={form.ip} onChange={(e) => set({ ip: e.target.value })} inputMode="decimal" autoComplete="off" />
            </Field>
            <Field label="Port" hint="Usually 554.">
              <TextInput value={form.port} onChange={(e) => set({ port: e.target.value })} inputMode="numeric" />
            </Field>
            {login}
            <Field label="Camera number" hint="Its number on the recorder. 1 if it is a single camera.">
              <TextInput type="number" min={1} value={form.channel} onChange={(e) => set({ channel: e.target.value })} />
            </Field>
            <Field label="Picture">
              <Select value={form.smooth ? 'smooth' : 'full'} onChange={(e) => set({ smooth: e.target.value === 'smooth' })}>
                <option value="smooth">Smoother, uses less network</option>
                <option value="full">Full detail</option>
              </Select>
            </Field>
          </>
        ) : (
          <>
            <Field
              label="Stream address"
              hint="For a phone with the IP Webcam app: start the server in the app and use the address it shows, followed by /video."
              className="sm:col-span-2"
            >
              <TextInput
                value={form.address}
                onChange={(e) => set({ address: e.target.value })}
                placeholder="http://192.168.1.12:8080/video"
                autoComplete="off"
              />
            </Field>
            {login}
          </>
        )}
        <Field label="Name" hint="Shown on screens and in sightings.">
          <TextInput value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="For example: Back gate" maxLength={60} />
        </Field>
      </div>
      {typedLogin && (
        <Note tone="soft">Take the username and password out of the address and put them in the boxes instead.</Note>
      )}
      <p className="text-quiet">The camera and this computer must be on the same network.</p>
      <Button type="submit" variant="primary" disabled={!ready || typedLogin || busy} className="self-start">
        {busy ? 'Connecting…' : 'Connect'}
      </Button>
    </form>
  )
}

function RecordedVideo({ onAdd }: { onAdd: OnAdd }) {
  const { state, actions } = useStore()
  const [deleting, setDeleting] = useState<Recording | null>(null)

  if (state.recordings.length === 0) {
    return (
      <p className="text-quiet">
        No videos yet. Add one on the <Link to="/search" className="font-semibold text-ink underline">Search</Link> page.
      </p>
    )
  }
  return (
    <div className="flex flex-col gap-2">
      <p className="text-quiet">The video plays once, as if it were a live camera.</p>
      <ul className="flex flex-col">
        {state.recordings.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-second py-2 first:border-t-0">
            <span className="min-w-0 flex-1">
              <strong className="block truncate font-semibold">{r.name}</strong>
              <span className={r.available ? 'text-quiet' : 'font-semibold text-attention-ink'}>
                {r.available ? durationWords(r.duration_s) : 'File missing'}
              </span>
            </span>
            <span className="flex gap-1.5">
              <Button size="small" variant="primary" disabled={!r.available} onClick={() => void onAdd('replay', r.id, '')}>
                Play
              </Button>
              <Button size="small" onClick={() => setDeleting(r)} aria-label={`Delete ${r.name}`}>
                Delete
              </Button>
            </span>
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting?.name ?? 'this video'}?`}
        confirmLabel="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          const id = deleting?.id
          setDeleting(null)
          if (id) void actions.deleteRecording(id).catch(() => undefined)
        }}
      >
        The uploaded video and everything found in it for searches are deleted. If it is playing as a camera, it stops.
      </ConfirmDialog>
    </div>
  )
}
