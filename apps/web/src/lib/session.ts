import type { Session } from '../api/auth'

export type StoredSession = Session & { momo_token?: string }

// Both tokens live for this browser tab only; signing out drops them (merchant-api has no revoke endpoint, D-LOGOUT).
const KEY = 'paymatch.session'

export function readSession(): StoredSession | null {
  try {
    const s = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as StoredSession | null
    // Wall-clock time: core checks the token expiry against real time, not the demo clock.
    return s && typeof s.session_jwt === 'string' && s.user && Date.parse(s.expires_at) > Date.now() ? s : null
  } catch {
    return null
  }
}

export const saveSession = (s: StoredSession) => sessionStorage.setItem(KEY, JSON.stringify(s))
// Ignore late responses from a session that has already been replaced.
export function expireSession(token: string | undefined) {
  const stored = sessionStorage.getItem(KEY)
  if (!token || !stored || (JSON.parse(stored) as StoredSession).session_jwt !== token) return
  window.dispatchEvent(new Event('paymatch.session-expired'))
}

// Chat drafts, targets and manual-entry drafts name invoices by id; they must not outlive the data they point at.
export function forgetTenantViewState() {
  for (const key of Object.keys(sessionStorage)) {
    if (/^paymatch\.(?:chat[.-]|manual\.)/.test(key)) sessionStorage.removeItem(key)
  }
}

export const clearSession = ({ preserveChat = false } = {}) => {
  sessionStorage.removeItem(KEY)
  if (!preserveChat) forgetTenantViewState()
}
