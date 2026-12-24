import type { ReactNode } from 'react'

import { Button } from '../../components/ui'
import { cn } from '../../lib/cn'
import type { Answer } from '../../state/review'

const PLACES = {
  column: 'flex flex-col gap-2',
  row: 'flex flex-wrap items-center gap-2',
  desk: 'grid grid-cols-2 gap-x-1.5 gap-y-1 md:grid-cols-1 md:gap-2',
}

/** "It's them" and "Someone else" look the same on purpose, so nothing leans towards a match. */
export function AnswerButtons({
  layout,
  busy,
  notSure = true,
  onAnswer,
}: {
  /** desk: side by side on a phone, one under the other with their keys on larger screens. */
  layout: keyof typeof PLACES
  busy: boolean
  notSure?: boolean
  onAnswer: (answer: Answer) => void
}) {
  const desk = layout === 'desk'
  const button = (answer: Answer, key: string, words: string) => (
    <Button
      variant={answer === 'escalated' ? 'quietText' : 'second'}
      disabled={busy}
      data-answer={answer}
      aria-keyshortcuts={desk ? key : undefined}
      // The second click of a double click never answers the sighting that has just opened.
      onClick={(e) => e.detail < 2 && onAnswer(answer)}
      className={cn('relative', desk && answer === 'escalated' && 'max-md:col-span-2', desk && 'max-md:px-2')}
    >
      {words}
      {desk && <KeyHint className="absolute right-3.5 max-lg:hidden">{key}</KeyHint>}
    </Button>
  )
  return (
    <div className={PLACES[layout]}>
      {button('confirmed', '1', 'It’s them')}
      {button('rejected', '2', 'Someone else')}
      {notSure && button('escalated', '3', 'Not sure')}
    </div>
  )
}

/** The key that does the same as a button. */
export function KeyHint({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      aria-hidden="true"
      className={cn('rounded-[6px] border border-field bg-card px-[7px] py-1 font-sans text-small leading-none font-semibold text-quiet', className)}
    >
      {children}
    </kbd>
  )
}
