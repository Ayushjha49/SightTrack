// Shared building blocks. Colours, sizes and corners come from the theme tokens in index.css.

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react'
import { Link, type LinkProps } from 'react-router-dom'

import { cn } from '../lib/cn'
import { buttonClass, fieldClass, type ButtonSize, type ButtonVariant } from './styles'

export function Button({
  variant = 'second',
  size = 'large',
  className,
  type = 'button',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: ButtonSize }) {
  return <button type={type} className={buttonClass(variant, size, className)} {...props} />
}

export function ButtonLink({
  variant = 'second',
  size = 'large',
  className,
  ...props
}: LinkProps & { variant?: ButtonVariant; size?: ButtonSize }) {
  return <Link className={buttonClass(variant, size, className)} {...props} />
}

export function Card({
  children,
  className,
  label,
}: {
  children: ReactNode
  className?: string
  /** Names the section for screen readers. */
  label?: string
}) {
  return (
    <section aria-label={label} className={cn('min-w-0 rounded-card bg-card p-[26px]', className)}>
      {children}
    </section>
  )
}

export function PageTitle({ title, aside }: { title: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
      <h1 className="min-w-0 text-title-phone [overflow-wrap:anywhere] md:text-title">{title}</h1>
      {aside}
    </div>
  )
}

export function Field({
  label,
  hint,
  children,
  className,
}: {
  label: ReactNode
  hint?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <label className={cn('flex min-w-0 flex-col', className)}>
      <span className="mb-1.5 font-semibold">{label}</span>
      {children}
      {hint && <span className="mt-1.5 text-quiet">{hint}</span>}
    </label>
  )
}

export function TextInput({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(fieldClass, className)} {...props} />
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(fieldClass, 'cursor-pointer', className)} {...props} />
}

export interface SwitcherOption<T extends string> {
  value: T
  label: ReactNode
  disabled?: boolean
}

/** A row of mutually exclusive choices, the chosen one shown as a white pill. */
export function Switcher<T extends string>({
  label,
  options,
  value,
  onChange,
  wide,
  compact,
  className,
}: {
  label: string
  options: SwitcherOption<T>[]
  value: T | null
  onChange: (value: T) => void
  /** Spread the options across the full width. */
  wide?: boolean
  /** Less room beside the words, where the row is full. */
  compact?: boolean
  className?: string
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn(
        'gap-1 rounded-button bg-switcher p-1',
        wide ? 'grid auto-cols-fr grid-flow-col' : 'inline-flex flex-wrap',
        className,
      )}
    >
      {options.map((o) => {
        const on = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            disabled={o.disabled}
            onClick={() => onChange(o.value)}
            className={cn(
              'min-h-[44px] cursor-pointer rounded-[11px] font-semibold text-ink transition-colors disabled:cursor-not-allowed disabled:text-quiet',
              compact ? 'px-3.5 lg:max-xl:px-2.5' : 'px-5',
              on ? 'bg-card' : 'bg-transparent hover:bg-card/60',
            )}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

export function Checkbox({
  checked,
  onChange,
  label,
  hint,
  disabled,
  className,
  boxRight,
}: {
  checked: boolean
  onChange: (checked: boolean) => void
  label: ReactNode
  hint?: ReactNode
  disabled?: boolean
  className?: string
  /** Put the box after the text (settings rows). */
  boxRight?: boolean
}) {
  const box = (
    <input
      type="checkbox"
      checked={checked}
      disabled={disabled}
      onChange={(e) => onChange(e.target.checked)}
      className="mt-0.5 h-6 w-6 flex-none cursor-pointer disabled:cursor-not-allowed"
    />
  )
  return (
    <label className={cn('flex min-h-[44px] cursor-pointer items-start gap-3.5', boxRight && 'justify-between', className)}>
      {!boxRight && box}
      <span className="min-w-0">
        <span className="block text-large font-semibold">{label}</span>
        {hint && <span className="block text-quiet">{hint}</span>}
      </span>
      {boxRight && box}
    </label>
  )
}

/** Small white label laid over a picture's top-left corner. */
export function PhotoLabel({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'absolute top-3 left-3.5 z-[1] max-w-[calc(100%-28px)] truncate rounded-chip bg-card px-2.5 py-0.5 text-label font-semibold',
        className,
      )}
    >
      {children}
    </span>
  )
}

type NoteTone = 'block' | 'soft' | 'plain'

const NOTE_TONES: Record<NoteTone, string> = {
  block: 'bg-attention text-ink',
  soft: 'bg-attention-soft text-ink',
  plain: 'bg-selected text-ink',
}

/** A short message. "block" and "soft" are for things that need attention. */
export function Note({
  tone = 'plain',
  children,
  action,
  className,
  live,
}: {
  tone?: NoteTone
  children: ReactNode
  action?: ReactNode
  className?: string
  /** Announce changes to screen readers. */
  live?: boolean
}) {
  return (
    <div
      role={live ? 'status' : undefined}
      className={cn(
        'flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-field px-4 py-3',
        NOTE_TONES[tone],
        className,
      )}
    >
      {/* Wide enough to read: on a narrow screen the action moves below instead. */}
      <div className="min-w-0 flex-[1_1_14rem]">{children}</div>
      {action}
    </div>
  )
}

export function EmptyState({
  title,
  children,
  action,
  className,
}: {
  title: ReactNode
  children?: ReactNode
  action?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex flex-col items-start gap-3 rounded-card bg-card p-[26px]', className)}>
      <h2 className="text-subheading">{title}</h2>
      {children && <div className="max-w-[56ch] text-large text-quiet">{children}</div>}
      {action && <div className="mt-2 flex flex-wrap gap-2">{action}</div>}
    </div>
  )
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  const percent = Math.max(0, Math.min(100, Math.round(value)))
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className="h-2.5 overflow-hidden rounded-full bg-switcher"
    >
      <div className="h-full rounded-full bg-ink transition-[width]" style={{ width: `${percent}%` }} />
    </div>
  )
}

export function Tag({ children }: { children: ReactNode }) {
  return <span className="rounded-chip bg-second px-2.5 py-0.5 text-small font-semibold">{children}</span>
}

/** Label and value pairs, used under "More details" and "Advanced". */
export function Details({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <div className="@container">
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 sm:@sm:grid-cols-[minmax(140px,auto)_minmax(0,1fr)] sm:@sm:gap-y-2">
        {rows.map(([term, value], i) => (
          <div key={i} className="contents">
            <dt className="text-quiet">{term}</dt>
            <dd className="mb-2 min-w-0 [overflow-wrap:anywhere] sm:@sm:mb-0">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/** A heading that opens and closes the content below it. */
export function Disclosure({
  summary,
  children,
  className,
  summaryClassName,
  defaultOpen,
}: {
  summary: ReactNode
  children: ReactNode
  className?: string
  summaryClassName?: string
  /** Start open (for example when something inside is already chosen). */
  defaultOpen?: boolean
}) {
  return (
    <details className={cn('group', className)} open={defaultOpen || undefined}>
      <summary
        className={cn(
          'flex min-h-[44px] cursor-pointer list-none items-center gap-2 font-semibold [&::-webkit-details-marker]:hidden',
          summaryClassName,
        )}
      >
        {summary}
        <span aria-hidden="true" className="text-quiet transition-transform group-open:rotate-180">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path d="M3 5l4 4 4-4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      </summary>
      <div className="pt-3">{children}</div>
    </details>
  )
}
