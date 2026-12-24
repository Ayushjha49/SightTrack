import type { Scan } from '../../api/types'
import { Details } from '../../components/ui'
import { formatCount } from '../../lib/format'
import { falseAlarmLabel } from '../../lib/matching'
import { SCORE_MEANING } from '../../lib/score'

/** The numbers behind a search, under "More details". */
export function SearchNumbers({ scan }: { scan: Scan }) {
  const result = scan.result!
  return (
    <div className="flex flex-col gap-3">
      <Details
        rows={[
          ['Faces checked', formatCount(result.faces_searched)],
          ['Too unclear to use', formatCount(scan.faces_unclear)],
          [
            'Closest similarity',
            result.best_score !== null
              ? result.best_score.toFixed(3)
              : scan.faces_unclear > 0
                ? 'None compared'
                : 'No faces were found',
          ],
          ['Needed for a match', result.threshold.toFixed(3)],
          ['Wrong alerts allowed', falseAlarmLabel(result.target_fpir)],
          ['Search number', scan.id],
        ]}
      />
      <p className="text-quiet">{SCORE_MEANING}</p>
    </div>
  )
}
