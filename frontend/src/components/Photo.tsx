import { useState } from 'react'

import { cn } from '../lib/cn'

/**
 * A real photo (a person, a camera picture, a search result), in colour and unfiltered.
 * It fills its positioned parent, cut to fit unless `whole`. If the picture is missing it shows a plain drawn figure.
 */
export function Photo({
  src,
  alt,
  className,
  whole,
}: {
  src: string | null | undefined
  alt: string
  className?: string
  /** Show all of the picture, however its shape differs from the box. */
  whole?: boolean
}) {
  const [failed, setFailed] = useState<string | null>(null)
  if (!src || failed === src) return <MissingPhoto label={alt} />
  return (
    <img
      src={src}
      alt={alt}
      onError={() => setFailed(src)}
      className={cn('absolute inset-0 h-full w-full', whole ? 'object-contain' : 'object-cover', className)}
    />
  )
}

/** Head and shoulders drawn in the palette, used where a picture cannot be shown. */
export function MissingPhoto({ label }: { label: string }) {
  return (
    <span role="img" aria-label={`${label} (picture not available)`} className="absolute inset-0 overflow-hidden bg-second">
      <span className="absolute top-[22%] left-1/2 aspect-square w-[34%] -translate-x-1/2 rounded-full bg-switcher" />
      <span className="absolute top-[62%] left-1/2 h-[60%] w-[72%] -translate-x-1/2 rounded-t-[50%] bg-switcher" />
    </span>
  )
}
