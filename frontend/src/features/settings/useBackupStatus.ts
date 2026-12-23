import { useCallback, useEffect, useState } from 'react'

import { api } from '../../api/client'
import type { BackupStatus } from '../../api/types'

const POLL_MS = 1000

/** The backup status, kept up to date while a backup is being made. */
export function useBackupStatus(enabled = true) {
  const [status, setStatus] = useState<BackupStatus | null>(null)
  const [problem, setProblem] = useState('')
  const load = useCallback(
    () =>
      api.backups().then(
        (s) => {
          setStatus(s)
          setProblem('')
        },
        (error) => setProblem(error instanceof Error ? error.message : String(error)),
      ),
    [],
  )
  useEffect(() => {
    if (enabled) void load()
  }, [enabled, load])
  useEffect(() => {
    if (!status?.running) return
    const timer = setInterval(() => void load(), POLL_MS)
    return () => clearInterval(timer)
  }, [status?.running, load])
  return { status, setStatus, problem, load }
}
