import { useCallback, useEffect, useState } from 'react'
import { ConsoleApiError, getMe } from './api/client'
import { ConsoleDataProvider } from './api/store'
import type { StaffSession } from './api/types'
import { ToastHost } from './lib/ui'
import { AccessLog, Evidence } from './pages/Evidence'
import { Platform } from './pages/Platform'
import { Home } from './pages/Home'
import { KillSwitches } from './pages/KillSwitches'
import { Alerts, Cases, CrossAlerts } from './pages/Risk'
import { Traces } from './pages/Traces'
import { ToolGrants } from './pages/ToolGrants'
import { allowedPage, Shell, type Route } from './Shell'
import { SignIn } from './SignIn'

const KEY = 'paymatch.console.session'

const readSession = (): StaffSession | null => {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return null
    const s = JSON.parse(raw) as StaffSession
    if (!s?.staff_jwt || !s?.staff?.staff_id || !s?.expires_at) return null
    const exp = Date.parse(s.expires_at)
    return Number.isFinite(exp) && exp > Date.now() ? s : null
  } catch {
    return null
  }
}

export default function App() {
  const [session, setSession] = useState<StaffSession | null>(readSession)
  const [route, setRoute] = useState<Route>({ page: 'home' })

  const signIn = (s: StaffSession) => {
    sessionStorage.setItem(KEY, JSON.stringify(s))
    setRoute({ page: 'home' })
    setSession(s)
  }

  const signOut = useCallback(() => {
    sessionStorage.removeItem(KEY)
    setSession(null)
  }, [])

  // Validate restored session against /console/me on reload/mount.
  useEffect(() => {
    if (!session) return
    const controller = new AbortController()
    void getMe(session.staff_jwt, controller.signal)
      .then((staff) => {
        setSession((prev) => {
          if (!prev || prev.staff_jwt !== session.staff_jwt) return prev
          const updated = { ...prev, staff }
          sessionStorage.setItem(KEY, JSON.stringify(updated))
          return updated
        })
      })
      .catch((err) => {
        if (err instanceof ConsoleApiError && err.status === 401) signOut()
      })
    return () => controller.abort()
  }, [session?.staff_jwt, signOut])

  const shown: Route = session && allowedPage(session.staff.roles, route.page) ? route : { page: 'home' }

  return (
    <ToastHost>
      {session ? (
        <ConsoleDataProvider
          session={session}
          pollAlerts={shown.page === 'alerts' || shown.page === 'home'}
          pollCrossAlerts={shown.page === 'cross' || shown.page === 'alerts' || shown.page === 'home'}
          onSessionExpired={signOut}
        >
          <Shell session={session} route={shown} onRoute={setRoute} onSwitch={signOut} onSignOut={signOut}>
            <PageView key={`${shown.page}:${shown.id ?? ''}`} route={shown} />
          </Shell>
        </ConsoleDataProvider>
      ) : (
        <SignIn onSignIn={signIn} />
      )}
    </ToastHost>
  )
}

function PageView({ route }: { route: Route }) {
  const pages = {
    home: Home,
    platform: Platform,
    alerts: Alerts,
    cases: Cases,
    cross: CrossAlerts,
    kill: KillSwitches,
    evidence: Evidence,
    access: AccessLog,
    traces: Traces,
    'tool-grants': ToolGrants,
  }
  const Page = pages[route.page]
  return <Page id={route.id} />
}
