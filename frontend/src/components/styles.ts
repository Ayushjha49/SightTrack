// Class lists shared by the building blocks in ui.tsx.

import { cn } from '../lib/cn'

export type ButtonVariant = 'primary' | 'second' | 'white' | 'text' | 'quietText'
export type ButtonSize = 'large' | 'small'

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-ink text-card hover:bg-ink/90 disabled:bg-switcher disabled:text-quiet',
  second: 'bg-second text-ink hover:bg-switcher disabled:bg-switcher disabled:text-quiet',
  white: 'bg-card text-ink hover:bg-selected disabled:bg-switcher disabled:text-quiet',
  text: 'bg-transparent text-ink hover:underline disabled:text-quiet disabled:no-underline',
  quietText: 'bg-transparent font-normal text-quiet hover:text-ink hover:underline disabled:no-underline',
}

const SIZES: Record<ButtonSize, string> = {
  large: 'min-h-[54px] px-6 text-large',
  small: 'min-h-[46px] px-5 text-body',
}

export function buttonClass(variant: ButtonVariant = 'second', size: ButtonSize = 'large', className?: string) {
  const textual = variant === 'text' || variant === 'quietText'
  return cn(
    'inline-flex cursor-pointer items-center justify-center gap-2 text-center font-semibold no-underline transition-colors disabled:cursor-not-allowed',
    textual ? 'min-h-[44px] px-1.5' : cn('rounded-button', SIZES[size]),
    VARIANTS[variant],
    className,
  )
}

export const fieldClass =
  'min-h-[52px] w-full min-w-0 rounded-field border border-field bg-card px-4 text-large text-ink placeholder:text-quiet disabled:bg-selected disabled:text-quiet'
