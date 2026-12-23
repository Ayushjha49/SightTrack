import { useState } from 'react'

import { Checkbox } from '../../components/ui'
import { alertPrefs, askNotifyPermission, notifyPermission, playTone } from '../../lib/alerting'
import { APP_NAME } from '../../lib/brand'

/** The two alert switches. Both choices are remembered in this browser. */
export function AlertSettings() {
  const [sound, setSound] = useState(alertPrefs.sound)
  const [notify, setNotify] = useState(alertPrefs.notify && notifyPermission() === 'granted')
  const [problem, setProblem] = useState('')

  const changeSound = (on: boolean) => {
    alertPrefs.sound = on
    setSound(on)
    if (on) playTone() // let people hear what it sounds like
  }

  const changeNotify = async (on: boolean) => {
    setProblem('')
    if (!on) {
      alertPrefs.notify = false
      setNotify(false)
      return
    }
    // Only ask the browser for permission when someone turns this on.
    const permission = await askNotifyPermission()
    if (permission === 'granted') {
      alertPrefs.notify = true
      setNotify(true)
      return
    }
    alertPrefs.notify = false
    setNotify(false)
    setProblem(
      permission === 'unsupported'
        ? 'This browser can’t show notifications. The bar at the top of the page still shows every new sighting.'
        : permission === 'denied'
          ? `Your browser has blocked notifications for ${APP_NAME}. To allow them, open this site’s settings in the browser (usually the icon to the left of the address), allow notifications, then turn this on again.`
          : 'Notifications were not allowed, so this stays off. You can try again.',
    )
  }

  return (
    <div className="flex flex-col">
      <Checkbox
        boxRight
        className="min-h-[76px] items-center"
        checked={sound}
        onChange={changeSound}
        label="Play a sound"
        hint="When there is someone to check"
      />
      <Checkbox
        boxRight
        className="min-h-[76px] items-center"
        checked={notify}
        onChange={(on) => void changeNotify(on)}
        label="Show on this computer"
        hint={`Even when ${APP_NAME} is in the background. It names the camera, never the person.`}
      />
      {problem && (
        <p role="alert" className="rounded-field bg-attention-soft px-4 py-3">
          {problem}
        </p>
      )}
    </div>
  )
}
