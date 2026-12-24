import { cn } from '../lib/cn'
import { onBar, scoreTexts } from '../lib/score'
import { useThresholdNow } from './useScore'

/**
 * The match score: the big number, the level needed, and what the score is not. The bar runs
 * from 0 to 100%, with a dark mark at the level needed. It is neutral and says nothing about
 * how good the match is. A screen reader hears "71% similar, 36% needed".
 */
export function ScoreBlock({ score, className }: { score: number; className?: string }) {
  const level = useThresholdNow()
  if (level === null) return null
  const texts = scoreTexts(score, level)
  return (
    <div className={cn('min-w-0', className)}>
      <div className="flex items-center gap-3.5">
        <p className="sr-only">
          {texts.score} similar, {texts.needed} needed.
        </p>
        <span aria-hidden="true" className="flex-none text-percent">
          {texts.score}
        </span>
        <div className="min-w-0 text-label text-quiet">
          <p aria-hidden="true" className="font-semibold text-ink">
            {texts.needed} needed
          </p>
          <p>This is similarity, not certainty.</p>
        </div>
      </div>
      <div aria-hidden="true" className="relative mt-3.5 h-2 rounded-full bg-second">
        <div className="h-full rounded-full bg-score" style={{ width: `${onBar(score)}%` }} />
        <span className="absolute -top-1.5 h-5 w-[3px] -translate-x-1/2 rounded-full bg-ink" style={{ left: `${onBar(level)}%` }} />
      </div>
    </div>
  )
}
