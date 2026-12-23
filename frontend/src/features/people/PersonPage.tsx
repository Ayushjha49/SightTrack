import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { api, ApiError, media } from '../../api/client'
import type { SubjectDetail } from '../../api/types'
import { ConfirmDialog } from '../../components/Dialog'
import { Photo } from '../../components/Photo'
import { useScoreNumber } from '../../components/useScore'
import { fieldClass } from '../../components/styles'
import { Button, Card, Field, Note, Tag, TextInput } from '../../components/ui'
import { cn } from '../../lib/cn'
import { fullDateTime, seenLabel } from '../../lib/format'
import { qualityWords } from '../../lib/matching'
import { useIsOwner, useStore } from '../../state/context'
import { isPending } from '../../state/selectors'
import { QUIET_LABEL, statusTone, statusWords } from '../sightings/words'
import { PersonPhotos } from './PersonPhotos'

export function PersonPage() {
  const score = useScoreNumber()
  const { subjectId = '' } = useParams()
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const navigate = useNavigate()
  // The last load, kept with the id it was for, so a different person never shows an old error.
  const [load, setLoad] = useState<{ id: string; detail?: SubjectDetail; error?: 'missing' | 'failed' }>({ id: '' })
  const [attempt, setAttempt] = useState(0)
  const [asking, setAsking] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [removeProblem, setRemoveProblem] = useState('')
  const [editing, setEditing] = useState(false)
  // Reload when one of their sightings changes, or their details change (also in another window).
  const listed = state.subjects.find((s) => s.id === subjectId)
  const version = [
    ...state.alerts.filter((a) => a.subject_id === subjectId).map((a) => a.id + a.status),
    listed && JSON.stringify([listed.name, listed.alias, listed.notes, listed.tags, listed.consent_at, listed.photo_list, listed.main_photo]),
  ].join()

  // Also load again when the live connection comes back after the backend was away.
  const connected = state.connected
  useEffect(() => {
    let current = true
    api.subject(subjectId).then(
      (detail) => {
        if (current) setLoad({ id: subjectId, detail })
      },
      (error: unknown) => {
        if (!current) return
        if (error instanceof ApiError && error.status === 404) setLoad({ id: subjectId, error: 'missing' })
        // A failed reload keeps the person already on screen; the app shows the connection problem.
        else setLoad((prev) => (prev.id === subjectId && prev.detail ? prev : { id: subjectId, error: 'failed' }))
      },
    )
    return () => {
      current = false
    }
  }, [subjectId, version, attempt, connected])

  const shown = load.id === subjectId ? load : null
  const detail = shown?.detail ?? null

  // While the load has failed, keep trying every few seconds as well.
  const failed = shown?.error === 'failed'
  useEffect(() => {
    if (!failed) return
    const timer = setTimeout(() => setAttempt((n) => n + 1), 5000)
    return () => clearTimeout(timer)
  }, [failed, attempt])

  const back = (
    <Link to="/people" className="-mb-3 inline-flex min-h-[44px] items-center self-start font-semibold">
      All people
    </Link>
  )

  if (shown?.error === 'missing') {
    return (
      <>
        {back}
        <p className="text-large text-quiet">This person is not on the list any more.</p>
      </>
    )
  }
  if (shown?.error === 'failed') {
    return (
      <>
        {back}
        <div role="status" className="flex flex-col items-start gap-3">
          <p className="text-large text-quiet">Couldn’t load this person. Trying again by itself.</p>
          <Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button>
        </div>
      </>
    )
  }
  if (!detail) {
    return (
      <>
        {back}
        <p className="text-large text-quiet">Loading…</p>
      </>
    )
  }

  const history = detail.history
  const confirmed = history.filter((h) => h.status === 'confirmed').length
  const rejected = history.filter((h) => h.status === 'rejected').length
  const unchecked = history.filter(isPending).length

  const remove = async () => {
    setRemoving(true)
    setRemoveProblem('')
    try {
      await actions.deleteSubject(detail.id)
      navigate('/people')
    } catch (error) {
      // They stay on the list, still watched for; say why so it can be tried again.
      setRemoving(false)
      setAsking(false)
      setRemoveProblem(`Not removed. ${error instanceof Error ? error.message : String(error)}`)
    }
  }

  return (
    <>
      {back}
      <h1 className="text-title-phone [overflow-wrap:anywhere] md:text-title">{detail.name}</h1>
      <div className="flex flex-wrap items-start gap-2.5">
        <Card className="flex flex-[1_1_300px] flex-col gap-4 p-3 md:max-w-[380px]" label="About them">
          <div className="relative aspect-[4/5] overflow-hidden rounded-photo bg-second">
            <Photo src={media.subjectPhoto(detail)} alt={`Main photo of ${detail.name}`} />
          </div>
          <div className="flex flex-col gap-3 px-2 pb-2">
            {editing ? (
              <EditPerson person={detail} onDone={() => setEditing(false)} />
            ) : (
              <>
                {detail.alias && <p className="text-large">Also known as {detail.alias}</p>}
                <p>{qualityWords(detail.quality)}</p>
                <p className="text-quiet">
                  Added by {detail.added_by} on {fullDateTime(detail.added_at)}
                </p>
                <Consent person={detail} />
                {detail.tags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {detail.tags.map((t) => (
                      <Tag key={t}>{t}</Tag>
                    ))}
                  </div>
                )}
                {detail.notes && (
                  <div>
                    <h2 className="font-semibold">Notes</h2>
                    <p className="whitespace-pre-line [overflow-wrap:anywhere]">{detail.notes}</p>
                  </div>
                )}
                {owner && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button onClick={() => setEditing(true)}>Edit details</Button>
                    <Button onClick={() => setAsking(true)}>Remove this person</Button>
                  </div>
                )}
                {removeProblem && (
                  <p role="alert" className="font-semibold text-attention-ink">
                    {removeProblem}
                  </p>
                )}
              </>
            )}
          </div>
        </Card>

        <Card className="flex min-w-0 flex-[2_1_420px] flex-col gap-5" label="Their sightings">
          <h2 className="text-subheading">Sightings</h2>
          <dl className="grid grid-cols-3 gap-2.5">
            {[
              ['Confirmed', confirmed],
              ['Someone else', rejected],
              ['To check', unchecked],
            ].map(([label, n]) => (
              <div key={label} className="rounded-photo bg-selected p-4">
                <dt className="text-quiet">{label}</dt>
                <dd className="text-heading">{n}</dd>
              </div>
            ))}
          </dl>
          {history.length === 0 ? (
            <p className="text-large text-quiet">Not seen yet. The cameras are looking for them.</p>
          ) : (
            <ul>
              {history.map((h) => (
                <li key={h.id}>
                  <Link
                    to={`/sightings/${h.id}`}
                    className="mb-1 flex items-center gap-4 rounded-photo p-2.5 hover:bg-selected"
                  >
                    <span className="relative h-[78px] w-16 flex-none overflow-hidden rounded-chip bg-second">
                      <Photo src={media.alertFace(h.id, h.updated_at)} alt="" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <strong className="block font-semibold">{seenLabel(h.raised_at)}</strong>
                      <span className="block truncate text-quiet">{h.camera_name}</span>
                      <span className={cn('block', statusTone(h))}>{statusWords(h)}</span>
                      {h.quiet && <span className="block text-quiet">{QUIET_LABEL}</span>}
                    </span>
                    <span className="self-start text-quiet">{score(h.similarity)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <PersonPhotos person={detail} />

      <ConfirmDialog
        open={asking}
        title={`Remove ${detail.name}?`}
        confirmLabel={removing ? 'Removing…' : 'Remove'}
        busy={removing}
        onCancel={() => setAsking(false)}
        onConfirm={() => void remove()}
      >
        <p>
          This deletes their name, notes, tags and all their saved photos, and the cameras stop looking for them. It can’t be
          undone.
        </p>
        {history.length > 0 && (
          <p className="mt-3">
            Their {history.length === 1 ? 'sighting stays' : `${history.length} sightings stay`} in Sightings, without
            their name. The activity log keeps a record that you removed them.
          </p>
        )}
        {history.length === 0 && <p className="mt-3">The activity log keeps a record that you removed them.</p>}
      </ConfirmDialog>
    </>
  )
}

/** Who recorded the person's consent, or a way to record it for people saved before. */
function Consent({ person }: { person: SubjectDetail }) {
  const { state, actions } = useStore()
  const owner = useIsOwner()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  if (person.consent_by) {
    return (
      <p className="text-quiet">
        Consent recorded by {person.consent_by} on {fullDateTime(person.consent_at)}
      </p>
    )
  }

  const record = async () => {
    setBusy(true)
    setProblem('')
    try {
      await actions.recordConsent(person.id)
      setAsking(false)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Note
        tone="soft"
        action={
          owner && (
            <Button size="small" variant="white" onClick={() => setAsking(true)}>
              Record consent
            </Button>
          )
        }
      >
        <strong className="font-semibold">No consent recorded</strong>
        <span className="block">They were added before consent was recorded. The cameras still look for them.</span>
      </Note>
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <ConfirmDialog
        open={asking}
        title={`Record consent for ${person.name}?`}
        confirmLabel={busy ? 'Recording…' : 'Record consent'}
        busy={busy}
        onCancel={() => setAsking(false)}
        onConfirm={() => void record()}
      >
        Only do this if they have agreed to be recognised by the cameras. It is saved under your name,{' '}
        {state.operator}, with the date and time, and can’t be changed afterwards.
      </ConfirmDialog>
    </>
  )
}

/** Change the name, other name, notes and tags. The photos and consent stay as they are. */
function EditPerson({ person, onDone }: { person: SubjectDetail; onDone: () => void }) {
  const { actions } = useStore()
  const [name, setName] = useState(person.name)
  const [alias, setAlias] = useState(person.alias)
  const [notes, setNotes] = useState(person.notes)
  const [tags, setTags] = useState(person.tags.join(', '))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    setBusy(true)
    setProblem('')
    try {
      await actions.updateSubject(person.id, {
        name: name.trim(),
        alias: alias.trim(),
        notes: notes.trim(),
        tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
      })
      onDone()
    } catch (error) {
      setProblem(`Not saved: ${error instanceof Error ? error.message : String(error)}`)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4" aria-label="Edit their details">
      <Field label="Full name">
        <TextInput value={name} maxLength={120} onChange={(e) => setName(e.target.value)} required />
      </Field>
      <Field label="Other name they go by">
        <TextInput value={alias} maxLength={120} onChange={(e) => setAlias(e.target.value)} />
      </Field>
      <Field label="Notes">
        <textarea
          value={notes}
          maxLength={5000}
          rows={4}
          onChange={(e) => setNotes(e.target.value)}
          className={cn(fieldClass, 'py-3')}
        />
      </Field>
      <Field label="Tags" hint="Separate tags with commas">
        <TextInput value={tags} maxLength={200} onChange={(e) => setTags(e.target.value)} />
      </Field>
      <p className="text-quiet">The photos and the consent record stay as they are.</p>
      {!name.trim() && <p className="font-semibold text-attention-ink">Their name can’t be empty.</p>}
      {problem && (
        <p role="alert" className="font-semibold text-attention-ink">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={!name.trim() || busy}>
          {busy ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onDone} disabled={busy}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
