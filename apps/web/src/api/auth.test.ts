import { afterEach, describe, expect, it, vi } from 'vitest'
import { signInWithPassword } from './auth'
import { ApiError } from './http'

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('signInWithPassword', () => {
  it('exchanges the MoMo ID token for a core session', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(json(200, { momo_token: 'mt' }))
      .mockResolvedValueOnce(json(201, { session_jwt: 'jwt', expires_at: '2026-11-28T20:00:00Z', user: { user_id: 'usr_x', name: 'Lan', role: 'owner', store_ids: [] } }))
    vi.stubGlobal('fetch', fetch)
    const s = await signInWithPassword(' 0901 000001 ', 'demo1234')
    expect(s.session_jwt).toBe('jwt')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ phone: '0901000001', password: 'demo1234' })
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ momo_token: 'mt' })
  })

  it('surfaces the 401 as an ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(401, { code: 'UNAUTHENTICATED', detail: 'Wrong phone number or password.' })))
    await expect(signInWithPassword('1', '2')).rejects.toEqual(expect.objectContaining({ status: 401, code: 'UNAUTHENTICATED' }))
    await expect(signInWithPassword('1', '2')).rejects.toBeInstanceOf(ApiError)
  })
})
