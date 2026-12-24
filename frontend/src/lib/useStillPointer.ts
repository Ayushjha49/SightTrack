import { useCallback, useEffect } from 'react'

/** Set on the page while the mouse hasn't moved; index.css then shows nothing as pointed at. */
const MARK = 'still'

const clear = () => {
  delete document.documentElement.dataset[MARK]
}

const moved = (e: PointerEvent) => {
  // Browsers may also report a move when only the page under the mouse changed.
  if (e.movementX || e.movementY) clear()
}

/**
 * Call the result when the page changes under a mouse that isn't moving, as after an answer:
 * the button that happens to be under it then doesn't look chosen until the mouse moves.
 * Clicking and the keyboard focus work as always.
 */
export function useStillPointer(): () => void {
  useEffect(() => {
    document.addEventListener('pointermove', moved)
    return () => {
      document.removeEventListener('pointermove', moved)
      clear()
    }
  }, [])
  return useCallback(() => {
    document.documentElement.dataset[MARK] = ''
  }, [])
}
