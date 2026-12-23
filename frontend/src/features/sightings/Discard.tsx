// Discarding sightings (owners). Pictures are deleted first; a sighting whose pictures can't be
// deleted is kept, and the person is told so.

import { useState } from 'react'

import type { Alert } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Button } from '../../components/ui'
import { useStore } from '../../state/context'
import { DISCARD_QUESTION, DISCARD_WORDS } from './words'

/** "Discard" on one sighting, asking first. `onDone` runs once it is gone. */
export function DiscardSighting({ alert, onDone }: { alert: Alert; onDone: () => void }) {
  const { state, actions } = useStore()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  if (state.role !== 'owner') return null

  const discard = async () => {
    setBusy(true)
    setProblem('')
    try {
      const result = await actions.discardAlerts([alert.id])
      setAsking(false)
      if (result.kept.length) setProblem('Its pictures couldn’t be deleted, so the sighting was kept. Try again later.')
      else onDone()
    } catch (error) {
      setAsking(false)
      setProblem(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <Button size="small" variant="quietText" onClick={() => setAsking(true)}>
        Discard
      </Button>
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <ConfirmDialog
        open={asking}
        title={DISCARD_QUESTION}
        confirmLabel={busy ? 'Discarding…' : 'Discard'}
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void discard()}
      >
        {DISCARD_WORDS}
      </ConfirmDialog>
    </div>
  )
}
