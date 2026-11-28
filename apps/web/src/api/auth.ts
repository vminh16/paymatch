import type { StoredSession } from '../lib/session'
import { http } from './http'

export type Role = 'owner' | 'accountant' | 'store_manager'
export type User = { user_id: string; name: string; role: Role; store_ids: string[] }
export type Session = { session_jwt: string; expires_at: string; user: User }
export type Me = User & { tenant: { tenant_id: string; name: string; tax_id: string }; permissions: string[] }
export type DemoAccount = { user_id: string; name: string; role: Role; tenant_name: string; phone: string; password: string }

export const listDemoAccounts = () => http<{ accounts: DemoAccount[] }>('/sim/identity/demo-accounts').then((r) => r.accounts)

// Simulated MoMo ID sign-in (sim-world), then core exchanges the momo_token for a session.
export async function signInWithPassword(phone: string, password: string): Promise<StoredSession> {
  const { momo_token } = await http<{ momo_token: string }>('/sim/identity/merchant-logins', { body: { phone: phone.replace(/\s/g, ''), password } })
  const session = await http<Session>('/m/auth/session', { body: { momo_token } })
  return { ...session, momo_token }
}

export const getMe = (session: Session) => http<Me>('/m/me', { token: session.session_jwt })
