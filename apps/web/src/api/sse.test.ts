import { describe, expect, it, vi } from 'vitest'
import { parseFrame, streamSse } from './sse'

describe('parseFrame', () => {
  it('reads event, id and JSON data; skips keep-alive comments', () => {
    expect(parseFrame('event: invoice.status_changed\nid: evt_1\ndata: {"invoice_id":"inv_1","to":"paid"}')).toEqual({ event: 'invoice.status_changed', id: 'evt_1', data: { invoice_id: 'inv_1', to: 'paid' } })
    expect(parseFrame(': keep-alive')).toBeNull()
  })
})

it('reconnects without a cursor after resync', async () => {
  const ctl = new AbortController()
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response('id: evt_1\nevent: bot.started\ndata: {}\n\n'))
    .mockResolvedValueOnce(new Response('id: evt_resync\nevent: resync\ndata: {}\n\n'))
    .mockResolvedValueOnce(new Response('event: job.completed\ndata: {}\n\n'))
  vi.stubGlobal('fetch', fetch)
  try {
    await streamSse('/m/jobs/job_1/events', ({ event }) => {
      if (event === 'job.completed') ctl.abort()
    }, ctl.signal, 0)
    expect(fetch.mock.calls[1][1].headers).toHaveProperty('Last-Event-ID', 'evt_1')
    expect(fetch.mock.calls[2][1].headers).not.toHaveProperty('Last-Event-ID')
  } finally {
    vi.unstubAllGlobals()
  }
})

it.each(['empty', 'no-body', 'failed', 'offline'])('A4 backs off %s streams and cancels retry waits on abort', async (mode) => {
  vi.useFakeTimers()
  const ctl = new AbortController()
  const fetch = vi.fn(() => mode === 'offline' ? Promise.reject(new TypeError('offline')) : Promise.resolve(new Response(mode === 'no-body' ? null : '', { status: mode === 'no-body' ? 204 : mode === 'failed' ? 503 : 200 })))
  vi.stubGlobal('fetch', fetch)
  try {
    const streaming = streamSse('/m/events', () => {}, ctl.signal, 100)
    await vi.advanceTimersByTimeAsync(0)
    expect(fetch).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(100)
    expect(fetch).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(100)
    expect(fetch).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(100)
    expect(fetch).toHaveBeenCalledTimes(3)
    ctl.abort()
    await streaming
    expect(vi.getTimerCount()).toBe(0)
  } finally { ctl.abort(); vi.useRealTimers(); vi.unstubAllGlobals() }
})
