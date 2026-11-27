import { useState } from 'react'
import { Alerts, Cases, CrossAlerts } from './pages/Risk'
import { AccessLog, Evidence } from './pages/Evidence'
import { Config, Fleet, Tenants } from './pages/Platform'
import { Home } from './pages/Home'
import { KillSwitches } from './pages/KillSwitches'
import { BotErrors, Incidents } from './pages/Incidents'
import { allowedPage, Shell, type Route } from './Shell'
import { SignIn } from './SignIn'
import { ToastHost } from './lib/ui'
import type { StaffSession } from './sandbox/model'

const KEY = 'paymatch.console.session'
const readSession = (): StaffSession | null => {
  const s = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as StaffSession | null
  return s && s.expires_at > Date.now() ? s : null
}

export default function App() {
  const [session, setSession] = useState<StaffSession | null>(readSession)
  const [route, setRoute] = useState<Route>({ page: 'home' })
  const signIn = (s: StaffSession) => {
    sessionStorage.setItem(KEY, JSON.stringify(s))
    setRoute({ page: 'home' })
    setSession(s)
  }
  const signOut = () => {
    sessionStorage.removeItem(KEY)
    setSession(null)
  }
  // A role never lands on a page it cannot open (e.g. after switching staff).
  const shown = session && allowedPage(session.staff.roles, route.page) ? route : { page: 'home' as const }

  return (
    <ToastHost>
      {session ? (
        <Shell session={session} route={shown} onRoute={setRoute} onSwitch={signOut} onSignOut={signOut}>
          <PageView key={`${shown.page}:${shown.id ?? ''}`} route={shown} />
        </Shell>
      ) : (
        <SignIn onSignIn={signIn} />
      )}
    </ToastHost>
  )
}

function PageView({ route }: { route: Route }) {
  const pages = { home: Home, incidents: Incidents, errors: BotErrors, alerts: Alerts, cases: Cases, cross: CrossAlerts, kill: KillSwitches, evidence: Evidence, access: AccessLog, fleet: Fleet, tenants: Tenants, config: Config }
  const Page = pages[route.page]
  return <Page id={route.id} />
}
