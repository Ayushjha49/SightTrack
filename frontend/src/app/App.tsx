import { MotionConfig } from 'motion/react'
import type { ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'

import { Toast } from '../components/Toast'
import { CamerasPage } from '../features/cameras/CamerasPage'
import { AddPersonPage } from '../features/add/AddPersonPage'
import { HistoryPage } from '../features/history/HistoryPage'
import { PeoplePage } from '../features/people/PeoplePage'
import { PersonPage } from '../features/people/PersonPage'
import { SearchPage } from '../features/search/SearchPage'
import { SettingsPage } from '../features/settings/SettingsPage'
import { SightingReport } from '../features/sightings/SightingReport'
import { SignInPage } from '../features/signin/SignInPage'
import { TodayPage } from '../features/today/TodayPage'
import { PageTitle } from '../components/ui'
import { useIsOwner, useStore } from '../state/context'
import { StoreProvider } from '../state/store'
import { AppShell } from './AppShell'

/** Pages for signed-in people. Anyone else goes to sign-in, which brings them back here. */
function RequireSignIn({ children }: { children: ReactNode }) {
  const { state } = useStore()
  const here = useLocation()
  if (state.session === 'checking') return null // a moment, while the server is asked
  if (state.session === 'signedIn') return children
  const next = `${here.pathname}${here.search}${here.hash}`
  return <Navigate to={next === '/' ? '/sign-in' : `/sign-in?next=${encodeURIComponent(next)}`} replace />
}

/** Pages only owners may use. Staff who open one by its address are told so. */
function OwnersOnly({ children, title }: { children: ReactNode; title: string }) {
  if (useIsOwner()) return children
  return (
    <>
      <PageTitle title={title} />
      <p>Only an owner can do this. Ask an owner of SightTrack if it needs doing.</p>
    </>
  )
}

/** Old /watchlist/:id addresses open the same person under /people. */
function OldPersonAddress() {
  const { subjectId = '' } = useParams()
  return <Navigate to={`/people/${subjectId}`} replace />
}

/** Old /sightings addresses: the list with its filters, one sighting, and its report. */
function OldSightingsAddress() {
  const { pathname, search, hash } = useLocation()
  return <Navigate to={{ pathname: pathname.replace(/^\/sightings/, '/history'), search, hash }} replace />
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <StoreProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/sign-in" element={<SignInPage />} />
            <Route path="/boot" element={<Navigate to="/sign-in" replace />} />
            {/* The printable report has no menus around it. */}
            <Route
              path="/history/:alertId/report"
              element={
                <RequireSignIn>
                  <SightingReport />
                </RequireSignIn>
              }
            />
            <Route
              element={
                <RequireSignIn>
                  <AppShell />
                </RequireSignIn>
              }
            >
              <Route index element={<TodayPage />} />
              <Route path="history" element={<HistoryPage />} />
              <Route path="history/:alertId" element={<HistoryPage />} />
              <Route path="people" element={<PeoplePage />} />
              <Route path="people/:subjectId" element={<PersonPage />} />
              <Route path="watchlist" element={<Navigate to="/people" replace />} />
              <Route path="watchlist/:subjectId" element={<OldPersonAddress />} />
              <Route
                path="add"
                element={
                  <OwnersOnly title="Add a person">
                    <AddPersonPage />
                  </OwnersOnly>
                }
              />
              <Route path="search" element={<SearchPage />} />
              <Route path="cameras" element={<CamerasPage />} />
              {/* Settings has a section at each address; the old addresses still work. */}
              <Route path="settings" element={<Navigate to="/settings/alerts" replace />} />
              <Route path="settings/:section" element={<SettingsPage />} />
              <Route path="log" element={<Navigate to="/settings/log" replace />} />
            </Route>
            <Route path="/sightings/*" element={<OldSightingsAddress />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          <Toast />
        </BrowserRouter>
      </StoreProvider>
    </MotionConfig>
  )
}
