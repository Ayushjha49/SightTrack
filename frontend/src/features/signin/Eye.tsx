import { useEffect, useRef } from 'react'

// How far the pupil may move from the middle of the eye, in drawing units.
const REACH_X = 110
const REACH_Y = 38

/**
 * A big eye that follows the mouse anywhere on the screen, looks at the name field
 * (`fieldId`) when it gets focus, blinks now and then, and keeps its eye shut while a
 * password is typed. It changes attributes directly (no React state), so the mouse never
 * re-renders the form. With "reduce motion" on it never moves: it only shuts and opens at
 * once. Decoration only: hidden from screen readers.
 */
export function Eye({ fieldId }: { fieldId: string }) {
  const svg = useRef<SVGSVGElement>(null)
  const pupil = useRef<SVGGElement>(null)

  // Shut while a password field has focus, open again when focus leaves it.
  useEffect(() => {
    const drawing = svg.current
    if (!drawing) return
    const isPassword = (el: EventTarget | Element | null) => el instanceof HTMLInputElement && el.type === 'password'
    const shut = (closed: boolean) => drawing.toggleAttribute('data-closed', closed)
    const onFocusIn = (e: FocusEvent) => shut(isPassword(e.target))
    const onFocusOut = (e: FocusEvent) => {
      if (!isPassword(e.relatedTarget)) shut(false)
    }
    shut(isPassword(document.activeElement))
    document.addEventListener('focusin', onFocusIn)
    document.addEventListener('focusout', onFocusOut)
    return () => {
      document.removeEventListener('focusin', onFocusIn)
      document.removeEventListener('focusout', onFocusOut)
    }
  }, [])

  useEffect(() => {
    const drawing = svg.current
    const look = pupil.current
    if (!drawing || !look) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

    const place = (x: number, y: number) => look.setAttribute('transform', `translate(${x.toFixed(1)} ${y.toFixed(1)})`)

    // The field is beside the eye on a wide screen and below it on a phone.
    const lookAtField = () => {
      const field = document.getElementById(fieldId)
      const below = field ? field.getBoundingClientRect().top >= drawing.getBoundingClientRect().bottom : false
      if (below) place(0, 38)
      else place(92, 10)
    }

    let frame = 0
    let mouse: { x: number; y: number } | null = null
    const follow = () => {
      frame = 0
      if (!mouse) return
      const box = drawing.getBoundingClientRect()
      const dx = mouse.x - (box.left + box.width / 2)
      const dy = mouse.y - (box.top + box.height / 2)
      const d = Math.hypot(dx, dy)
      if (d === 0 || box.width === 0) return place(0, 0)
      const k = Math.min(1, d / (0.6 * box.width))
      place((dx / d) * k * REACH_X, (dy / d) * k * REACH_Y)
    }
    // At most one update per frame, however fast the mouse moves.
    const onMove = (e: MouseEvent) => {
      mouse = { x: e.clientX, y: e.clientY }
      if (!frame) frame = requestAnimationFrame(follow)
    }
    const onFocus = (e: FocusEvent) => {
      if (e.target instanceof HTMLElement && e.target.id === fieldId) lookAtField()
    }

    if (document.activeElement?.id === fieldId) lookAtField() // focused on opening
    window.addEventListener('mousemove', onMove, { passive: true })
    document.addEventListener('focusin', onFocus)
    return () => {
      window.removeEventListener('mousemove', onMove)
      document.removeEventListener('focusin', onFocus)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [fieldId])

  return (
    <svg
      ref={svg}
      viewBox="0 0 600 400"
      aria-hidden="true"
      focusable="false"
      className="group block w-full max-w-[680px]"
    >
      {/* Shutting is its own layer, so a blink and a shut eye never fight over one transform. */}
      <g className="origin-[300px_200px] [transform-box:view-box] group-data-closed:scale-y-[0.04] motion-safe:transition-[scale] motion-safe:duration-200 motion-safe:ease-out">
        <g className="lid origin-[300px_200px] [transform-box:view-box] motion-safe:animate-blink group-data-closed:animate-none">
          <path
            fill="#FF9466"
            d="M10 200 C110 60 200 14 300 14 C400 14 490 60 590 200 C490 340 400 386 300 386 C200 386 110 340 10 200 Z"
          />
          <g ref={pupil} transform="translate(0 0)">
            <circle cx="300" cy="200" r="122" fill="#1D1916" />
            <circle cx="346" cy="156" r="26" fill="#F4F1EC" />
          </g>
        </g>
      </g>
    </svg>
  )
}
