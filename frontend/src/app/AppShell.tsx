import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'

import { Button } from '../components/ui'
import { computerCameraOn } from '../features/cameras/words'
import { AccountButton, AccountDetails } from '../features/settings/Account'
import { NewSightingsBar } from '../features/sightings/NewSightingsBar'
import { APP_NAME } from '../lib/brand'
import { cn } from '../lib/cn'
import { useIsOwner, useStore } from '../state/context'

const MAIN_LINKS = [
  { to: '/', label: 'Review' },
  { to: '/history', label: 'History' },
  { to: '/people', label: 'People' },
  { to: '/cameras', label: 'Cameras' },
  { to: '/search', label: 'Search' },
  { to: '/settings', label: 'Settings' },
]

const PHONE_BAR = ['/', '/history', '/people', '/cameras', '/search']

export function AppShell() {
  const { pathname } = useLocation()
  // Review shows new sightings in its own queue, where nothing on the page moves.
  const review = pathname === '/'
  const history = pathname.startsWith('/history')
  const gap = review || history || pathname === '/search' ? 'gap-2.5 md:gap-4' : 'gap-[26px]'
  return (
    <div className={cn('mx-auto flex min-h-screen max-w-[1440px] flex-col px-4 pt-[14px] pb-28 md:px-10 md:pt-5', history ? 'md:pb-4' : 'md:pb-10', gap)}>
      <TopBar />
      <CameraOnBar />
      <ConnectionNote />
      {!review && <NewSightingsBar />}
      <main className={cn('flex min-w-0 flex-1 flex-col', gap)}>
        <Outlet />
      </main>
      <PhoneBar />
    </div>
  )
}

function TopBar() {
  const owner = useIsOwner()
  return (
    // Between 768 and 1023px the gaps grow with the window, so everything stays on one line.
    <header className="flex flex-wrap items-center justify-between gap-x-7 gap-y-1 md:max-lg:flex-nowrap md:max-lg:gap-x-3">
      <Link to="/" className="inline-flex min-h-[44px] items-center text-[21px] font-semibold tracking-[-0.03em] lg:text-[24px]">
        {APP_NAME}
      </Link>
      <nav aria-label="Main" className="hidden gap-x-[clamp(11px,calc(7.4vw-46px),30px)] md:flex">
        {MAIN_LINKS.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            end={link.to === '/'}
            className={({ isActive }) =>
              cn(
                'inline-flex min-h-[44px] items-center',
                isActive ? 'font-semibold text-ink' : 'text-quiet hover:text-ink',
              )
            }
          >
            {link.label}
          </NavLink>
        ))}
      </nav>
      <div className="hidden flex-none items-center gap-3 md:flex lg:gap-7">
        {owner && (
          <Link to="/add" className="inline-flex min-h-[44px] items-center font-semibold whitespace-nowrap">
            Add a person
          </Link>
        )}
        <AccountButton />
      </div>
      <PhoneMenu />
    </header>
  )
}

/** On phones: "Add", plus a short menu with Settings and the account. */
function PhoneMenu() {
  const [open, setOpen] = useState(false)
  const menu = useRef<HTMLDivElement>(null)
  const owner = useIsOwner()

  // Close the menu when clicking elsewhere or pressing Escape.
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (!menu.current?.contains(e.target as Node) && !(e.target as Element).closest?.('dialog')) setOpen(false)
    }
    // Escape inside the password dialog closes only the dialog.
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && !document.querySelector('dialog[open]') && setOpen(false)
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <div ref={menu} className="relative flex items-center gap-4 md:hidden">
      {owner && (
        <Link to="/add" onClick={() => setOpen(false)} className="inline-flex min-h-[44px] items-center font-semibold">
          Add
        </Link>
      )}
      <button
        type="button"
        aria-expanded={open}
        aria-controls="phone-menu"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex min-h-[44px] cursor-pointer items-center font-semibold"
      >
        More
      </button>
      {open && (
        <nav
          id="phone-menu"
          aria-label="More pages"
          className="absolute top-full right-0 z-40 mt-1 flex w-64 max-w-[calc(100vw-32px)] animate-appear flex-col rounded-card bg-card p-2"
        >
          <NavLink
            to="/settings"
            onClick={() => setOpen(false)}
            className={({ isActive }) =>
              cn('flex min-h-[48px] items-center rounded-photo px-4', isActive ? 'bg-selected font-semibold' : 'hover:bg-selected')
            }
          >
            Settings
          </NavLink>
          <div className="mt-1 border-t border-rule pt-1">
            <AccountDetails onDone={() => setOpen(false)} />
          </div>
        </nav>
      )}
    </div>
  )
}

function PhoneBar() {
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-4 bottom-4 z-30 flex rounded-card bg-card p-1.5 md:hidden max-[359px]:inset-x-2 max-[359px]:p-1"
    >
      {MAIN_LINKS.filter((l) => PHONE_BAR.includes(l.to)).map((link) => (
        <NavLink
          key={link.to}
          to={link.to}
          end={link.to === '/'}
          className={({ isActive }) =>
            cn(
              // Each item as wide as its word plus an equal share of the space left, so all five fit at 320px.
              'flex min-h-[48px] flex-auto items-center justify-center rounded-[16px] px-1 text-label font-semibold',
              isActive ? 'bg-selected text-ink' : 'text-quiet',
            )
          }
        >
          {link.label}
        </NavLink>
      ))}
    </nav>
  )
}

/**
 * While this computer's camera is on, say so on every page, for everyone signed in. Only owners
 * get the button. Calm, not orange: a camera that is on is not a fault.
 */
function CameraOnBar() {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const on = state.sources.filter(computerCameraOn)
  if (on.length === 0) return null
  return (
    <section aria-label="Camera on" role="status" className="flex flex-col gap-2">
      {on.map((source) => (
        <div
          key={source.id}
          className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 rounded-card bg-card px-[26px] py-3"
        >
          <p className="flex min-w-0 items-center gap-3">
            <span aria-hidden="true" className="h-3 w-3 flex-none rounded-full bg-good" />
            <span className="min-w-0 [overflow-wrap:anywhere]">
              <strong className="font-semibold">Camera on</strong>
              <span className="text-quiet"> · {source.name}</span>
            </span>
          </p>
          {owner && (
            <Button size="small" onClick={() => void actions.sources.stop(source.id).catch(() => undefined)}>
              Turn off
            </Button>
          )}
        </div>
      ))}
    </section>
  )
}

/** One plain orange note when the server cannot be reached or the live connection drops. */
function ConnectionNote() {
  const { state, actions } = useStore()
  const [retrying, setRetrying] = useState(false)

  let message: string | null = null
  if (state.backend === 'error') {
    message = `Can’t reach the ${APP_NAME} server. Check that it is running on this computer, then try again.`
  } else if (state.backend === 'ready' && state.hadConnection && !state.connected) {
    message = 'Lost the live connection to the cameras. Reconnecting by itself, or you can try again now.'
  } else if (state.backendError) {
    message = state.backendError
  }
  if (!message) return null

  const retry = async () => {
    setRetrying(true)
    await actions.refresh.all()
    setRetrying(false)
  }

  return (
    <div role="alert">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-card bg-attention px-[26px] py-4 text-ink">
        <p className="min-w-0 flex-1 text-large font-semibold">{message}</p>
        <Button variant="white" size="small" disabled={retrying} onClick={() => void retry()}>
          {retrying ? 'Trying…' : 'Try again'}
        </Button>
      </div>
    </div>
  )
}
