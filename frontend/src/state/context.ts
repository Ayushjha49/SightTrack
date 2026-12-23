import { createContext, useContext } from 'react'

import type { AppState } from './reducer'
import type { AppActions } from './store'

export interface Store {
  state: AppState
  actions: AppActions
}

export const StoreContext = createContext<Store | null>(null)

export function useStore(): Store & { threshold: number } {
  const store = useContext(StoreContext)
  if (!store) throw new Error('useStore must be used inside <StoreProvider>')
  return { ...store, threshold: store.state.system?.threshold ?? 0 }
}

/** Owners may do everything; staff the daily work. The server checks too: this only hides
 * what someone can't do. */
export function useIsOwner(): boolean {
  return useContext(StoreContext)?.state.role === 'owner'
}
