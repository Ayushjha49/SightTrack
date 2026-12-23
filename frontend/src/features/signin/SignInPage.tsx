import { useEffect, useState, type ChangeEvent } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'

import { api, ApiError } from '../../api/client'
import type { SignInState } from '../../api/types'
import { fieldClass } from '../../components/styles'
import { Button, Note } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'
import { cn } from '../../lib/cn'
import { useStore } from '../../state/context'
import { Eye } from './Eye'

const NAME_LIMIT = 40 // the server accepts up to 40 characters
const PASSWORD_LIMIT = 200
const PASSWORD_MIN = 10
const NAME_ID = 'your-name'

type ServerCheck = { state: 'checking' } | { state: 'ok'; signIn: SignInState } | { state: 'unreachable' }
type FieldName = 'name' | 'password' | 'again'

/** Where to go after signing in: the page the person was on, never another website. */
function safeNext(next: string | null): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return '/'
  return next.startsWith('/sign-in') ? '/' : next
}

function Problem({ id, text }: { id: string; text: string }) {
  return (
    <p id={id} role="alert" className="mt-2 font-semibold text-attention-ink">
      {text}
    </p>
  )
}

export function SignInPage() {
  const { state, actions } = useStore()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState<{ field: FieldName; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [server, setServer] = useState<ServerCheck>({ state: 'checking' })

  const load = () =>
    api.signInState().then(
      (signIn) => setServer({ state: 'ok', signIn }),
      () => setServer({ state: 'unreachable' }),
    )
  const check = () => {
    setServer({ state: 'checking' })
    void load()
  }
  useEffect(() => {
    void load()
  }, [])

  if (state.session === 'signedIn') return <Navigate to={next} replace />

  const creating = server.state === 'ok' && server.signIn.owner_needed
  const missingModel = server.state === 'ok' && !server.signIn.models_installed

  const submit = async () => {
    if (!name.trim()) return setProblem({ field: 'name', text: 'Type your name.' })
    if (!password) return setProblem({ field: 'password', text: 'Type your password.' })
    if (creating) {
      if (password.length < PASSWORD_MIN)
        return setProblem({ field: 'password', text: `Use a password of at least ${PASSWORD_MIN} characters.` })
      if (password !== again)
        return setProblem({ field: 'again', text: 'The two passwords are different. Type the same password twice.' })
    }
    setBusy(true)
    setProblem(null)
    try {
      const account = creating ? await api.createOwner(name, password, again) : await api.signIn(name, password)
      setPassword('')
      setAgain('')
      actions.signedIn(account)
      navigate(next, { replace: true })
    } catch (error) {
      const text = error instanceof Error ? error.message : String(error)
      if (creating && error instanceof ApiError && error.status === 409) {
        void load() // someone else made the owner a moment ago: this becomes sign-in
        setAgain('')
      }
      if (!(error instanceof ApiError && error.status === 429)) setPassword('')
      setProblem({ field: 'password', text })
    } finally {
      setBusy(false)
    }
  }

  const described = (field: FieldName) =>
    problem?.field === field ? { 'aria-invalid': true, 'aria-describedby': `${field}-problem` } : {}
  const typed = (set: (value: string) => void) => (e: ChangeEvent<HTMLInputElement>) => {
    set(e.target.value)
    setProblem(null)
  }
  const label = 'mb-1.5 font-semibold'
  const field = cn(fieldClass, 'min-h-[58px]')

  return (
    <div className="flex min-h-dvh flex-wrap">
      <div className="flex min-h-[260px] min-w-0 flex-[1.35_1_420px] items-center justify-center bg-ink p-[clamp(24px,5vw,72px)]">
        <Eye fieldId={NAME_ID} />
      </div>

      <div className="flex min-w-0 flex-[1_1_340px] flex-col justify-center bg-page px-[clamp(24px,5vw,72px)] py-12 text-ink">
        <form
          noValidate
          className="flex w-full min-w-0 flex-col gap-6"
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <div>
            <h1 className="text-[clamp(44px,5vw,68px)] leading-none font-medium tracking-[-0.035em]">{APP_NAME}</h1>
            {creating && <h2 className="mt-4 text-subheading font-semibold">Create the owner account</h2>}
          </div>

          {server.state === 'unreachable' && (
            <Note
              tone="soft"
              live
              action={
                <Button variant="primary" size="small" onClick={check}>
                  Try again
                </Button>
              }
            >
              Can’t reach the {APP_NAME} server. Start it on this computer with “make backend”, then try again.
            </Note>
          )}
          {state.sessionEnded && !creating && (
            <Note tone="soft" live>
              You were signed out. Sign in again to go back to where you were.
            </Note>
          )}
          {creating && (
            <p className="text-quiet">
              Nobody can sign in yet. The first account is the owner’s, and it can do everything in {APP_NAME}.
            </p>
          )}
          {missingModel && (
            <Note tone="soft" live>
              The face matching files are not installed, so nobody can be recognised yet. Run “uv run spyderweb models
              download”, then reload this page.
            </Note>
          )}

          <div className="flex flex-col">
            <label htmlFor={NAME_ID} className={label}>
              Your name
            </label>
            <input
              id={NAME_ID}
              autoComplete="username"
              autoFocus
              maxLength={NAME_LIMIT}
              value={name}
              onChange={typed(setName)}
              className={field}
              {...described('name')}
            />
            {problem?.field === 'name' && <Problem id="name-problem" text={problem.text} />}
          </div>

          <div className="flex flex-col">
            <label htmlFor="your-password" className={label}>
              {creating ? 'Choose a password' : 'Password'}
            </label>
            <input
              id="your-password"
              type="password"
              autoComplete={creating ? 'new-password' : 'current-password'}
              maxLength={PASSWORD_LIMIT}
              value={password}
              onChange={typed(setPassword)}
              className={field}
              {...described('password')}
            />
            {creating && problem?.field !== 'password' && (
              <p className="mt-2 text-quiet">
                At least {PASSWORD_MIN} characters. A few words you’ll remember work well.
              </p>
            )}
            {problem?.field === 'password' && <Problem id="password-problem" text={problem.text} />}
          </div>

          {creating && (
            <div className="flex flex-col">
              <label htmlFor="password-again" className={label}>
                Password again
              </label>
              <input
                id="password-again"
                type="password"
                autoComplete="new-password"
                maxLength={PASSWORD_LIMIT}
                value={again}
                onChange={typed(setAgain)}
                className={field}
                {...described('again')}
              />
              {problem?.field === 'again' && <Problem id="again-problem" text={problem.text} />}
            </div>
          )}

          <Button
            type="submit"
            variant="primary"
            disabled={busy || server.state !== 'ok'}
            className="min-h-[58px] w-full"
          >
            {/* Both words take the same room, so the button keeps its width while waiting. */}
            <span className="grid">
              <span className={busy ? 'invisible [grid-area:1/1]' : '[grid-area:1/1]'}>
                {creating ? 'Create the owner account' : 'Sign in'}
              </span>
              <span className={busy ? '[grid-area:1/1]' : 'invisible [grid-area:1/1]'}>
                {creating ? 'Creating…' : 'Signing in…'}
              </span>
            </span>
          </Button>

          {!creating && (
            <p className="text-quiet">
              <span className="font-semibold text-ink">Forgot your password?</span> An owner can set a new one in
              Settings. Or, on the computer {APP_NAME} runs on, run “uv run spyderweb accounts reset-password” followed
              by your name.
            </p>
          )}
          <p className="text-quiet">Everything you do is saved under your name.</p>
        </form>
      </div>
    </div>
  )
}
