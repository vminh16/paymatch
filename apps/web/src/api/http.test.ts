import { afterEach, expect, it, vi } from 'vitest'
import { http } from './http'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.unstubAllEnvs() })
it('A3 times out a hung POST without claiming the backend refused it', async () => {
  vi.useFakeTimers()
  vi.stubEnv('VITE_HTTP_TIMEOUT_MS', '100')
  const fetch = vi.fn((_url: string, _init?: RequestInit) => new Promise<Response>(() => {}))
  vi.stubGlobal('fetch', fetch)
  const result = http('/m/conversations/con/messages', { body: { text: 'Nháp' } }).catch((e: unknown) => e)
  let settled = false
  void result.then(() => { settled = true })
  await vi.advanceTimersByTimeAsync(101)
  expect(settled).toBe(true)
  expect(await result).toBeInstanceOf(Error)
  expect(fetch.mock.calls[0][1]!.signal!.aborted).toBe(true)
})
