// Sound and computer notifications for new sightings, and the browser-saved choices for them.
// Each sighting is announced once, however often its picture improves or the page reconnects.

import type { Alert } from '../api/types'
import { APP_NAME } from './brand'

// Same prefix as the sign-in key; renaming stored keys is left for the later rename job.
const SOUND_KEY = 'spyder.alertSound'
const NOTIFY_KEY = 'spyder.alertNotify'

function read(key: string, fallback: boolean): boolean {
  try {
    const value = localStorage.getItem(key)
    return value === null ? fallback : value === 'on'
  } catch {
    return fallback
  }
}

function write(key: string, on: boolean) {
  try {
    localStorage.setItem(key, on ? 'on' : 'off')
  } catch {
    // private mode or storage full: the choice lasts for this visit only
  }
}

export const alertPrefs = {
  get sound() {
    return read(SOUND_KEY, true)
  },
  set sound(on: boolean) {
    write(SOUND_KEY, on)
  },
  get notify() {
    return read(NOTIFY_KEY, false)
  },
  set notify(on: boolean) {
    write(NOTIFY_KEY, on)
  },
}

export type NotifyPermission = 'unsupported' | NotificationPermission

export function notifyPermission(): NotifyPermission {
  return typeof Notification === 'undefined' ? 'unsupported' : Notification.permission
}

export async function askNotifyPermission(): Promise<NotifyPermission> {
  if (typeof Notification === 'undefined') return 'unsupported'
  if (Notification.permission !== 'default') return Notification.permission
  return Notification.requestPermission()
}

let audio: AudioContext | null = null

/** A short, soft two-note tone made in the browser. */
export function playTone(delayS = 0) {
  try {
    audio ??= new AudioContext()
    if (audio.state === 'suspended') void audio.resume()
    const start = audio.currentTime + delayS
    ;[660, 880].forEach((frequency, i) => {
      const t = start + i * 0.14
      const osc = audio!.createOscillator()
      const gain = audio!.createGain()
      osc.type = 'sine'
      osc.frequency.value = frequency
      gain.gain.setValueAtTime(0, t)
      gain.gain.linearRampToValueAtTime(0.07, t + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.22)
      osc.connect(gain).connect(audio!.destination)
      osc.start(t)
      osc.stop(t + 0.25)
    })
  } catch {
    // no sound available; the bar on screen still shows the sighting
  }
}

/** Show a computer notification. It names only the camera: others may see the screen. */
function showNotification(alert: Alert) {
  if (notifyPermission() !== 'granted') return
  try {
    const note = new Notification(APP_NAME, { body: `Someone to check at ${alert.camera_name}`, tag: alert.id })
    note.onclick = () => {
      window.focus()
      note.close()
    }
  } catch {
    // some browsers only allow notifications from a service worker; the bar still shows
  }
}

const announced = new Set<string>()
let seeded = false

/**
 * Note the alerts the app knows about. The first call after signing in only remembers them.
 * Later calls return the unchecked ones not seen before (missed while disconnected, say).
 */
export function newlyRaised(alerts: Alert[]): Alert[] {
  if (!seeded) {
    alerts.forEach((a) => announced.add(a.id))
    seeded = true
    return []
  }
  return alerts.filter((a) => a.status === 'unverified' && !a.quiet && !announced.has(a.id))
}

/**
 * Sound and notify once per sighting. Returns false if it was already announced, or if it
 * was made outside its camera's alert hours (the server decided that once; it never rings).
 */
export function announce(alert: Alert, order = 0): boolean {
  if (announced.has(alert.id)) return false
  announced.add(alert.id)
  if (alert.quiet) return false
  if (alertPrefs.sound) playTone(order * 0.45)
  if (alertPrefs.notify) showNotification(alert)
  return true
}

/** Forget everything on sign-out. */
export function resetAnnouncements() {
  announced.clear()
  seeded = false
}
