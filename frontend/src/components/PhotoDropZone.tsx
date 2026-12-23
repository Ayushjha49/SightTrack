import { useRef, useState, type DragEvent } from 'react'

import { cn } from '../lib/cn'

/** Drop a file here or click to choose one (photos by default). */
export function PhotoDropZone({
  title,
  hint,
  onPhoto,
  accept = 'image/*',
  disabled,
  asButton,
  className,
}: {
  title: string
  hint?: string
  onPhoto: (file: File) => void
  accept?: string
  disabled?: boolean
  /** Look like a white button (for "Choose another" over a photo). */
  asButton?: boolean
  className?: string
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)

  const take = (file: File | undefined) => {
    if (file && !disabled) onPhoto(file)
    if (inputRef.current) inputRef.current.value = ''
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragging(false)
    take(e.dataTransfer.files[0])
  }

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        tabIndex={-1}
        aria-hidden="true"
        className="hidden"
        onChange={(e) => take(e.target.files?.[0])}
      />
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          asButton
            ? 'inline-flex min-h-[46px] cursor-pointer items-center rounded-button bg-card px-5 font-semibold hover:bg-selected'
            : cn(
                'flex min-h-[44px] w-full cursor-pointer flex-col items-center justify-center gap-1.5 rounded-photo border-2 border-dashed px-5 py-4 text-center transition-colors disabled:cursor-wait',
                dragging ? 'border-ink bg-second' : 'border-field bg-selected hover:bg-second',
              ),
          className,
        )}
      >
        <span className={asButton ? undefined : 'text-large font-semibold'}>{title}</span>
        {hint && <span className="text-quiet">{hint}</span>}
      </button>
    </>
  )
}
