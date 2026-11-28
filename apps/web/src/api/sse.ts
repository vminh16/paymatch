import { authHeaders } from './http'

export type SseEvent = { event: string; id: string | null; data: unknown }

// SSE over fetch so the Bearer token goes in a header, never the URL (events.md §3). Reconnects with Last-Event-ID
// until `signal` aborts.
export async function streamSse(path: string, onEvent: (e: SseEvent) => void, signal: AbortSignal, retryMs = 2000) {
  let lastId: string | null = null
  while (!signal.aborted) {
    try {
      const res = await fetch(path, { headers: { ...authHeaders(), Accept: 'text/event-stream', ...(lastId && { 'Last-Event-ID': lastId }) }, signal })
      if ((!res.ok && res.status < 500) || !res.body) return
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
            onEvent(e)
          }
        }
      }
    } catch {
      if (signal.aborted) return
    }
    await new Promise((r) => setTimeout(r, retryMs))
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
