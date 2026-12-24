import { useEffect, useRef, useState } from 'react'

import type { Alert } from '../../api/types'
import { useStore } from '../../state/context'
import { subjectById } from '../../state/selectors'
import type { Enlarged } from './EnlargedPictures'

/** What a picture was opened from, so it can close with a reason when that changes. */
interface OpenPicture {
  which: Enlarged
  id: string
  revision: number
  named: boolean
}

const WHY = {
  discarded: 'That sighting was discarded, so its large picture was closed.',
  answered: 'Someone else changed this sighting, so its large picture was closed.',
  person: 'The person’s details changed, so the large picture was closed.',
}

/**
 * The large picture of a sighting. If the sighting is answered, discarded or loses its person
 * meanwhile, it closes and `onClosed` is told why.
 */
export function useEnlargedPicture(alert: Alert | undefined, onClosed: (why: string) => void) {
  const { state } = useStore()
  const [picture, setPicture] = useState<OpenPicture | null>(null)
  const openedFrom = useRef<HTMLElement | null>(null)
  const now = picture && state.alerts.find((a) => a.id === picture.id)
  const named = now ? subjectById(state, now.subject_id) !== undefined : false
  const stale = picture && (!now ? 'discarded' : now.revision !== picture.revision ? 'answered' : named !== picture.named ? 'person' : null)

  const [reason, setReason] = useState<{ why: string } | null>(null)
  if (stale) {
    setPicture(null)
    setReason({ why: WHY[stale] })
  }
  const closed = useRef(onClosed)
  useEffect(() => {
    closed.current = onClosed
  })
  useEffect(() => {
    if (reason) closed.current(reason.why)
  }, [reason])

  const enlarge = (which: Enlarged) => (from: HTMLButtonElement) => {
    if (!alert) return
    openedFrom.current = from
    setPicture({ which, id: alert.id, revision: alert.revision, named: subjectById(state, alert.subject_id) !== undefined })
  }
  const close = () => {
    setPicture(null)
    requestAnimationFrame(() => openedFrom.current?.focus({ preventScroll: true }))
  }
  return { which: picture ? picture.which : null, enlarge, close }
}
