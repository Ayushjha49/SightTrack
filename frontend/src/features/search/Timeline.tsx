import { useState, type KeyboardEvent } from 'react'

import type { Appearance } from '../../api/types'
import { cn } from '../../lib/cn'
import { clock, durationWords, formatCount, videoTimeWords } from '../../lib/format'
import { bandOf, type Mark, timesUnder } from './marks'

/** Room above the marks for the time of the chosen one. */
const CHOSEN_ROOM = 26

function spoken(mark: Mark, isLoaded: (a: Appearance) => boolean, score: (value: number) => string): string {
  const { items } = mark
  const from = videoTimeWords(items[0].start_s)
  const to = videoTimeWords(Math.max(...items.map((a) => a.end_s)))
  const when = from === to ? from : `${from} to ${to}`
  const waiting = items.filter((a) => !isLoaded(a)).length
  if (items.length === 1) return `${when}, ${score(items[0].score)} similar${waiting ? ', not loaded yet' : ''}`
  const missing = waiting === items.length ? ', none loaded yet' : waiting ? `, ${formatCount(waiting)} not loaded yet` : ''
  return `${formatCount(items.length)} possible sightings, ${when}${missing}`
}

/**
 * Where in one video the possible sightings are. Marks that would overlap are one mark with a
 * number. The whole line is one Tab stop; the arrow keys move along its marks.
 */
export function Timeline({
  id,
  name,
  duration,
  marks,
  line,
  size,
  chosen,
  isLoaded,
  score,
  onPress,
}: {
  id: string
  name: string
  duration: number
  marks: Mark[]
  /** How long the line is, in pixels. */
  line: number
  /** How large a mark is to press. */
  size: number
  chosen: number
  isLoaded: (a: Appearance) => boolean
  score: (value: number) => string
  onPress: (mark: Mark) => void
}) {
  const height = Math.max(size, 34)
  // The mark reached with the arrow keys, by its first possible sighting, until the focus leaves.
  const [at, setAt] = useState<number | null>(null)
  const holds = (rank: number | null) => marks.findIndex((m) => m.items.some((a) => a.best_rank === rank))
  const stop = Math.max(0, at === null ? holds(chosen) : holds(at))
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const next = { ArrowRight: stop + 1, ArrowLeft: stop - 1, Home: 0, End: marks.length - 1 }[e.key]
    if (next === undefined || e.metaKey || e.ctrlKey || e.altKey) return
    e.preventDefault()
    const to = Math.min(marks.length - 1, Math.max(0, next))
    setAt(marks[to].items[0].best_rank)
    e.currentTarget.querySelectorAll('button')[to]?.focus()
  }
  const times = timesUnder(duration, line, line < 500 ? 90 : 150)
  return (
    <figure id={id} className="flex flex-col">
      <figcaption className="flex items-baseline justify-between gap-4 text-label">
        <span className="min-w-0 truncate font-semibold" title={name}>
          {name}
        </span>
        <span className="flex-none text-quiet">{durationWords(duration)}</span>
      </figcaption>
      <div
        role="toolbar"
        aria-label={`Possible sightings in ${name}. The left and right arrow keys move along them.`}
        onKeyDown={move}
        onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setAt(null)}
        className="relative"
        style={{ height: CHOSEN_ROOM + height }}
      >
        <span aria-hidden="true" className="absolute inset-x-0 bottom-1 h-3 rounded-full bg-second" />
        {marks.map((mark, i) => {
          const on = mark.items.some((a) => a.best_rank === chosen)
          const band = bandOf(mark, line, 12)
          const loaded = (mark.items.filter(isLoaded).length / mark.items.length) * 100
          return (
            <button
              key={mark.items[0].best_rank}
              type="button"
              tabIndex={i === stop ? 0 : -1}
              aria-pressed={on}
              aria-label={spoken(mark, isLoaded, score)}
              onClick={() => onPress(mark)}
              className="group absolute bottom-0 cursor-pointer rounded-chip"
              style={{ left: mark.left, width: mark.width, height }}
            >
              {mark.items.length > 1 && (
                <span
                  className="absolute bottom-[23px] w-max -translate-x-1/2 text-small leading-none font-semibold"
                  style={{ left: band.left - mark.left + band.width / 2 }}
                >
                  {formatCount(mark.items.length)}
                </span>
              )}
              {/* An ink edge, so a mark is clear without its colour. What isn't loaded yet is not filled. */}
              <span
                className={cn(
                  'absolute bottom-1 h-3 rounded-full border-[1.5px] border-ink',
                  on && 'outline-[3px] outline-offset-2 outline-ink outline-solid',
                )}
                style={{
                  left: band.left - mark.left,
                  width: band.width,
                  background: `linear-gradient(to right, var(--color-band) ${loaded}%, var(--color-card) ${loaded}%)`,
                }}
              />
            </button>
          )
        })}
        {marks.map((mark) => {
          const item = mark.items.find((a) => a.best_rank === chosen)
          if (!item) return null
          const text = clock(item.start_s)
          const width = text.length * 9 + 14
          // Above where the chosen one starts, which in a joined mark is not where the mark starts.
          const start = item.start_position * line
          return (
            <span
              key="chosen"
              aria-hidden="true"
              className="pointer-events-none absolute top-0 rounded-[7px] bg-ink text-center text-small leading-[22px] font-semibold text-card"
              style={{ width, left: Math.min(line - width, Math.max(0, start - width / 2)) }}
            >
              {text}
            </span>
          )
        })}
      </div>
      <div aria-hidden="true" className="relative mt-1.5 h-5 text-small text-quiet">
        {times.map((t) => (
          <span key={t} className={cn('absolute', t > 0 && '-translate-x-1/2')} style={{ left: (t / duration) * line }}>
            {clock(t)}
          </span>
        ))}
        <span className="absolute right-0">{Math.round(duration) > 0 && clock(duration)}</span>
      </div>
    </figure>
  )
}
