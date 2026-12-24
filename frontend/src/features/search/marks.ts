// Where possible sightings go on a video's timeline: which marks join, how big each one is to
// press, and the times written under the line. Pure functions, in pixels.

import type { Appearance } from '../../api/types'

export interface Mark {
  /** The possible sightings in this mark, in time order. */
  items: Appearance[]
  /** Where they really are along the line. */
  from: number
  to: number
  /** The part that can be pressed. It never leaves the line or reaches another mark's. */
  left: number
  width: number
}

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))

/** The part to press: at least `size` wide, around the middle of the mark, and inside the line. */
function pressable(from: number, to: number, line: number, size: number) {
  const width = Math.min(line, Math.max(size, to - from))
  return { left: clamp((from + to) / 2 - width / 2, 0, line - width), width }
}

/**
 * One mark for each possible sighting of a video, joined where the parts to press would overlap.
 * The two that make the smallest mark join first, so many close together become several marks
 * and not one long one.
 */
export function joinMarks(appearances: Appearance[], line: number, size: number): Mark[] {
  if (line <= 0) return []
  const make = (items: Appearance[], from: number, to: number): Mark => ({ items, from, to, ...pressable(from, to, line, size) })
  const marks = appearances
    .map((a) => {
      const from = clamp(a.start_position, 0, 1) * line
      return make([a], from, Math.max(from, clamp(a.end_position, 0, 1) * line))
    })
    .sort((a, b) => a.from - b.from || a.to - b.to)
  for (;;) {
    let best = -1
    let smallest = Infinity
    for (let i = 0; i + 1 < marks.length; i++) {
      const [a, b] = [marks[i], marks[i + 1]]
      if (a.left + a.width <= b.left + 0.01) continue
      const length = Math.max(a.to, b.to) - a.from
      if (length < smallest) [best, smallest] = [i, length]
    }
    if (best < 0) return marks
    const [a, b] = [marks[best], marks[best + 1]]
    marks.splice(best, 2, make([...a.items, ...b.items], a.from, Math.max(a.to, b.to)))
  }
}

/** The coloured part of a mark: its real length, but never too short to see. */
export function bandOf(mark: Mark, line: number, shortest: number) {
  return pressable(mark.from, mark.to, line, shortest)
}

/** A point in a video as "8:02", or "1:08:02" after an hour. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  const two = (n: number) => String(n).padStart(2, '0')
  const [h, m] = [Math.floor(s / 3600), Math.floor(s / 60) % 60]
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`
}

const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200]

/** Round times to write under the line, at least `apart` pixels from each other and from the end. */
export function timesUnder(duration: number, line: number, apart: number): number[] {
  if (line <= 0 || duration <= 0) return []
  const wanted = (apart / line) * duration
  const step = STEPS.find((s) => s >= wanted) ?? Math.ceil(wanted / 86400) * 86400
  const times: number[] = []
  for (let t = 0; t + wanted <= duration; t += step) times.push(t)
  return times.length ? times : [0]
}
