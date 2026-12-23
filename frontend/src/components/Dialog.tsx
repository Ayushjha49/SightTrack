import { useEffect, useRef, type ReactNode } from 'react'

import { Button } from './ui'

/** An in-page question with two answers. Escape or "Cancel" closes it without acting. */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  cancelLabel = 'Cancel',
  busy,
  onConfirm,
  onCancel,
}: {
  open: boolean
  title: string
  children: ReactNode
  confirmLabel: string
  cancelLabel?: string
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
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
        onCancel()
      }}
      aria-labelledby="dialog-title"
      className="m-auto w-[min(520px,calc(100vw-32px))] rounded-card bg-card p-[26px] text-ink backdrop:bg-ink/40"
    >
      {open && (
        <div className="flex flex-col gap-4">
          <h2 id="dialog-title" className="text-subheading">
            {title}
          </h2>
          <div className="text-large">{children}</div>
          <div className="mt-2 flex flex-wrap justify-end gap-2">
            <Button onClick={onCancel} disabled={busy}>
              {cancelLabel}
            </Button>
            <Button variant="primary" onClick={onConfirm} disabled={busy}>
              {confirmLabel}
            </Button>
          </div>
        </div>
      )}
    </dialog>
  )
}
