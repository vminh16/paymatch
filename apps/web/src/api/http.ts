import { expireSession, readSession } from '../lib/session'

// Same-origin calls; Vite proxies /m/ to merchant-api and /sim/ to sim-world (vite.config.ts).
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly errors: { field: string; code: string }[]
  constructor(status: number, code: string, message: string, errors: { field: string; code: string }[] = []) {
    super(message)
    this.status = status
    this.code = code
    this.errors = errors
  }
}

type Init = { method?: string; body?: unknown; token?: string; headers?: Record<string, string> }

// The signed-in session's token is sent by default; pass `token` only before the session is saved.
export const authHeaders = (token = readSession()?.session_jwt): Record<string, string> => (token ? { Authorization: `Bearer ${token}` } : {})

export async function http<T>(path: string, { method, body, token, headers: extraHeaders }: Init = {}): Promise<T> {
  const headers = { ...authHeaders(token), ...extraHeaders }
  const form = body instanceof FormData
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json'
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new Error('Request timed out; outcome unknown'))
      controller.abort()
    }, Number(import.meta.env.VITE_HTTP_TIMEOUT_MS || 15000))
  })
  try {
    return await Promise.race([timeout, (async () => {
      const res = await fetch(path, {
        method: method ?? (body === undefined ? 'GET' : 'POST'),
        headers,
        body: form ? body : JSON.stringify(body),
        signal: controller.signal,
      })
      if (res.status === 401) expireSession(headers.Authorization?.replace(/^Bearer /, ''))
      const data = await res.json().catch(() => null)
      if (!res.ok) throw new ApiError(res.status, data?.code ?? 'HTTP_ERROR', data?.detail ?? data?.title ?? res.statusText, data?.errors ?? [])
      return data as T
    })()])
  } finally { clearTimeout(timer) }
}
