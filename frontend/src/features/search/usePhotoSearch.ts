// A photo to search videos with, kept only while the Search page is open. It is deleted when
// the person picks someone else, gives another photo, leaves the page or closes it. The
// server also deletes it on sign-out, after an hour, and when it starts.
//
// While the photo is still uploading the page doesn't know the search's id yet. So every
// upload carries a key made here: leaving or closing the page cancels that key, and the
// server then deletes the search, or never keeps it. If the reply still arrives for a page
// that has moved on, that search is deleted straight away too.

import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, api } from '../../api/client'
import type { PhotoSearch } from '../../api/types'
import { useStore } from '../../state/context'

/** A random key for one upload. Works without a secure connection too. */
function uploadKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

export function usePhotoSearch() {
  const { state, actions } = useStore()
  const [search, setSearch] = useState<PhotoSearch | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const current = useRef<string | null>(null) // the search kept now
  const uploading = useRef<string | null>(null) // the key of the upload on its way
  const generation = useRef(0) // goes up whenever an upload's reply is no longer wanted

  /** Delete the search kept now, and cancel any upload still on its way. */
  const forget = useCallback(() => {
    generation.current += 1
    const id = current.current
    const key = uploading.current
    current.current = null
    uploading.current = null
    if (id) void api.endPhotoSearch(id)
    if (key) void api.cancelPhotoUpload(key)
  }, [])

  // The photo's results go with it.
  const { scanId, templateId } = state.search
  const scanTemplate = scanId ? state.scans[scanId]?.template_id : undefined
  const clearSearch = useCallback(
    (id: string | null) => {
      if (id && templateId === id) actions.search.selectTemplate('')
      if (id && scanTemplate === id) actions.search.reset()
    },
    [actions, templateId, scanTemplate],
  )

  // Leaving the page, or closing the browser tab.
  const clearLatest = useRef(clearSearch)
  useEffect(() => {
    clearLatest.current = clearSearch
  })
  useEffect(() => {
    const leave = () => {
      const id = current.current
      forget()
      clearLatest.current(id)
    }
    const hide = () => {
      leave()
      setSearch(null) // if the page comes back from the browser's history, start again
    }
    window.addEventListener('pagehide', hide)
    return () => {
      window.removeEventListener('pagehide', hide)
      leave()
    }
  }, [forget])

  const give = async (file: File) => {
    setProblem('')
    const before = current.current
    forget()
    clearSearch(before)
    setSearch(null)
    setBusy(true)
    const mine = generation.current
    const key = uploadKey()
    uploading.current = key
    try {
      const made = await api.startPhotoSearch(file, key)
      if (mine !== generation.current) {
        // The page left, another photo was given, or someone else was picked meanwhile.
        void api.endPhotoSearch(made.id)
        return
      }
      uploading.current = null
      current.current = made.id
      setSearch(made)
      if (made.face !== null) actions.search.selectTemplate(made.id)
    } catch (error) {
      if (mine !== generation.current) return
      uploading.current = null
      // A cancelled upload (409) was asked for by this page: nothing to say.
      if (!(error instanceof ApiError && error.status === 409)) {
        setProblem(error instanceof Error ? error.message : String(error))
      }
    } finally {
      if (mine === generation.current) setBusy(false)
    }
  }

  const chooseFace = async (face: number) => {
    if (!search || face === search.face) return
    // A result, or a search still running, is for the old face: it goes.
    if (scanTemplate === search.id) actions.search.reset()
    setBusy(true)
    setProblem('')
    try {
      const chosen = await api.chooseSearchFace(search.id, face)
      setSearch(chosen)
      actions.search.selectTemplate(chosen.id)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  /** Picked someone else, or went back to the saved people. */
  const drop = () => {
    const id = current.current
    forget()
    clearSearch(id)
    setSearch(null)
    setProblem('')
    setBusy(false)
  }

  return { search, busy, problem, give, chooseFace, drop }
}
