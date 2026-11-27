import { nowMs, type Session } from '../sandbox/core'

// The session token lives for this browser tab only; signing out drops it (merchant-api has no revoke endpoint, D-LOGOUT).
const KEY = 'paymatch.session'

export function readSession(): Session | null {
  try {
    const s = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as Session | null
    return s && typeof s.session_jwt === 'string' && s.user && s.expires_at > nowMs() ? s : null
  } catch {
    return null
  }
}

export const saveSession = (s: Session) => sessionStorage.setItem(KEY, JSON.stringify(s))
export const clearSession = () => sessionStorage.removeItem(KEY)
