import { media } from '../../api/client'
import { PhotoDropZone } from '../../components/PhotoDropZone'
import { Button } from '../../components/ui'
import { cn } from '../../lib/cn'
import { countWord } from '../../lib/format'
import type { usePhotoSearch } from './usePhotoSearch'

/** "Use a photo": drop or choose one. With several faces, the person picks the one to look for. */
export function SearchPhoto({ photoSearch }: { photoSearch: ReturnType<typeof usePhotoSearch> }) {
  const { search, busy, problem, give, chooseFace, drop } = photoSearch
  const several = search !== null && search.faces.length > 1
  return (
    <div className="flex flex-col gap-3">
      {!search ? (
        <PhotoDropZone
          title={busy ? 'Finding the face…' : 'Drop a photo here, or choose one'}
          hint="A clear photo of their face"
          disabled={busy}
          onPhoto={(file) => void give(file)}
        />
      ) : (
        <>
          {/* The photo at its own shape; the outlines show the faces found, nothing covers them. */}
          <div className="relative w-full max-w-[360px] overflow-hidden rounded-photo bg-second" style={{ aspectRatio: `${search.width} / ${search.height}` }}>
            <img src={media.searchPhoto(search.id)} alt="Your photo" className="absolute inset-0 h-full w-full object-contain" />
            {search.faces.map((face, i) => {
              const [x1, y1, x2, y2] = face.bbox
              const chosen = search.face === i
              // Centred on the face, and at least 44 pixels so a small face is easy to pick.
              const box = {
                left: `${((x1 + x2) / 2) * 100}%`,
                top: `${((y1 + y2) / 2) * 100}%`,
                width: `max(44px, ${(x2 - x1) * 100}%)`,
                height: `max(44px, ${(y2 - y1) * 100}%)`,
                transform: 'translate(-50%, -50%)',
              }
              return several ? (
                <button
                  key={i}
                  type="button"
                  disabled={busy}
                  aria-pressed={chosen}
                  aria-label={`Face ${i + 1} of ${search.faces.length}${chosen ? ', chosen' : ''}`}
                  onClick={() => void chooseFace(i)}
                  style={box}
                  className={cn(
                    'absolute cursor-pointer rounded-chip',
                    chosen ? 'border-[3px] border-attention' : 'border-2 border-card hover:border-attention',
                  )}
                />
              ) : (
                <span key={i} style={box} aria-hidden="true" className="absolute rounded-chip border-[3px] border-attention" />
              )
            })}
          </div>
          <p className={several && search.face === null ? 'font-semibold' : 'text-quiet'}>
            {several
              ? search.face === null
                ? `${countWord(search.faces.length)} faces in this photo. Choose the one to look for.`
                : `Face ${search.face + 1} of ${search.faces.length} chosen. Choose another face to change it.`
              : 'This face will be looked for.'}
          </p>
          <div className="flex flex-wrap gap-2">
            <PhotoDropZone title="Choose another photo" asButton disabled={busy} onPhoto={(file) => void give(file)} />
            <Button variant="quietText" onClick={drop}>
              Remove
            </Button>
          </div>
        </>
      )}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <p className="text-quiet">
        Only for this search: nobody is added to People, and cameras don’t look for this face. The photo is deleted when
        you leave this page, sign out, or after an hour.
      </p>
    </div>
  )
}
