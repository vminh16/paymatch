import { authHeaders } from './http'
import { expireSession } from '../lib/session'

export type SseEvent = { event: string; id: string | null; data: unknown }

// SSE over fetch so the Bearer token goes in a header, never the URL (events.md §3). Reconnects with Last-Event-ID
// until `signal` aborts.
export async function streamSse(path: string, onEvent: (e: SseEvent) => void, signal: AbortSignal, retryMs = 2000, once = false) {
  let lastId: string | null = null
  let delay = retryMs
  while (!signal.aborted) {
    try {
      const headers = authHeaders()
      const res = await fetch(path, { headers: { ...headers, Accept: 'text/event-stream', ...(lastId && { 'Last-Event-ID': lastId }) }, signal })
      if (res.status === 401) expireSession(headers.Authorization?.replace(/^Bearer /, ''))
      if (!res.ok) {
        if (res.status < 500) return
        throw new Error('SSE unavailable')
      }
      if (!res.body) throw new Error('Empty SSE stream')
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buf = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buf += value
        let cut
        while ((cut = buf.indexOf('\n\n')) >= 0) {
          const e = parseFrame(buf.slice(0, cut))
          buf = buf.slice(cut + 2)
          if (e) {
            // A resync frame says the previous cursor expired. Reconnect without it.
            lastId = e.event === 'resync' ? null : e.id ?? lastId
            delay = retryMs
            onEvent(e)
            if (signal.aborted) { await reader.cancel(); return }
          }
        }
      }
    } catch {
      if (signal.aborted) return
    }
    if (once || signal.aborted) return
    await new Promise<void>((resolve) => {
      const done = () => { clearTimeout(timer); signal.removeEventListener('abort', done); resolve() }
      const timer = setTimeout(done, delay)
      signal.addEventListener('abort', done, { once: true })
    })
    delay = Math.min(delay * 2, Number(import.meta.env.VITE_SSE_MAX_RETRY_MS || 30000))
  }
}

export function parseFrame(frame: string): SseEvent | null {
  let event = 'message', id: string | null = null
  const data: string[] = []
  for (const line of frame.split('\n')) {
    if (line.startsWith(':')) continue
    const [k, ...rest] = line.split(':')
    const v = rest.join(':').replace(/^ /, '')
    if (k === 'event') event = v
    else if (k === 'id') id = v
    else if (k === 'data') data.push(v)
  }
  if (!data.length) return null
  try {
    return { event, id, data: JSON.parse(data.join('\n')) }
  } catch {
    return { event, id, data: data.join('\n') }
  }
}
