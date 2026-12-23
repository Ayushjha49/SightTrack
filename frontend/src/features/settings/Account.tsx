import { useEffect, useRef, useState } from 'react'

import { Button } from '../../components/ui'
import { useIsOwner, useStore } from '../../state/context'
import { YourPassword } from './Accounts'

/** The first letter of a name, for the round account button. */
const initial = (name: string) => [...name.trim()][0]?.toLocaleUpperCase() ?? '?'

/**
 * Who is signed in, with "Your password" and "Sign out". Shown in the account button's menu on
 * larger screens, and under "More" on a phone.
 */
export function AccountDetails({ onDone }: { onDone?: () => void }) {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const [password, setPassword] = useState(false)
  return (
    <div className="flex flex-col gap-1">
      <div className="px-4 py-2">
        <p className="font-semibold [overflow-wrap:anywhere]">{state.operator}</p>
        <p className="text-quiet">{owner ? 'Owner' : 'Staff'}</p>
      </div>
      <button
        type="button"
        onClick={() => setPassword(true)}
        className="flex min-h-[48px] cursor-pointer items-center rounded-photo px-4 text-left hover:bg-selected"
      >
        Your password
      </button>
      <button
        type="button"
        onClick={() => {
          onDone?.()
          void actions.signOut().catch(() => {})
        }}
        className="flex min-h-[48px] cursor-pointer items-center rounded-photo px-4 text-left hover:bg-selected"
      >
        Sign out
      </button>
      <PasswordDialog
        open={password}
        onClose={() => {
          setPassword(false)
          onDone?.()
        }}
      />
    </div>
  )
}

/** Round button at the top right of every page, with the first letter of the name. */
export function AccountButton() {
  const { state } = useStore()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const name = state.operator ?? ''

  // Close the menu when clicking elsewhere or pressing Escape (not while the password dialog is open).
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      const target = e.target as Node
      if (box.current?.contains(target) || (target as Element).closest?.('dialog')) return
      setOpen(false)
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-controls="account-menu"
        aria-label={`Your account: ${name}`}
        onClick={() => setOpen((o) => !o)}
        className="flex h-11 w-11 cursor-pointer items-center justify-center rounded-full bg-ink text-large font-semibold text-card"
      >
        <span aria-hidden="true">{initial(name)}</span>
      </button>
      {open && (
        <div
          id="account-menu"
          className="absolute top-full right-0 z-40 mt-2 w-64 animate-appear rounded-card bg-card p-2"
        >
          <AccountDetails onDone={() => setOpen(false)} />
        </div>
      )}
    </div>
  )
}

/** "Your password" in a dialog over the page. Escape or "Close" closes it. */
function PasswordDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      aria-labelledby="password-title"
      className="m-auto w-[min(520px,calc(100vw-32px))] rounded-card bg-card p-[26px] text-ink backdrop:bg-ink/40 max-md:px-5"
    >
      {open && (
        <div className="flex flex-col gap-4">
          <div className="flex items-start justify-between gap-4">
            <h2 id="password-title" className="text-subheading">
              Your password
            </h2>
            <Button size="small" onClick={onClose}>
              Close
            </Button>
          </div>
          <YourPassword />
        </div>
      )}
    </dialog>
  )
}
