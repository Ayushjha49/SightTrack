// The match score as people read it: the similarity as a percentage ("71%"), next to the level
// needed, which is the threshold in use now. Only what is shown changes; matching doesn't.

const round = (percent: number) => Math.floor(percent + 0.5)

/**
 * "71%" and "36%". If the two would round to the same number but aren't equal, both get one
 * decimal ("36.4%" and "36.0%"), so a score never looks equal to the level when it isn't.
 */
export function scoreTexts(score: number, threshold: number): { score: string; needed: string } {
  const s = score * 100
  const t = threshold * 100
  const decimals = round(s) === round(t) && score !== threshold ? 1 : 0
  const text = (value: number) => {
    const shown = value.toFixed(decimals)
    return `${shown === '-0' || shown === '-0.0' ? shown.slice(1) : shown}%`
  }
  return { score: text(s), needed: text(t) }
}

/** Where a value sits on a bar from 0 to 100%: never below 0 or above 100. */
export const onBar = (value: number) => Math.min(100, Math.max(0, value * 100))

/** The one sentence that says what the score is. */
export const SCORE_MEANING =
  'This is how similar the two faces are, not how sure the app is that it’s the same person.'

/** Only the number, "71%", for small pictures, rows and bars. Never laid over a face. */
export function scoreNumber(score: number, threshold: number | null): string {
  return threshold === null ? `${Math.floor(score * 100 + 0.5)}%` : scoreTexts(score, threshold).score
}
