// App-wide state backed by the backend API. Actions call the backend and update the
// store; WebSocket events keep it current between calls.

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  type Dispatch,
  type ReactNode,
} from 'react'

import { api, ApiError, whenSessionEnds, type ProfileFields, type SubjectChanges } from '../api/client'
import { useServerEvents } from '../api/events'
import { announce, newlyRaised, resetAnnouncements } from '../lib/alerting'
import type { Account, Alert, AlertHours, AlertStatus, ServerEvent, SettingsChanges, SourceKind } from '../api/types'
import { StoreContext } from './context'
import { reviewQueue, type Answer } from './review'
import { createInitialState, reducer, type Action, type AppState } from './reducer'

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function useActions(dispatch: Dispatch<Action>, getState: () => AppState) {
  return useMemo(() => {
    const toast = (text: string) => dispatch({ type: 'toast', message: text })

    /** Run an API call; on failure show a toast and rethrow so callers can stop. */
    /** Poll a scan until it finishes, in case a WebSocket update is missed. */
    const follow = async (scanId: string) => {
      for (;;) {
        await new Promise((resolve) => setTimeout(resolve, 1000))
        const scan = await api.scan(scanId).catch(() => null)
        if (!scan) return
        dispatch({ type: 'upsertScan', scan })
        if (scan.status === 'done' || scan.status === 'failed') return
      }
    }

    /**
     * Change a sighting's answer. If someone else changed it first, the server refuses (409)
     * and says so: show the newest state and pass its words on.
     */
    async function changeAnswer(id: string, call: () => Promise<Alert>, failed = 'The answer was not saved'): Promise<Alert> {
      let alert
      try {
        alert = await call()
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const fresh = await api.alert(id).catch(() => null)
          if (fresh) dispatch({ type: 'upsertAlert', alert: fresh })
          throw new Error(error.message)
        }
        throw new Error(`${failed}: ${message(error)}`)
      }
      dispatch({ type: 'upsertAlert', alert })
      return alert
    }

    async function attempt<T>(call: () => Promise<T>): Promise<T> {
      try {
        return await call()
      } catch (error) {
        toast(message(error))
        throw error
      }
    }

    const refresh = {
      all: async () => {
        try {
          const [system, subjects, recordings, sources, alerts, quickScans] = await Promise.all([
            api.system(),
            api.subjects(),
            api.recordings(),
            api.sources(),
            api.alerts(),
            api.quickScans(),
          ])
          dispatch({
            type: 'loaded',
            snapshot: { system, subjects, recordings, sources, alerts, quickScans },
          })
          // Sightings raised while the page was disconnected still get the bar and one sound.
          const missed = newlyRaised(alerts)
          missed.forEach((a, i) => announce(a, i))
          if (missed.length) dispatch({ type: 'newSightings', ids: missed.map((a) => a.id) })
        } catch (error) {
          dispatch({ type: 'loadFailed', error: message(error) })
        }
      },
      system: async () => dispatch({ type: 'system', system: await api.system() }),
      subjects: async () => dispatch({ type: 'subjects', subjects: await api.subjects() }),
      recordings: async () => dispatch({ type: 'recordings', recordings: await api.recordings() }),
    }

    const queueOrder = () => reviewQueue(getState().alerts, getState().review).map((a) => a.id)

    async function decideAlert(shown: Alert, status: Exclude<AlertStatus, 'unverified'>, note: string) {
      const alert = await changeAnswer(shown.id, () => api.decideAlert(shown.id, status, note, shown.revision))
      dispatch({ type: 'sawSighting', id: shown.id })
      return alert
    }

    return {
      refresh,
      toast,
      clearToast: () => dispatch({ type: 'clearToast' }),

      /** Signed in (or the owner account made): the sign-in page shows any error. */
      signedIn: (account: Account) => dispatch({ type: 'signedIn', account }),
      signOut: async () => {
        await attempt(() => api.signOut())
        resetAnnouncements()
        dispatch({ type: 'signedOut', ended: false })
      },
      /** The server ended the session: show sign-in, then come back to the same page. */
      sessionEnded: () => {
        if (getState().session !== 'signedIn') return
        resetAnnouncements()
        dispatch({ type: 'signedOut', ended: true })
      },
      changeOwnPassword: (current: string, password: string, again: string) =>
        api.changeOwnPassword(current, password, again), // the form shows any error

      updateSettings: async (changes: SettingsChanges) => {
        await attempt(() => api.updateSettings(changes))
        await refresh.system()
      },

      enrol: async (photo: File, fields: ProfileFields) => {
        const subject = await api.enrol(photo, fields) // the page shows any error
        await refresh.subjects()
        return subject
      },
      /** Edit a person's details. Throws a plain message for the page to show. */
      updateSubject: async (id: string, changes: SubjectChanges) => {
        const subject = await api.updateSubject(id, changes)
        await refresh.subjects()
        return subject
      },
      recordConsent: async (id: string) => {
        const subject = await api.recordConsent(id)
        await refresh.subjects()
        return subject
      },
      /** A person's photos. Each throws the server's plain message (ApiError) for the page. */
      photos: {
        add: async (id: string, photo: File, confirm: boolean) => {
          const subject = await api.addPhoto(id, photo, confirm)
          await refresh.subjects()
          return subject
        },
        remove: async (id: string, photoId: number) => {
          const subject = await api.removePhoto(id, photoId)
          await refresh.subjects()
          return subject
        },
        makeMain: async (id: string, photoId: number) => {
          const subject = await api.setMainPhoto(id, photoId)
          await refresh.subjects()
          return subject
        },
      },
      deleteSubject: async (id: string) => {
        await api.deleteSubject(id) // the page shows why it failed, and the person stays
        await refresh.subjects()
        toast('Removed. The cameras no longer look for them.')
      },

      uploadRecording: async (video: File, name: string, camera: string) => {
        const recording = await attempt(() => api.uploadRecording(video, name, camera))
        await refresh.recordings()
        toast(`Added “${recording.name}”.`)
        return recording
      },
      renameRecording: async (id: string, name: string) => {
        await api.renameRecording(id, name) // the form shows any error
        await refresh.recordings()
      },
      deleteRecording: async (id: string) => {
        await attempt(() => api.deleteRecording(id))
        const { search, quickScan } = getState()
        dispatch({ type: 'search', changes: { recordings: search.recordings.filter((r) => r !== id) } })
        dispatch({ type: 'quickScan', changes: { recordings: quickScan.recordings.filter((r) => r !== id) } })
        await refresh.recordings()
        dispatch({ type: 'sources', sources: await api.sources() }) // its replays were stopped
        toast('Video deleted.')
      },

      sawSighting: (id: string) => dispatch({ type: 'sawSighting', id }),
      dismissNewSightings: () => dispatch({ type: 'dismissNewSightings' }),
      /** Save an answer. Throws a plain message for the page to show where the answer was given. */
      /** Answer the sighting as shown (its revision). Saved straight away; it can be undone. */
      decideAlert,
      /** Load one sighting in full (lists leave out the estimated appearance). */
      loadAlert: async (id: string) => {
        const alert = await api.alert(id)
        dispatch({ type: 'upsertAlert', alert })
        return alert
      },
      /** Put an answered sighting back in To check: only the answer shown, never a newer one. */
      undoAnswer: (shown: Alert) => changeAnswer(shown.id, () => api.undoAnswer(shown.id, shown.revision)),

      /** The review desk on Today. */
      review: {
        open: (id: string) => dispatch({ type: 'review', changes: { shownId: id, message: '' } }),
        next: () => dispatch({ type: 'reviewNext', order: queueOrder() }),
        /** Go through the "Not sure" ones once more. */
        lookAgain: () => dispatch({ type: 'review', changes: { passed: [], message: '' } }),
        note: (id: string, note: string) => dispatch({ type: 'reviewNote', id, note }),
        say: (message: string) => dispatch({ type: 'review', changes: { message } }),
        shownAsNew: (ids: string[]) => dispatch({ type: 'shownAsNew', ids }),
        /**
         * Save an answer, then open the next sighting. Throws a plain message if it wasn't
         * saved, and the sighting stays open. "Not sure" can't be saved twice: pressed again,
         * it only moves the sighting to the end and keeps its note as a draft.
         */
        answer: async (shown: Alert, answer: Answer, name: string) => {
          const order = queueOrder()
          const note = getState().review.notes[shown.id] ?? ''
          const saved = !(answer === 'escalated' && shown.status === 'escalated')
          const alert = saved ? await decideAlert(shown, answer, note) : shown
          dispatch({ type: 'reviewAnswered', last: { alert, name, answer, note, saved, problem: '' }, order })
        },
        /** Undo the last answer and open that sighting. If it can't be undone, say why; what is open stays. */
        undo: async () => {
          const { last } = getState().review
          if (!last || last.answer === 'escalated') return false
          try {
            await changeAnswer(last.alert.id, () => api.undoAnswer(last.alert.id, last.alert.revision), 'It wasn’t undone')
            dispatch({ type: 'reviewUndone' })
            return true
          } catch (error) {
            dispatch({ type: 'review', changes: { last: { ...last, problem: message(error) } } })
            return false
          }
        },
      },

      /** Discard sightings (owners). Each one's pictures are deleted first; one whose pictures
       * can't be deleted is kept. Throws a plain message if the request itself fails. */
      discardAlerts: async (ids: string[]) => {
        const result = await api.discardAlerts(ids)
        dispatch({ type: 'removeAlerts', ids: [...result.discarded, ...result.missing] })
        return result
      },

      sources: {
        add: async (kind: SourceKind, target: string, name = '') => {
          const source = await api.addSource(kind, target, name) // the page shows any error
          dispatch({ type: 'sources', sources: await api.sources() })
          return source
        },
        stop: async (id: string) => {
          await attempt(() => api.stopSource(id))
          dispatch({ type: 'sources', sources: await api.sources() })
        },
        remove: async (id: string) => {
          await attempt(() => api.removeSource(id))
          dispatch({ type: 'sources', sources: await api.sources() })
        },
        reconnect: async (id: string) => {
          await attempt(() => api.reconnectSource(id))
        },
        rename: async (id: string, name: string) => {
          await api.renameSource(id, name) // the form shows any error
          dispatch({ type: 'sources', sources: await api.sources() })
        },
        alertHours: async (id: string, hours: AlertHours | null) => {
          await api.setAlertHours(id, hours) // the form shows any error
          dispatch({ type: 'sources', sources: await api.sources() })
        },
        keepWatching: async (id: string, keepWatching: boolean) => {
          await attempt(() => api.setKeepWatching(id, keepWatching))
          dispatch({ type: 'sources', sources: await api.sources() })
        },
        orient: async (id: string, mirror: boolean, rotate180: boolean) => {
          await attempt(() => api.orientSource(id, mirror, rotate180))
          dispatch({ type: 'sources', sources: await api.sources() })
        },
      },

      quickScan: {
        start: async (photo: File) => {
          dispatch({ type: 'quickScan', changes: { phase: 'analyzing', photoUrl: URL.createObjectURL(photo) } })
          try {
            const quick = await api.quickScan(photo)
            dispatch({
              type: 'quickScan',
              changes: { phase: 'armed', id: quick.id, quality: quick.quality, armedAt: quick.armed_at },
            })
            toast('The cameras are now looking for this person.')
          } catch (error) {
            dispatch({ type: 'quickScanReset' })
            toast(message(error))
          }
        },
        openPicker: () => dispatch({ type: 'quickScan', changes: { phase: 'picker' } }),
        closePicker: () => dispatch({ type: 'quickScan', changes: { phase: 'armed' } }),
        toggleRecording: (id: string) => {
          const current = getState().quickScan.recordings
          const recordings = current.includes(id) ? current.filter((r) => r !== id) : [...current, id]
          dispatch({ type: 'quickScan', changes: { recordings } })
        },
        run: async () => {
          const { id, recordings } = getState().quickScan
          if (!id) return
          const scan = await attempt(() => api.startScan(id, recordings))
          dispatch({ type: 'upsertScan', scan })
          dispatch({ type: 'quickScan', changes: { phase: 'scanning', scanId: scan.id } })
          void follow(scan.id)
        },
        discard: async () => {
          const { id } = getState().quickScan
          dispatch({ type: 'quickScan', changes: { problem: null } })
          if (id) {
            try {
              await api.discardQuickScan(id)
            } catch (error) {
              // The photo is still there, so the quick look goes on; the card says why.
              dispatch({ type: 'quickScan', changes: { problem: message(error) } })
              return
            }
          }
          dispatch({ type: 'quickScanReset' })
          toast('Stopped looking. The photo has been deleted.')
        },
        save: async (fields: ProfileFields) => {
          const { id } = getState().quickScan
          if (!id) throw new Error('No quick scan to save')
          const subject = await api.saveQuickScan(id, fields) // the page shows any error
          if (subject.quick_look_problem) {
            // Saved, but the quick look photo is still there: the quick look goes on.
            dispatch({ type: 'quickScan', changes: { problem: `${subject.name} was saved. ${subject.quick_look_problem}` } })
          } else {
            dispatch({ type: 'quickScanReset' })
          }
          await refresh.subjects()
          return subject
        },
      },

      search: {
        selectTemplate: (templateId: string) => dispatch({ type: 'search', changes: { templateId } }),
        toggleRecording: (id: string) => {
          const current = getState().search.recordings
          const recordings = current.includes(id) ? current.filter((r) => r !== id) : [...current, id]
          dispatch({ type: 'search', changes: { recordings } })
        },
        start: async () => {
          const { templateId, recordings } = getState().search
          if (!templateId) return toast('Choose who to look for first.')
          if (recordings.length === 0) return toast('Choose at least one video.')
          const scan = await attempt(() => api.startScan(templateId, recordings))
          dispatch({ type: 'upsertScan', scan })
          dispatch({ type: 'search', changes: { scanId: scan.id } })
          void follow(scan.id)
        },
        showScan: (scanId: string) => dispatch({ type: 'search', changes: { scanId } }),
        reset: () => dispatch({ type: 'search', changes: { scanId: null } }),
      },
    }
  }, [dispatch, getState])
}

export type AppActions = ReturnType<typeof useActions>

export function StoreProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, () => createInitialState())
  // Actions read the latest state through a ref so their identity stays stable.
  const stateRef = useRef(state)
  useLayoutEffect(() => {
    stateRef.current = state
  }, [state])
  const getState = useCallback(() => stateRef.current, [])
  const actions = useActions(dispatch, getState)
  const signedIn = state.session === 'signedIn'

  // Is this browser still signed in? The cookie can't be read by the page, so ask.
  useEffect(() => {
    whenSessionEnds(actions.sessionEnded)
    api.session().then(
      (account) => dispatch({ type: 'signedIn', account }),
      () => dispatch({ type: 'signedOut', ended: false }),
    )
  }, [actions])

  // Load everything once signed in (also after a page reload with a stored session).
  useEffect(() => {
    if (signedIn) void actions.refresh.all()
  }, [signedIn, actions])

  const onEvent = useCallback(
    (event: ServerEvent) => {
      dispatch({ type: 'server', event })
      if (event.type === 'alert' && event.event === 'raised' && announce(event.alert)) {
        dispatch({ type: 'newSightings', ids: [event.alert.id] })
      }
      if (event.type === 'subject' || event.type === 'alert') void actions.refresh.subjects()
      if (event.type === 'recording') void actions.refresh.recordings() // renamed on another page
      if (event.type === 'system' && event.status === 'ready') void actions.refresh.all()
    },
    [actions],
  )
  // After the live connection comes back, reload: events sent while it was down are lost.
  const wasConnected = useRef(false)
  const onConnection = useCallback(
    (connected: boolean) => {
      dispatch({ type: 'connection', connected })
      if (connected && wasConnected.current === false && getState().hadConnection) void actions.refresh.all()
      wasConnected.current = connected
    },
    [actions, getState],
  )
  useServerEvents(signedIn, onEvent, onConnection, actions.sessionEnded)

  const store = useMemo(() => ({ state, actions }), [state, actions])
  return <StoreContext.Provider value={store}>{children}</StoreContext.Provider>
}
