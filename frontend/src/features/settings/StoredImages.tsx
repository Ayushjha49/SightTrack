import type { SettingsChanges, SystemInfo } from '../../api/types'
import { Switcher } from '../../components/ui'
import { APP_NAME } from '../../lib/brand'

const CONFIRMED_OPTIONS: { value: '1' | '7' | '30'; label: string }[] = [
  { value: '1', label: '1 day' },
  { value: '7', label: '7 days' },
  { value: '30', label: '30 days' },
]

const days = (n: number) => `${n} ${n === 1 ? 'day' : 'days'}`

/** How long sighting pictures are kept. Owners choose how long "It's them" pictures stay. */
export function StoredImages({
  system,
  owner,
  onChange,
}: {
  system: SystemInfo | null
  owner: boolean
  onChange: (changes: SettingsChanges) => void
}) {
  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-[52ch] text-large">
        Each sighting keeps a picture of the face and of the camera view. They are deleted automatically; the text of
        the sighting stays.
      </p>
      {system && (
        <dl className="flex flex-col divide-y divide-rule">
          <div className="flex flex-col gap-1 py-3">
            <dt className="font-semibold">Someone else</dt>
            <dd className="text-quiet">
              {days(system.rejected_days)} after the answer. Until then the answer can be undone.
            </dd>
          </div>
          <div className="flex flex-col gap-2 py-3">
            <dt className="font-semibold">It’s them</dt>
            <dd className="flex flex-col items-start gap-2 text-quiet">
              {owner ? (
                <>
                  <Switcher
                    label="Keep the pictures of “It’s them” for"
                    options={CONFIRMED_OPTIONS}
                    value={String(system.confirmed_days) as '1' | '7' | '30'}
                    onChange={(value) => onChange({ confirmed_days: Number(value) as 1 | 7 | 30 })}
                  />
                  <span>after the answer.</span>
                </>
              ) : (
                <span>{days(system.confirmed_days)} after the answer.</span>
              )}
            </dd>
          </div>
          <div className="flex flex-col gap-1 py-3">
            <dt className="font-semibold">Never answered</dt>
            <dd className="text-quiet">
              {days(system.unanswered_days)} after the sighting. For the last {days(system.warning_days)}, Review and
              the sighting say when its pictures will be deleted. It then leaves To check as “Not answered”.
            </dd>
          </div>
        </dl>
      )}
      <p className="text-quiet">
        Owners can also discard a sighting: its pictures are deleted at once. Older backups still hold discarded pictures
        until newer backups replace them.
      </p>
      <p className="text-quiet">Live video is never recorded.</p>
      {system && (
        <p className="text-quiet">
          Before an update changes how {APP_NAME} stores its data, it keeps a copy of everything, including people’s
          details. These copies are deleted automatically after {days(system.upgrade_copy_days)}.
        </p>
      )}
    </div>
  )
}
