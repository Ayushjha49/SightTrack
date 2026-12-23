import { cn } from '../lib/cn'
import { matchWords } from '../lib/matching'
import { onBar, scoreTexts } from '../lib/score'
import { useThresholdNow } from './useScore'

/**
 * The match score in full: the big number with "Strong match" beside it, and a bar from 0 to
 * 100% filled up to the score, with a dark mark at the level needed. A screen reader hears
 * "71% similar, 36% needed".
 */
export function ScoreBlock({ score, threshold, className }: { score: number; threshold?: number; className?: string }) {
  const now = useThresholdNow()
  const level = threshold ?? now
  if (level === null) return null
  const texts = scoreTexts(score, level)
  const filled = onBar(score)
  const mark = onBar(level)
  return (
    <div className={cn('min-w-0', className)}>
      <p className="flex flex-wrap items-baseline gap-x-3">
        <span className="sr-only">
          {texts.score} similar, {texts.needed} needed.
        </span>
        <span aria-hidden="true" className="text-[40px] leading-none font-medium tracking-[-0.03em]">
          {texts.score}
        </span>
        <span className="font-semibold">{matchWords(score, level)}</span>
      </p>
      <div aria-hidden="true" className="mt-3">
        <div className="relative h-2 rounded-full bg-second">
          <div className="h-full rounded-full bg-score" style={{ width: `${filled}%` }} />
          <span className="absolute -top-1.5 h-5 w-[3px] -translate-x-1/2 rounded-full bg-ink" style={{ left: `${mark}%` }} />
        </div>
        {/* The words under the mark move left as the mark moves right, so they never leave the bar. */}
        <div className="relative mt-1.5 h-5">
          <span
            className="absolute top-0 text-small whitespace-nowrap text-quiet"
            style={{ left: `${mark}%`, transform: `translateX(-${mark}%)` }}
          >
            {texts.needed} needed
          </span>
        </div>
      </div>
    </div>
  )
}
