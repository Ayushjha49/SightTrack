import { useNavigate } from 'react-router-dom'

import { Button } from '../../components/ui'
import { useScoreNumber } from '../../components/useScore'
import { useStore } from '../../state/context'
import { newSightings, subjectById } from '../../state/selectors'
import { sightingName } from './words'

/**
 * A bar at the top instead of a pop-up, so a new sighting never covers or replaces the one
 * being checked. Closing it leaves the sightings in "To check".
 */
export function NewSightingsBar() {
  const { state, actions } = useStore()
  const navigate = useNavigate()
  const score = useScoreNumber()
  const fresh = newSightings(state)
  if (fresh.length === 0) return null

  const one = fresh.length === 1
  const text = one
    ? `New sighting: is this ${sightingName(fresh[0], subjectById(state, fresh[0].subject_id))}? ${score(fresh[0].similarity)}`
    : `${fresh.length} new sightings`

  const checkNow = () => {
    if (one) {
      navigate(`/sightings/${fresh[0].id}`)
    } else {
      actions.dismissNewSightings()
      navigate(`/sightings/${fresh[fresh.length - 1].id}?show=to-check`)
    }
  }

  return (
    <div role="status" aria-live="polite" className="animate-appear">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-card bg-attention-soft px-[26px] py-3">
        <p className="min-w-0 flex-1 text-large font-semibold [overflow-wrap:anywhere]">{text}</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" size="small" onClick={checkNow}>
            Check now
          </Button>
          <Button variant="white" size="small" onClick={actions.dismissNewSightings} aria-label="Close this message">
            Close
          </Button>
        </div>
      </div>
    </div>
  )
}
