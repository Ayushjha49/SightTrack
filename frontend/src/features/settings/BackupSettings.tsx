import { useState, type FormEvent } from 'react'

import { api } from '../../api/client'
import type { BackupStatus } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Button, Field, Note, TextInput } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { fullDateTime } from '../../lib/format'
import { useBackupStatus } from './useBackupStatus'

const PASSWORD_MIN = 10

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function sizeWords(bytes: number): string {
  if (bytes < 1000) return `${bytes} bytes`
  if (bytes < 1e6) return `${(bytes / 1e3).toFixed(1)} KB`
  if (bytes < 1e9) return `${(bytes / 1e6).toFixed(1)} MB`
  return `${(bytes / 1e9).toFixed(1)} GB`
}

const FILEVAULT_WORDS: Record<BackupStatus['filevault'], string> = {
  on: 'FileVault is on, so the disk of this Mac is encrypted.',
  off: `FileVault is off, so anyone who gets this Mac’s disk can read ${APP_NAME}’s data. Turn it on in System Settings › Privacy & Security.`,
  unknown: `${APP_NAME} can’t tell whether this computer’s disk is encrypted (FileVault).`,
}

/** Owners: encrypted backups to a folder, ideally on another drive. */
export function BackupSettings() {
  const { status, setStatus, problem: loadProblem, load } = useBackupStatus()
  const [changing, setChanging] = useState(false)
  const [problem, setProblem] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [busy, setBusy] = useState(false)

  const run = async (call: () => Promise<BackupStatus>) => {
    setBusy(true)
    setProblem('')
    try {
      setStatus(await call())
      return true
    } catch (error) {
      setProblem(message(error))
      void load()
      return false
    } finally {
      setBusy(false)
    }
  }

  if (!status) return <p className="text-quiet">{loadProblem ? `Couldn’t load: ${loadProblem}` : 'Loading…'}</p>

  const last = status.last_success
  return (
    <div className="flex flex-col gap-4">
      <p className="text-quiet">
        A backup is one encrypted file with the people, their photos, the sightings and their photos, the cameras and
        the settings. {status.left_out} A backup is made once a day, and the newest {status.keep} are kept.
      </p>

      {status.enabled && !changing ? (
        <>
          <div>
            <p>
              <span className="font-semibold">Saved in</span>{' '}
              <span className="[overflow-wrap:anywhere]">{status.folder}</span>
            </p>
            <p>
              <span className="font-semibold">Last good backup:</span>{' '}
              {last ? `${fullDateTime(last.at)}, ${sizeWords(last.size)}` : 'none yet'}
            </p>
            <p className="text-quiet">
              {status.files.length === 1 ? 'One backup' : `${status.files.length} backups`} in the folder.
            </p>
          </div>
          {status.running && (
            <Note tone="soft" live>
              Making a backup… Cameras and alerts go on meanwhile.
            </Note>
          )}
          {status.last_failure && !status.running && (
            <Note tone="soft" live className="[overflow-wrap:anywhere]">
              The last backup didn’t work ({fullDateTime(status.last_failure.at)}): {status.last_failure.reason}
            </Note>
          )}
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy || status.running} onClick={() => void run(() => api.backUpNow())}>
              {status.running ? 'Backing up…' : 'Back up now'}
            </Button>
            <Button onClick={() => setChanging(true)}>Change folder or password</Button>
          </div>
          <p className="text-quiet">
            Someone you remove from {APP_NAME} stays in the backups made before, until those are replaced by newer ones
            or deleted.
          </p>
          <Button variant="text" className="self-start" onClick={() => setDeleting(true)} disabled={busy}>
            Delete all backups
          </Button>
          <p className="text-quiet">
            To restore a backup, stop {APP_NAME} and run “uv run spyderweb backups restore” followed by the file’s path.
            It asks for the backup password and keeps the current data beside the restored data.
          </p>
        </>
      ) : (
        <TurnOn
          changing={status.enabled}
          onCancel={status.enabled ? () => setChanging(false) : undefined}
          onSave={async (folder, password, again) => {
            const saved = await run(() => api.enableBackups(folder, password, again))
            if (saved) setChanging(false)
            return saved
          }}
          busy={busy}
        />
      )}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <p className="text-quiet">{FILEVAULT_WORDS[status.filevault]}</p>

      <ConfirmDialog
        open={deleting}
        title="Delete all backups?"
        confirmLabel={busy ? 'Deleting…' : 'Delete all backups'}
        busy={busy}
        onCancel={() => setDeleting(false)}
        onConfirm={() => void run(() => api.deleteBackups()).then(() => setDeleting(false))}
      >
        Every backup {APP_NAME} made in {status.folder} is deleted, and can’t be brought back. Other files in the folder
        are left alone. Backups go on once a day afterwards.
      </ConfirmDialog>
    </div>
  )
}

function TurnOn({
  changing,
  onSave,
  onCancel,
  busy,
}: {
  changing: boolean
  onSave: (folder: string, password: string, again: string) => Promise<boolean>
  onCancel?: () => void
  busy: boolean
}) {
  const [folder, setFolder] = useState('')
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!folder.trim()) return setProblem('Choose a folder for the backups.')
    if (password.length < PASSWORD_MIN)
      return setProblem(`Use a backup password of at least ${PASSWORD_MIN} characters.`)
    if (password !== again) return setProblem('The two passwords are different. Type the same password twice.')
    setProblem('')
    if (await onSave(folder, password, again)) {
      setPassword('')
      setAgain('')
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="flex max-w-[560px] flex-col gap-4" aria-label="Turn on backups">
      <Field
        label="Folder for the backups"
        hint="The whole path, for example /Volumes/Backup Drive/SightTrack. Not inside SightTrack’s data folder."
      >
        <TextInput autoComplete="off" spellCheck={false} value={folder} onChange={(e) => setFolder(e.target.value)} />
      </Field>
      <Field label="Backup password" hint={`At least ${PASSWORD_MIN} characters. Not your sign-in password.`}>
        <TextInput
          type="password"
          autoComplete="new-password"
          maxLength={200}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </Field>
      <Field label="Backup password again">
        <TextInput
          type="password"
          autoComplete="new-password"
          maxLength={200}
          value={again}
          onChange={(e) => setAgain(e.target.value)}
        />
      </Field>
      <Note tone="soft">
        <strong className="font-semibold">If you forget this password, nobody can open your backups.</strong>
        <span className="block">
          {APP_NAME} doesn’t keep it. Write it down and keep it somewhere safe.
          {changing && ' Backups made before still need the old password.'}
        </span>
      </Note>
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? 'Saving…' : changing ? 'Save and back up' : 'Turn on backups'}
        </Button>
        {onCancel && (
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}
