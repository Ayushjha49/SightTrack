export type SettingsSection = 'alerts' | 'matching' | 'pictures' | 'backups' | 'people' | 'log'

/** The sections of Settings, in order. Each has its own address: /settings/<path>. */
export const SETTINGS_SECTIONS: { path: SettingsSection; label: string; ownersOnly: boolean }[] = [
  { path: 'alerts', label: 'Alerts', ownersOnly: false },
  { path: 'matching', label: 'Matching', ownersOnly: true },
  { path: 'pictures', label: 'Pictures', ownersOnly: false },
  { path: 'backups', label: 'Backups', ownersOnly: true },
  { path: 'people', label: 'People who can sign in', ownersOnly: true },
  { path: 'log', label: 'Activity log', ownersOnly: true },
]
