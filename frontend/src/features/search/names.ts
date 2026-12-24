import { media } from '../../api/client'
import type { Appearance } from '../../api/types'
import { useStore } from '../../state/context'

export const QUICK_LOOK_NAME = 'The person in your quick look photo'

export interface LookedFor {
  name: string
  /** The photo cropped around the face; null when only the whole photo is to be shown. */
  face: string | null
  whole: string | null
  caption: string
}

/** Who a search was for: a saved person, a quick look, or a photo given only for that search. */
export function useLookedFor() {
  const { state } = useStore()
  return (templateId: string): LookedFor => {
    if (templateId.startsWith('PS-')) {
      return { name: 'The person in your photo', face: null, whole: media.searchPhoto(templateId), caption: 'Your photo' }
    }
    if (templateId === state.quickScan.id || templateId.startsWith('QS-')) {
      return {
        name: QUICK_LOOK_NAME,
        face: media.quickScanFace(templateId),
        whole: media.quickScanPhoto(templateId),
        caption: 'Quick look photo',
      }
    }
    const subject = state.subjects.find((s) => s.id === templateId)
    return {
      name: subject?.name ?? 'A person who has since been removed',
      face: subject ? media.subjectFace(subject) : null,
      whole: subject ? media.subjectPhoto(subject) : null,
      caption: 'Saved photo',
    }
  }
}

/** Which video a result is in: its recording, so a renamed video shows its new name. */
export const keyOf = (x: Pick<Appearance, 'video' | 'recording_id'>) => x.recording_id || x.video

/** "Front entrance and Reception" from the recordings a search covered. */
export function useVideoNames() {
  const { state } = useStore()
  // By recording id; a result from before ids were sent has only the file name.
  const find = (key: string) =>
    state.recordings.find((r) => r.id === key || r.name === key || r.name === key.replace(/\.[^.]+$/, ''))
  const one = (key: string) => find(key)?.name ?? key
  const many = (ids: string[]) => {
    const names = ids.map(one)
    return names.length <= 1 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  }
  return { find, one, many }
}
