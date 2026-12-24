import { useEffect, useRef } from 'react'

/** For a list that scrolls by itself: keeps the chosen row (aria-current) in sight, and never moves the page. */
export function useKeepInSight<T extends HTMLElement>(chosenId: string | null | undefined) {
  const list = useRef<T>(null)
  useEffect(() => {
    const box = list.current
    const row = box?.querySelector<HTMLElement>('[aria-current]')
    if (!box || !row) return
    const [b, r] = [box.getBoundingClientRect(), row.getBoundingClientRect()]
    if (r.top < b.top) box.scrollTop -= b.top - r.top
    else if (r.bottom > b.bottom) box.scrollTop += r.bottom - b.bottom
    if (r.left < b.left) box.scrollLeft -= b.left - r.left
    else if (r.right > b.right) box.scrollLeft += r.right - b.right
  }, [chosenId])
  return list
}
