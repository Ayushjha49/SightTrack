import { useRef, useState, type ReactNode } from 'react'

import { media } from '../../api/client'
import type { Appearance, Scan } from '../../api/types'
import { clock, videoTimeWords } from '../../lib/format'
import { scoreTexts } from '../../lib/score'
import { DeskFaces } from '../today/DeskPictures'
import { EnlargedPictures } from '../today/EnlargedPictures'
import type { SightingPictures } from '../today/pictures'
import { useLookedFor } from './names'

/** With one result, the photo looked for is beside the face that was found. */
export function OneFace({
  scan,
  appearance,
  span,
  video,
  foundAt,
  children,
}: {
  scan: Scan
  appearance: Appearance
  span: string
  /** Which video it is in, when several were searched. */
  video: string | null
  /** When the picture shown is from, in seconds: not when the sighting starts. */
  foundAt: number
  children: ReactNode
}) {
  const person = useLookedFor()(scan.template_id)
  const [noCrop, setNoCrop] = useState<string | null>(null) // a crop that isn't there
  const [large, setLarge] = useState(false)
  const from = useRef<HTMLElement | null>(null)
  const cropped = person.face !== null && person.face !== noCrop
  const found = {
    src: media.candidateFace(scan.id, appearance.best_rank),
    alt: `Face found at ${videoTimeWords(foundAt)}`,
    caption: `Found at ${clock(foundAt)}`,
  }
  const pictures: SightingPictures = {
    saved: {
      src: cropped ? person.face : person.whole,
      whole: cropped ? person.whole : null,
      // The photo given for a search is always shown whole.
      uncut: true,
      alt: `${person.caption} of ${person.name.replace(/^The person/, 'the person')}`,
      caption: person.caption,
    },
    seen: found,
    scene: found,
  }
  const { score, needed } = scoreTexts(appearance.score, scan.result!.threshold)
  return (
    <>
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-center md:gap-9 md:rounded-card md:bg-ink md:p-[18px]">
        <div className="rounded-card bg-ink p-2 md:grid md:h-[348px] md:w-[min(560px,64%)] md:rounded-none md:p-0">
          <DeskFaces
            pictures={pictures}
            short={false}
            onNoCrop={setNoCrop}
            onEnlarge={(button) => {
              from.current = button
              setLarge(true)
            }}
          />
        </div>
        <p className="min-w-0 px-1 md:text-card">
          <strong className="block text-subheading">{span}</strong>
          <span className="block">
            {score} similar, {needed} needed
          </span>
          {video && <span className="block [overflow-wrap:anywhere] text-quiet md:text-switcher">{video}</span>}
        </p>
      </div>
      {children}
      <EnlargedPictures
        open={large ? 'faces' : null}
        title={`${span}, ${score} similar`}
        pictures={pictures}
        onNoCrop={setNoCrop}
        onClose={() => {
          setLarge(false)
          requestAnimationFrame(() => from.current?.focus({ preventScroll: true }))
        }}
      />
    </>
  )
}
