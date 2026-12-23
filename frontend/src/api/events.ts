// Live events from the backend WebSocket, with automatic reconnection.

import { useEffect, useRef } from 'react'

import type { ServerEvent } from './types'

const RETRY_MS = 2000
const SIGNED_OUT = 4401 // the server closed the connection because the session ended

export function useServerEvents(
  enabled: boolean,
  onEvent: (event: ServerEvent) => void,
  onConnection: (connected: boolean) => void,
  onSignedOut: () => void,
) {
  const handlers = useRef({ onEvent, onConnection, onSignedOut })
  useEffect(() => {
    handlers.current = { onEvent, onConnection, onSignedOut }
  })

  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let stopped = false

    const connect = () => {
      const protocol = location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${protocol}://${location.host}/api/ws`)
      socket.onopen = () => handlers.current.onConnection(true)
      socket.onmessage = (message) => handlers.current.onEvent(JSON.parse(message.data))
      socket.onclose = (closed) => {
        handlers.current.onConnection(false)
        if (closed.code === SIGNED_OUT) handlers.current.onSignedOut()
        else if (!stopped) retry = setTimeout(connect, RETRY_MS)
      }
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(retry)
      socket?.close()
    }
  }, [enabled])
}
