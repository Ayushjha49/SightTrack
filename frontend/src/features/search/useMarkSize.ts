import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'

const TOUCH = '(max-width: 767px), (pointer: coarse)'

function subscribe(onChange: () => void) {
  const list = window.matchMedia(TOUCH)
  list.addEventListener('change', onChange)
  return () => list.removeEventListener('change', onChange)
}

/** How large a mark is to press, in pixels: a fingertip on a phone or tablet, less with a mouse. */
export function useMarkSize(): number {
  return useSyncExternalStore(subscribe, () => window.matchMedia(TOUCH).matches) ? 44 : 24
}

/** The width of an element, kept up to date. 0 until it is measured, before anything is drawn. */
export function useWidth<T extends HTMLElement>() {
  const element = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const box = element.current
    if (!box) return
    const measure = () => setWidth(box.clientWidth)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => observer.disconnect()
  }, [])
  return [element, width] as const
}
