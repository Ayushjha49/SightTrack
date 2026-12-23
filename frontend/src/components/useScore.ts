import { scoreNumber } from '../lib/score'
import { useStore } from '../state/context'

/** The threshold in use now, or null while the app hasn't heard it from the server yet. */
export function useThresholdNow(): number | null {
  const { state } = useStore()
  return state.system ? state.system.threshold : null
}

/** Only the number, "71%", read with the threshold in use now. */
export function useScoreNumber(): (score: number) => string {
  const now = useThresholdNow()
  return (score: number) => scoreNumber(score, now)
}
