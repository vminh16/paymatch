import { readSession } from '../lib/session'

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
  const res = await fetch(path, {
    method: method ?? (body === undefined ? 'GET' : 'POST'),
    headers,
    body: form ? body : JSON.stringify(body),
  })
  const data = await res.json().catch(() => null)
  // Errors are RFC 9457 problem+json with a `code` (docs/05-api/README.md).
  if (!res.ok) throw new ApiError(res.status, data?.code ?? 'HTTP_ERROR', data?.detail ?? data?.title ?? res.statusText, data?.errors ?? [])
  return data as T
}
