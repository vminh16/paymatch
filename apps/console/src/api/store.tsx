import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { ConsoleApiError, listAlerts, listCrossAlerts, listKillSwitches } from './client'
import { hasRole, type Alert, type CrossAlert, type KillSwitch, type StaffSession } from './types'

export interface Loadable<T> {
  data: T | null
  loading: boolean
  error: string | null
}

interface ConsoleDataContextValue {
  alerts: Loadable<Alert[]>
  crossAlerts: Loadable<CrossAlert[]>
  killSwitches: Loadable<KillSwitch[]>
  refreshAll: () => Promise<void>
  refreshAlerts: () => Promise<void>
  refreshCrossAlerts: () => Promise<void>
  refreshKillSwitches: () => Promise<void>
}

const initial = <T,>(): Loadable<T> => ({ data: null, loading: true, error: null })

const ConsoleDataCtx = createContext<ConsoleDataContextValue | null>(null)

export function useConsoleData(): ConsoleDataContextValue {
  const ctx = useContext(ConsoleDataCtx)
  if (!ctx) throw new Error('useConsoleData must be used inside ConsoleDataProvider')
  return ctx
}

const ALERTS_POLL_MS = 2500

export function ConsoleDataProvider({
  session,
  pollAlerts,
  pollCrossAlerts = false,
  onSessionExpired,
  children,
}: {
  session: StaffSession
  pollAlerts: boolean
  pollCrossAlerts?: boolean
  onSessionExpired: () => void
  children: ReactNode
}) {
  const isRisk = hasRole(session.staff, ['risk_analyst', 'risk_lead'])
  const [alerts, setAlerts] = useState<Loadable<Alert[]>>(() => (isRisk ? initial() : { data: [], loading: false, error: null }))
  const [crossAlerts, setCrossAlerts] = useState<Loadable<CrossAlert[]>>(() =>
    isRisk ? initial() : { data: [], loading: false, error: null },
  )
  const [killSwitches, setKillSwitches] = useState<Loadable<KillSwitch[]>>(() => initial())

  const tokenRef = useRef(session.staff_jwt)
  tokenRef.current = session.staff_jwt

  const handleErr = useCallback(
    (err: unknown): string | null => {
      if (err instanceof DOMException && err.name === 'AbortError') return null
      if (err instanceof ConsoleApiError) {
        if (err.status === 401) {
          onSessionExpired()
          return err.message
        }
        return err.message
      }
      return 'Không tải được dữ liệu, vui lòng thử lại.'
    },
    [onSessionExpired],
  )

  const fetchAlerts = useCallback(
    async (background = false, signal?: AbortSignal) => {
      if (!isRisk) return
      if (!background) setAlerts((prev) => ({ data: prev.data, loading: prev.data === null, error: null }))
      try {
        const page = await listAlerts(tokenRef.current, signal)
        setAlerts({ data: page.items, loading: false, error: null })
      } catch (err) {
        const msg = handleErr(err)
        if (msg !== null) {
          setAlerts((prev) => ({ data: prev.data, loading: false, error: msg }))
        }
      }
    },
    [handleErr, isRisk],
  )

  const fetchCrossAlerts = useCallback(
    async (background = false, signal?: AbortSignal) => {
      if (!isRisk) return
      if (!background) setCrossAlerts((prev) => ({ data: prev.data, loading: prev.data === null, error: null }))
      try {
        const page = await listCrossAlerts(tokenRef.current, signal)
        setCrossAlerts({ data: page.items, loading: false, error: null })
      } catch (err) {
        const msg = handleErr(err)
        if (msg !== null) {
          setCrossAlerts((prev) => ({ data: prev.data, loading: false, error: msg }))
        }
      }
    },
    [handleErr, isRisk],
  )

  const fetchKillSwitches = useCallback(
    async (background = false, signal?: AbortSignal) => {
      if (!background) setKillSwitches((prev) => ({ data: prev.data, loading: prev.data === null, error: null }))
      try {
        const page = await listKillSwitches(tokenRef.current, signal)
        setKillSwitches({ data: page.items, loading: false, error: null })
      } catch (err) {
        const msg = handleErr(err)
        if (msg !== null) {
          setKillSwitches((prev) => ({ data: prev.data, loading: false, error: msg }))
        }
      }
    },
    [handleErr],
  )

  const refreshAll = useCallback(async () => {
    await Promise.all([fetchAlerts(false), fetchCrossAlerts(false), fetchKillSwitches(false)])
  }, [fetchAlerts, fetchCrossAlerts, fetchKillSwitches])

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([
      fetchAlerts(false, controller.signal),
      fetchCrossAlerts(false, controller.signal),
      fetchKillSwitches(false, controller.signal),
    ])
    return () => controller.abort()
  }, [session.staff_jwt, fetchAlerts, fetchCrossAlerts, fetchKillSwitches])

  // Sequential polling (waits for each request to finish before scheduling the next) so slow APIs never self-cancel.
  // Refreshes alerts and cross-alerts (affected_invoice_count) without ever blanking the screen.
  useEffect(() => {
    if ((!pollAlerts && !pollCrossAlerts) || !isRisk) return
    let active = true
    let timerId: number | null = null
    let controller: AbortController | null = null

    const schedule = () => {
      if (!active) return
      timerId = window.setTimeout(() => {
        if (!active) return
        controller = new AbortController()
        const jobs: Promise<void>[] = []
        if (pollAlerts) jobs.push(fetchAlerts(true, controller.signal))
        if (pollCrossAlerts) jobs.push(fetchCrossAlerts(true, controller.signal))
        void Promise.all(jobs).finally(() => {
          schedule()
        })
      }, ALERTS_POLL_MS)
    }

    schedule()
    return () => {
      active = false
      if (timerId !== null) window.clearTimeout(timerId)
      controller?.abort()
    }
  }, [pollAlerts, pollCrossAlerts, isRisk, fetchAlerts, fetchCrossAlerts])

  return (
    <ConsoleDataCtx.Provider
      value={{
        alerts,
        crossAlerts,
        killSwitches,
        refreshAll,
        refreshAlerts: () => fetchAlerts(false),
        refreshCrossAlerts: () => fetchCrossAlerts(false),
        refreshKillSwitches: () => fetchKillSwitches(false),
      }}
    >
      {children}
    </ConsoleDataCtx.Provider>
  )
}
