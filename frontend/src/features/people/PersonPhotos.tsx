import { useState } from 'react'

import { ApiError, media } from '../../api/client'
import type { SubjectDetail, SubjectPhoto } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { PhotoDropZone } from '../../components/PhotoDropZone'
import { Button, Card, Note, PhotoLabel } from '../../components/ui'
import { shortDate } from '../../lib/format'
import { useIsOwner, useStore } from '../../state/context'

const message = (error: unknown) => (error instanceof Error ? error.message : String(error))

/**
 * All of a person's photos (up to 5). The cameras use every one of them; the main photo is
 * the one shown around the app. Photos have fixed ids, so the right one is always changed.
 */
export function PersonPhotos({ person }: { person: SubjectDetail }) {
  const { actions } = useStore()
  const owner = useIsOwner()
  const [busy, setBusy] = useState<string | null>(null) // what is being done, in words
  const [problem, setProblem] = useState('')
  const [check, setCheck] = useState<{ file: File; text: string } | null>(null)
  const [removing, setRemoving] = useState<SubjectPhoto | null>(null)
  const count = person.photo_list.length
  const full = count >= person.max_photos

  const run = async (doing: string, change: () => Promise<unknown>) => {
    setBusy(doing)
    setProblem('')
    try {
      await change()
    } catch (error) {
      setProblem(message(error))
    } finally {
      setBusy(null)
    }
  }

  const add = (file: File, confirm = false) =>
    run('Checking the photo…', async () => {
      try {
        await actions.photos.add(person.id, file, confirm)
        setCheck(null)
      } catch (error) {
        // The face may be someone else: ask before adding it.
        if (error instanceof ApiError && error.status === 428) setCheck({ file, text: error.message })
        else throw error
      }
    })

  const remove = (photo: SubjectPhoto) =>
    run('Removing the photo…', async () => {
      try {
        await actions.photos.remove(person.id, photo.id)
      } finally {
        setRemoving(null)
      }
    })

  return (
    <Card label="Their photos" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-subheading">Photos</h2>
        <p className="text-quiet">
          {count} of {person.max_photos}
        </p>
      </div>
      {count > 1 && (
        <p className="text-quiet">
          The cameras use all of these photos to recognise {person.name}. The main photo is the one shown in the app.
        </p>
      )}

      {/* With one photo, it is already shown large above: say so instead of showing it again. */}
      {count === 1 && (
        <p>
          Their only photo is the one shown above, added {shortDate(person.photo_list[0].added_at)} by{' '}
          {person.photo_list[0].added_by}.
        </p>
      )}
      {/* Below 360px wide each photo is a row (picture on the left), so nothing gets squeezed. */}
      {count > 1 && (
      <ul className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 sm:grid-cols-3 lg:grid-cols-5">
        {person.photo_list.map((photo, i) => (
          <li key={photo.id} className="flex min-w-0 items-start gap-3 min-[360px]:flex-col min-[360px]:items-stretch min-[360px]:gap-2">
            <div className="relative aspect-[4/5] w-24 flex-none overflow-hidden rounded-photo bg-second min-[360px]:w-auto">
              <Photo src={media.personPhoto(person.id, photo.id)} alt={`Photo ${i + 1} of ${person.name}`} />
              {photo.main && <PhotoLabel className="max-md:hidden">Main photo</PhotoLabel>}
            </div>
            <div className="flex min-w-0 flex-col gap-2">
              {photo.main && <p className="font-semibold md:hidden">Main photo</p>}
              <p className="text-quiet">
                Added {shortDate(photo.added_at)} by {photo.added_by}
              </p>
              {owner && (
              <div className="flex flex-wrap gap-2">
                {!photo.main && (
                  <Button size="small" disabled={busy !== null} onClick={() => void run('Saving…', () => actions.photos.makeMain(person.id, photo.id))}>
                    Make main
                  </Button>
                )}
                {count > 1 && (
                  <Button size="small" variant="quietText" disabled={busy !== null} onClick={() => setRemoving(photo)}>
                    Remove
                  </Button>
                )}
              </div>
              )}
            </div>
          </li>
        ))}
      </ul>
      )}
      {owner && count === 1 && (
        <p className="text-quiet">A person needs at least one photo, so this one can’t be removed.</p>
      )}

      {!owner ? null : !person.consent_by ? (
        <Note tone="soft">
          <strong className="font-semibold">Record consent before adding photos.</strong>
          <span className="block">Use “Record consent” above, once they have agreed to be recognised by the cameras.</span>
        </Note>
      ) : full ? (
        <p className="text-quiet">
          {person.max_photos} photos is the most a person can have. Remove one to add another.
        </p>
      ) : (
        <PhotoDropZone
          title={busy ?? 'Add a photo'}
          hint={`A clear photo with only ${person.name} in it`}
          disabled={busy !== null}
          onPhoto={(file) => void add(file)}
        />
      )}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}

      <ConfirmDialog
        open={check !== null}
        title="This may be someone else"
        confirmLabel={busy ? 'Adding…' : 'Add it anyway'}
        busy={busy !== null}
        onCancel={() => setCheck(null)}
        onConfirm={() => check && void add(check.file, true)}
      >
        {check?.text}
      </ConfirmDialog>
      <ConfirmDialog
        open={removing !== null}
        title="Remove this photo?"
        confirmLabel={busy ? 'Removing…' : 'Remove'}
        busy={busy !== null}
        onCancel={() => setRemoving(null)}
        onConfirm={() => removing && void remove(removing)}
      >
        The photo is deleted, and the cameras recognise {person.name} from the other {count - 1 === 1 ? 'photo' : `${count - 1} photos`}.
      </ConfirmDialog>
    </Card>
  )
}
