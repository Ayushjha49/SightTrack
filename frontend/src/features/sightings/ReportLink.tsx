import type { Alert } from '../../api/types'
import { ButtonLink } from '../../components/ui'

/** Opens the printable report; the browser's print window offers "Save as PDF". */
export function ReportLink({ alert, short }: { alert: Alert; short?: boolean }) {
  const button = (
    <ButtonLink to={`/sightings/${alert.id}/report`} size="small">
      Save as PDF
    </ButtonLink>
  )
  if (short) return button
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {button}
      <p className="min-w-0 flex-[1_1_14rem] text-quiet">A printable report of this sighting, for A4 or Letter paper.</p>
    </div>
  )
}
