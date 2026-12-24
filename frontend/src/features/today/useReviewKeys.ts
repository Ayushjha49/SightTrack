import { useEffect, useRef } from 'react'

import type { Answer } from '../../state/review'

const ANSWER_KEYS: Record<string, Answer> = { '1': 'confirmed', '2': 'rejected', '3': 'escalated' }

/**
 * 1 It's them, 2 Someone else, 3 Not sure, U Undo. Nothing happens while typing, while a dialog
 * is open, when a key is held down, or together with Cmd, Ctrl or Alt.
 */
export function useReviewKeys(onAnswer: (answer: Answer) => void, onUndo: () => void) {
  const handlers = useRef({ onAnswer, onUndo })
  useEffect(() => {
    handlers.current = { onAnswer, onUndo }
  })
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.repeat || e.isComposing || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return
      if ((e.target as Element | null)?.closest?.('input, textarea, select, [contenteditable]')) return
      if (document.querySelector('dialog[open]')) return
      const answer = ANSWER_KEYS[e.key]
      if (answer) handlers.current.onAnswer(answer)
      else if (e.key.toLowerCase() === 'u') handlers.current.onUndo()
      else return
      e.preventDefault()
    }
    document.addEventListener('keydown', press)
    return () => document.removeEventListener('keydown', press)
  }, [])
}
