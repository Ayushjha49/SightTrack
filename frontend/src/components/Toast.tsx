import { useEffect } from 'react'

import { useStore } from '../state/context'

const TOAST_MS = 4000

/** A short confirmation at the bottom of the screen. */
export function Toast() {
  const { state, actions } = useStore()
  const toast = state.toast

  useEffect(() => {
    if (!toast) return
    const id = setTimeout(actions.clearToast, TOAST_MS)
    return () => clearTimeout(id)
  }, [toast, actions])

  return (
    <div role="status" aria-live="polite" className="pointer-events-none fixed inset-x-4 bottom-28 z-50 flex justify-center md:bottom-6">
      {toast && (
        <div key={toast.id} className="max-w-[560px] animate-appear rounded-button bg-ink px-5 py-3 text-card">
          {toast.message}
        </div>
      )}
    </div>
  )
}
