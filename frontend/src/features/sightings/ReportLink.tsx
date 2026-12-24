import type { Alert } from '../../api/types'
import { ButtonLink } from '../../components/ui'

/** Opens the printable report (A4 or Letter); the browser's print window offers "Save as PDF". */
export function ReportLink({ alert }: { alert: Alert }) {
  return (
    <ButtonLink to={`/history/${alert.id}/report`} size="small">
      Save as PDF
    </ButtonLink>
  )
}
