// Same-origin calls; Vite proxies /m/ to merchant-api and /sim/ to sim-world (vite.config.ts).
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

type Init = { method?: string; body?: unknown; token?: string }

export async function http<T>(path: string, { method, body, token }: Init = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(path, { method: method ?? (body === undefined ? 'GET' : 'POST'), headers, body: body === undefined ? undefined : JSON.stringify(body) })
  const data = await res.json().catch(() => null)
  // Errors are RFC 9457 problem+json with a `code` (docs/05-api/README.md).
  if (!res.ok) throw new ApiError(res.status, data?.code ?? 'HTTP_ERROR', data?.detail ?? data?.title ?? res.statusText)
  return data as T
}
