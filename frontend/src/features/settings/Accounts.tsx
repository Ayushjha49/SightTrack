import { useCallback, useEffect, useId, useState, type FormEvent, type ReactNode } from 'react'

import { api } from '../../api/client'
import type { AccountDetails, Role } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Button, Field, Note, Select, TextInput } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { shortDate } from '../../lib/format'
import { useStore } from '../../state/context'

const NAME_LIMIT = 40
const PASSWORD_LIMIT = 200
const PASSWORD_MIN = 10

const ROLE_WORDS: Record<Role, string> = {
  owner: 'Owner: can do everything',
  staff: 'Staff: checks sightings, searches video and uses Quick look',
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

/** The same password twice, checked on the page before it is sent. */
function passwordProblem(password: string, again: string): string {
  if (password.length < PASSWORD_MIN) return `Use a password of at least ${PASSWORD_MIN} characters.`
  if (password !== again) return 'The two passwords are different. Type the same password twice.'
  return ''
}

function Problem({ text }: { text: string }) {
  if (!text) return null
  return (
    <p role="alert" className="font-semibold text-attention-ink">
      {text}
    </p>
  )
}

function PasswordFields({
  password,
  again,
  onPassword,
  onAgain,
  label = 'New password',
}: {
  password: string
  again: string
  onPassword: (value: string) => void
  onAgain: (value: string) => void
  label?: string
}) {
  return (
    <>
      <Field label={label} hint={`At least ${PASSWORD_MIN} characters.`}>
        <TextInput
          type="password"
          autoComplete="new-password"
          maxLength={PASSWORD_LIMIT}
          value={password}
          onChange={(e) => onPassword(e.target.value)}
        />
      </Field>
      <Field label="Password again">
        <TextInput
          type="password"
          autoComplete="new-password"
          maxLength={PASSWORD_LIMIT}
          value={again}
          onChange={(e) => onAgain(e.target.value)}
        />
      </Field>
    </>
  )
}

/** Everyone: change your own password after giving the current one. */
export function YourPassword() {
  const { actions } = useStore()
  const [current, setCurrent] = useState('')
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState('')
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setDone(false)
    const wrong = current ? passwordProblem(password, again) : 'Type your current password.'
    if (wrong) return setProblem(wrong)
    setBusy(true)
    setProblem('')
    try {
      await actions.changeOwnPassword(current, password, again)
      setDone(true)
    } catch (error) {
      setProblem(message(error))
    } finally {
      setCurrent('')
      setPassword('')
      setAgain('')
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e) => void save(e)}
      className="flex max-w-[480px] flex-col gap-4"
      aria-label="Change your password"
    >
      <Field label="Current password">
        <TextInput
          type="password"
          autoComplete="current-password"
          maxLength={PASSWORD_LIMIT}
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </Field>
      <PasswordFields password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
      <Problem text={problem} />
      {done && (
        <Note tone="soft" live>
          Your password was changed. Anywhere else you were signed in now needs the new password.
        </Note>
      )}
      <Button type="submit" variant="primary" disabled={busy} className="self-start">
        {busy ? 'Changing…' : 'Change password'}
      </Button>
    </form>
  )
}

/** Owners: who can sign in, and what each of them may do. */
export function PeopleWhoCanSignIn() {
  const { state } = useStore()
  const [accounts, setAccounts] = useState<AccountDetails[] | null>(null)
  const [loadProblem, setLoadProblem] = useState('')
  const [adding, setAdding] = useState(false)

  const load = useCallback(
    () =>
      api.accounts().then(
        (list) => {
          setAccounts(list)
          setLoadProblem('')
        },
        (error) => setLoadProblem(message(error)),
      ),
    [],
  )
  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="flex flex-col gap-4">
      <p className="text-quiet">
        Owners can do everything. Staff check sightings, search recorded video and use Quick look, but can’t change
        people, cameras, settings or accounts.
      </p>
      {loadProblem && <Problem text={`Couldn’t load the accounts: ${loadProblem}`} />}
      {accounts && (
        <ul className="flex flex-col divide-y divide-switcher">
          {accounts.map((account) => (
            <AccountRow key={account.id} account={account} you={account.name === state.operator} onChanged={load} />
          ))}
        </ul>
      )}
      {adding ? (
        <AddAccount
          onDone={() => {
            setAdding(false)
            void load()
          }}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <Button onClick={() => setAdding(true)} className="self-start">
          Add someone
        </Button>
      )}
    </div>
  )
}

function AddAccount({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState('')
  const [role, setRole] = useState<Role>('staff')
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const wrong = name.trim() ? passwordProblem(password, again) : 'Type their name.'
    if (wrong) return setProblem(wrong)
    setBusy(true)
    setProblem('')
    try {
      await api.addAccount(name, role, password, again)
      onDone()
    } catch (error) {
      setProblem(message(error))
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e) => void save(e)}
      className="flex max-w-[480px] flex-col gap-4 rounded-field bg-page p-4"
      aria-label="Add someone who can sign in"
    >
      <Field label="Their name" hint="The name they sign in with, and that the activity log shows.">
        <TextInput autoComplete="off" maxLength={NAME_LIMIT} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="What they can do">
        <Select value={role} onChange={(e) => setRole(e.target.value as Role)}>
          <option value="staff">{ROLE_WORDS.staff}</option>
          <option value="owner">{ROLE_WORDS.owner}</option>
        </Select>
      </Field>
      <PasswordFields password={password} again={again} onPassword={setPassword} onAgain={setAgain} label="Password" />
      <p className="text-quiet">Tell them the password yourself. They can change it in Settings.</p>
      <Problem text={problem} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? 'Adding…' : 'Add'}
        </Button>
        <Button onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

function AccountRow({ account, you, onChanged }: { account: AccountDetails; you: boolean; onChanged: () => void }) {
  const roleId = useId()
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [settingPassword, setSettingPassword] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [done, setDone] = useState('')

  const run = async (call: () => Promise<unknown>, then?: string) => {
    setBusy(true)
    setProblem('')
    setDone('')
    try {
      await call()
      if (then) setDone(then)
      onChanged()
      return true
    } catch (error) {
      setProblem(message(error))
      return false
    } finally {
      setBusy(false)
    }
  }

  let controls: ReactNode
  if (you) {
    controls = <p className="text-quiet">This is you. Another owner can change your role or remove you.</p>
  } else {
    controls = (
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label htmlFor={roleId} className="sr-only">
          What {account.name} can do
        </label>
        <div className="w-[200px] max-w-full">
          <Select
            id={roleId}
            value={account.role}
            disabled={busy}
            onChange={(e) =>
              void run(
                () => api.setRole(account.id, e.target.value as Role),
                `${account.name} is now ${e.target.value}. If they were signed in, they need to sign in again.`,
              )
            }
          >
            <option value="owner">Owner</option>
            <option value="staff">Staff</option>
          </Select>
        </div>
        <Button variant="text" aria-expanded={settingPassword} onClick={() => setSettingPassword((s) => !s)}>
          Set a new password
        </Button>
        <Button variant="text" onClick={() => setRemoving(true)}>
          Remove
        </Button>
      </div>
    )
  }

  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0">
      <div className="min-w-0">
        <strong className="block text-[19px] font-semibold [overflow-wrap:anywhere]">
          {account.name}
          {you && <span className="font-normal text-quiet"> (you)</span>}
        </strong>
        <span className="block text-quiet">
          {account.role === 'owner' ? 'Owner' : 'Staff'}, added {shortDate(account.created_at)} by {account.created_by}
        </span>
      </div>
      {controls}
      {settingPassword && (
        <SetPassword
          account={account}
          onDone={() => {
            setSettingPassword(false)
            setDone(`${account.name}’s password was changed. Tell them the new one; they are signed out everywhere.`)
          }}
          onCancel={() => setSettingPassword(false)}
        />
      )}
      <Problem text={problem} />
      {done && (
        <Note tone="soft" live>
          {done}
        </Note>
      )}
      <ConfirmDialog
        open={removing}
        title={`Remove ${account.name}?`}
        confirmLabel={busy ? 'Removing…' : 'Remove'}
        busy={busy}
        onCancel={() => setRemoving(false)}
        onConfirm={() => void run(() => api.removeAccount(account.id)).then(() => setRemoving(false))}
      >
        They can no longer sign in to {APP_NAME}, and if they are signed in now they are signed out at once. The
        activity log keeps their name on what they did.
      </ConfirmDialog>
    </li>
  )
}

function SetPassword({
  account,
  onDone,
  onCancel,
}: {
  account: AccountDetails
  onDone: () => void
  onCancel: () => void
}) {
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const wrong = passwordProblem(password, again)
    if (wrong) return setProblem(wrong)
    setBusy(true)
    setProblem('')
    try {
      await api.setPassword(account.id, password, again)
      onDone()
    } catch (error) {
      setProblem(message(error))
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={(e) => void save(e)}
      className="flex max-w-[480px] flex-col gap-4 rounded-field bg-page p-4"
      aria-label={`Set a new password for ${account.name}`}
    >
      <PasswordFields password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
      <Problem text={problem} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>
          {busy ? 'Saving…' : 'Save the new password'}
        </Button>
        <Button onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
