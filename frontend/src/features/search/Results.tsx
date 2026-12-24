import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'

import { media } from '../../api/client'
import type { Appearance, Candidate, Scan } from '../../api/types'
import { Photo } from '../../components/Photo'
import { Button, Disclosure } from '../../components/ui'
import { cn } from '../../lib/cn'
import { clock, countWord, formatCount, formatPercent, plural, videoTimeWords } from '../../lib/format'
import { scoreTexts } from '../../lib/score'
import { keyOf, useVideoNames } from './names'
import { OneFace } from './OneFace'
import { SearchNumbers } from './SearchNumbers'
import { joinMarks, type Mark } from './marks'
import { Timeline } from './Timeline'
import { useMarkSize, useWidth } from './useMarkSize'

/** The pictures of one possible sighting are opened this many at a time. */
const PICTURE_STEP = 60

/** "8:02 to 8:11", or "8:02" when it starts and ends in the same second. */
function spanClock(a: Appearance): string {
  const [from, to] = [clock(a.start_s), clock(a.end_s)]
  return from === to ? from : `${from} to ${to}`
}

const smoothly = (): ScrollBehavior => (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth')

/**
 * The possible sightings: where they are in each video, then their faces, closest first. The
 * chosen one is marked in both places.
 */
export function Results({ scan }: { scan: Scan }) {
  const videos = useVideoNames()
  const result = scan.result!
  const { candidates, appearances } = result
  const byRank = useMemo(() => new Map(candidates.map((c) => [c.rank, c])), [candidates])
  // The closest `limit` at first, best score first; "Show more" adds as many again.
  const step = Math.max(1, result.limit)
  const [showing, setShowing] = useState(step)
  const shown = appearances.slice(0, showing)
  const hidden = appearances.length - shown.length
  const [chosen, setChosen] = useState(appearances[0].best_rank)
  const picked = appearances.find((a) => a.best_rank === chosen) ?? appearances[0]
  // For each opened possible sighting (by its best picture): how many of its pictures show.
  const [open, setOpen] = useState<ReadonlyMap<number, number>>(new Map())

  const found = [...new Set(appearances.map(keyOf))]
  // In the order they were searched.
  const keys = [...scan.recording_ids.filter((id) => found.includes(id)), ...found.filter((k) => !scan.recording_ids.includes(k))]
  const empty = found.every((k) => scan.recording_ids.includes(k)) ? scan.recording_ids.filter((id) => !found.includes(id)) : []
  const several = scan.recording_ids.length > 1
  const score = (value: number) => scoreTexts(value, result.threshold).score

  const place = new Map(appearances.map((a, i) => [a.best_rank, i]))
  const isLoaded = (a: Appearance) => place.get(a.best_rank)! < showing
  const [lines, line] = useWidth<HTMLDivElement>()
  const size = useMarkSize()
  const marks = useMemo(
    () => new Map(keys.map((key) => [key, joinMarks(appearances.filter((a) => keyOf(a) === key), line, size)])),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keys come from these appearances
    [appearances, line, size],
  )
  const chosenMark = marks.get(keyOf(picked))?.find((m) => m.items.includes(picked))
  const partly = [...marks.values()].flat().some((m) => m.items.some(isLoaded) && !m.items.every(isLoaded))

  // The timeline stays at the top of a tall enough window, so what it covers is kept clear of.
  const card = useRef<HTMLElement>(null)
  const [covered, setCovered] = useState(0)
  useEffect(() => {
    const element = card.current
    if (!element) return
    const measure = () => setCovered(getComputedStyle(element).position === 'sticky' ? element.offsetHeight + 20 : 12)
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    window.addEventListener('resize', measure)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [])

  // After a choice: bring its other half into sight. After "Show more": go to the first new face.
  const [next, setNext] = useState<{ show: 'face' | 'mark' | 'focus'; rank: number } | null>(null)
  useEffect(() => {
    if (!next) return
    if (next.show === 'mark') {
      const figure = document.getElementById(`${scan.id}-line-${keyOf(appearances.find((a) => a.best_rank === next.rank)!)}`)
      const box = lines.current?.parentElement
      if (!figure || !box) return
      if (card.current && getComputedStyle(card.current).position === 'sticky') {
        const [b, f] = [box.getBoundingClientRect(), figure.getBoundingClientRect()]
        if (f.top < b.top) box.scrollTop -= b.top - f.top
        else if (f.bottom > b.bottom) box.scrollTop += f.bottom - b.bottom
      } else figure.scrollIntoView({ block: 'nearest', behavior: smoothly() })
      return
    }
    const face = document.getElementById(`${scan.id}-face-${next.rank}`)
    if (next.show === 'focus') face?.querySelector('button')?.focus()
    else face?.scrollIntoView({ block: 'nearest', behavior: smoothly() })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when something is chosen
  }, [next])

  const load = (count: number) => setShowing((now) => Math.max(now, Math.ceil(count / step) * step))
  const showMore = () => {
    setNext({ show: 'focus', rank: appearances[showing].best_rank })
    load(showing + step)
  }
  /** Chosen on the timeline: its face is loaded if need be, and brought into sight. */
  const choose = (a: Appearance) => {
    load(place.get(a.best_rank)! + 1)
    setChosen(a.best_rank)
    setNext({ show: 'face', rank: a.best_rank })
  }
  /** A mark opens its closest; pressed again, a joined one goes on to its next. */
  const press = (mark: Mark) => {
    const at = mark.items.indexOf(picked)
    if (at >= 0) choose(mark.items[(at + 1) % mark.items.length])
    else choose(mark.items.reduce((a, b) => (place.get(a.best_rank)! < place.get(b.best_rank)! ? a : b)))
  }
  const along = (by: number) => {
    const { items } = chosenMark!
    choose(items[(items.indexOf(picked) + by + items.length) % items.length])
  }
  const showPictures = (key: number, count: number | null) =>
    setOpen((now) => {
      const after = new Map(now)
      if (count === null) after.delete(key)
      else after.set(key, count)
      return after
    })

  const only = appearances.length === 1
  const togglePictures = (a: Appearance, className?: string) => {
    const isOpen = open.has(a.best_rank)
    return (
      a.ranks.length > 1 && (
        <Button
          variant="text"
          size="small"
          className={cn('-ml-1.5 justify-start self-start text-left', className)}
          aria-expanded={isOpen}
          aria-controls={isOpen ? `${scan.id}-pictures-${a.best_rank}` : undefined}
          onClick={() => showPictures(a.best_rank, isOpen ? null : PICTURE_STEP)}
        >
          {isOpen ? 'Hide the pictures' : `Show all ${formatCount(a.ranks.length)} pictures`}
        </Button>
      )
    )
  }
  const pictures = (a: Appearance) => (
    <AllPictures
      scan={scan}
      appearance={a}
      byRank={byRank}
      count={open.get(a.best_rank) ?? 0}
      title={`${spanClock(a)}${several ? `, ${videos.one(keyOf(a))}` : ''}`}
      score={score}
      onMore={() => showPictures(a.best_rank, (open.get(a.best_rank) ?? 0) + PICTURE_STEP)}
    />
  )

  return (
    <>
      <section
        ref={card}
        aria-label="Timeline"
        className={cn(
          'z-10 flex min-w-0 flex-none flex-col rounded-card bg-card px-4 py-3.5 md:px-6 md:py-4',
          // Beside many faces it stays in sight, where the window is tall enough for both.
          !only && 'md:[@media(min-height:700px)]:sticky md:[@media(min-height:700px)]:top-2 md:[@media(min-height:700px)]:max-h-[56dvh] md:[@media(min-height:700px)]:shadow-[0_0_0_8px_var(--color-page)]',
        )}
      >
        <div className="flex flex-none flex-wrap items-baseline gap-x-4">
          <h2 className="text-greeting">
            {countWord(appearances.length)} possible {plural(appearances.length, 'sighting', 'sightings')}
          </h2>
          <p className="text-quiet">Check {only ? 'it' : 'each one'} before you rely on it.</p>
        </div>
        {/* The room at the sides is for the outlines, which the scrolling box would cut off. With
            many videos it scrolls, and its scrollbar always shows. */}
        <div className="-mx-2 mt-1.5 min-h-0 overflow-y-auto px-2 py-1 [&::-webkit-scrollbar]:w-2 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-field [&::-webkit-scrollbar-track]:bg-transparent">
          <div ref={lines} className="flex flex-col gap-2.5">
            {keys.map((key) => (
              <Timeline
                key={key}
                id={`${scan.id}-line-${key}`}
                name={videos.one(key)}
                duration={durationOf(videos.find(key)?.duration_s, appearances.filter((a) => keyOf(a) === key))}
                marks={marks.get(key)!}
                line={line}
                size={size}
                chosen={picked.best_rank}
                isLoaded={isLoaded}
                score={score}
                onPress={press}
              />
            ))}
            {empty.length > 0 && <p className="text-label text-quiet">Nothing found in {videos.many(empty)}.</p>}
          </div>
        </div>
        {!only && (
          <div className="mt-1 flex min-h-11 flex-none items-center gap-3 border-t border-rule pt-1.5 text-label">
            <p role="status" className="min-w-0 flex-1">
              <strong className="font-semibold">{spanClock(picked)}</strong>
              {several && <span className="[overflow-wrap:anywhere]"> in {videos.one(keyOf(picked))}</span>}, {score(picked.score)} similar
              {chosenMark && chosenMark.items.length > 1 && (
                <span className="text-quiet">
                  . {formatCount(chosenMark.items.indexOf(picked) + 1)} of {formatCount(chosenMark.items.length)} in this mark
                </span>
              )}
            </p>
            {chosenMark && chosenMark.items.length > 1 && (
              <span className="flex flex-none gap-1.5">
                <Arrow label="Previous in this mark" onClick={() => along(-1)} />
                <Arrow label="Next in this mark" forward onClick={() => along(1)} />
              </span>
            )}
          </div>
        )}
      </section>

      {only ? (
        <OneFace scan={scan} appearance={picked} span={spanClock(picked)} video={several ? videos.one(keyOf(picked)) : null} foundAt={byRank.get(picked.best_rank)?.time_s ?? picked.start_s}>
          {togglePictures(picked)}
          {open.has(picked.best_rank) && pictures(picked)}
        </OneFace>
      ) : (
        <>
          {hidden > 0 && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-1">
              <p>
                <strong className="font-semibold">
                  Showing the {formatCount(shown.length)} closest of {formatCount(appearances.length)}.
                </strong>{' '}
                <span className="text-quiet">
                  {formatCount(hidden)} {plural(hidden, 'is', 'are')} not loaded yet:{' '}
                  <span aria-hidden="true" className="inline-block h-3 w-[18px] rounded-full border-[1.5px] border-ink bg-card align-[-1px]" />{' '}
                  {partly ? 'the unfilled marks, and the unfilled part of joined ones.' : hidden === 1 ? 'the unfilled mark.' : 'the unfilled marks.'}
                </span>
              </p>
              <Button size="small" onClick={showMore}>
                Show more
              </Button>
            </div>
          )}
          <ul
            aria-label="Faces, closest first"
            className="grid grid-cols-[repeat(auto-fill,minmax(104px,1fr))] gap-x-2.5 gap-y-3.5 pt-1.5 md:grid-cols-[repeat(auto-fill,minmax(150px,1fr))] [&_button]:scroll-mt-(--covered)"
            style={{ '--covered': `${covered}px` } as CSSProperties}
          >
            {shown.map((a, i) => {
              const on = a === picked
              return (
                <Fragment key={a.best_rank}>
                  <li id={`${scan.id}-face-${a.best_rank}`} className="flex min-w-0 scroll-mt-(--covered) flex-col gap-1">
                    <button
                      type="button"
                      aria-pressed={on}
                      onClick={() => {
                        setChosen(a.best_rank)
                        setNext({ show: 'mark', rank: a.best_rank })
                      }}
                      className="group flex cursor-pointer flex-col gap-2 rounded-card text-left"
                    >
                      <span className="sr-only">Possible sighting {i + 1}: </span>
                      <span
                        className={cn(
                          'relative block aspect-[4/5] w-full overflow-hidden rounded-photo bg-second md:rounded-card',
                          on && 'outline-[3px] outline-offset-2 outline-ink outline-solid',
                        )}
                      >
                        <Photo src={media.candidateFace(scan.id, a.best_rank)} alt="" lazy />
                      </span>
                      {/* The words go under the picture, so nothing covers the face. */}
                      <span className="block min-w-0 text-label">
                        <strong className="block font-semibold">{spanClock(a)}</strong>{' '}
                        <span className="block">{score(a.score)} similar</span>{' '}
                        {several && <span className="line-clamp-2 [overflow-wrap:anywhere] text-quiet">{videos.one(keyOf(a))}</span>}
                      </span>
                    </button>
                    {togglePictures(a)}
                  </li>
                  {open.has(a.best_rank) && <li className="col-span-full">{pictures(a)}</li>}
                </Fragment>
              )
            })}
          </ul>
          {hidden > 0 && (
            <Button className="self-start" onClick={showMore}>
              Show more <span className="font-normal">({formatCount(hidden)} left)</span>
            </Button>
          )}
        </>
      )}

      <Disclosure summary="More details" className="rounded-card bg-card px-4 py-1.5 md:px-6">
        <div className="flex flex-col gap-6 pb-4">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left">
              <thead className="text-quiet">
                <tr>
                  <th className="py-2 pr-4 font-normal">Possible sighting</th>
                  <th className="py-2 pr-4 font-normal">Time in video</th>
                  <th className="py-2 pr-4 font-normal">Similarity</th>
                  <th className="py-2 pr-4 font-normal">Face clarity</th>
                  <th className="py-2 font-normal">Video</th>
                </tr>
              </thead>
              <tbody>
                {shown.flatMap((a, i) =>
                  a.ranks.map((rank) => {
                    const c = byRank.get(rank)
                    if (!c) return null
                    return (
                      <tr key={rank} className="border-t border-second">
                        <td className="py-2 pr-4">{i + 1}</td>
                        <td className="py-2 pr-4">{clock(c.time_s)}</td>
                        <td className="py-2 pr-4">{c.score.toFixed(3)}</td>
                        <td className="py-2 pr-4">{formatPercent(c.quality)}</td>
                        <td className="py-2">{videos.one(keyOf(c))}</td>
                      </tr>
                    )
                  }),
                )}
              </tbody>
            </table>
          </div>
          <SearchNumbers scan={scan} />
        </div>
      </Disclosure>
    </>
  )
}

/** How long a video is; worked out from a result if the video is no longer in the list. */
function durationOf(known: number | undefined, appearances: Appearance[]): number {
  if (known) return known
  const last = appearances.reduce((a, b) => (a.end_position > b.end_position ? a : b))
  return last.end_position > 0 ? last.end_s / last.end_position : last.end_s
}

function Arrow({ label, forward, onClick }: { label: string; forward?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="grid h-11 w-11 cursor-pointer place-items-center rounded-button bg-second hover:bg-switcher"
    >
      <svg aria-hidden="true" width="8" height="14" viewBox="0 0 8 14" fill="none" className={forward ? 'rotate-180' : undefined}>
        <path d="M7 1L1 7l6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
  )
}

/** Every picture of one possible sighting, in time order. */
function AllPictures({
  scan,
  appearance: a,
  byRank,
  count,
  title,
  score,
  onMore,
}: {
  scan: Scan
  appearance: Appearance
  byRank: Map<number, Candidate>
  count: number
  title: string
  score: (value: number) => string
  onMore: () => void
}): ReactNode {
  return (
    <div id={`${scan.id}-pictures-${a.best_rank}`} className="flex flex-col gap-3 rounded-card bg-card p-4">
      <div>
        <h3 className="font-semibold">
          All {formatCount(a.ranks.length)} pictures, {title}
        </h3>
        <p className="text-quiet">In time order. Check each one: someone else could be among them.</p>
      </div>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(112px,1fr))] gap-2.5">
        {a.ranks.slice(0, count).map((rank) => {
          const c = byRank.get(rank)
          if (!c) return null
          return (
            <li key={rank} className="flex min-w-0 flex-col gap-1.5">
              <div className="relative aspect-[4/5] overflow-hidden rounded-field bg-second">
                <Photo src={media.candidateFace(scan.id, rank)} alt={`Face found at ${videoTimeWords(c.time_s)}`} lazy />
              </div>
              <p className="text-label">
                <strong className="block font-semibold">{clock(c.time_s)}</strong>
                <span className="block">{score(c.score)}</span>
              </p>
            </li>
          )
        })}
      </ul>
      {count < a.ranks.length && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <p className="text-quiet">
            Showing {formatCount(count)} of {formatCount(a.ranks.length)} pictures.
          </p>
          <Button variant="text" size="small" className="-ml-1.5" onClick={onMore}>
            Show {formatCount(Math.min(PICTURE_STEP, a.ranks.length - count))} more
          </Button>
        </div>
      )}
    </div>
  )
}
