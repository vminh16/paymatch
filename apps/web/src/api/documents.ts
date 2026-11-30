import { authHeaders, ApiError, http } from './http'
import { expireSession } from '../lib/session'
import type { ApiInvoice } from './invoices'

export type ManualFields = { seller_tax_id: string; symbol: string; number: string; issued_on: string; total_vnd: number; vat_total_vnd: number }
export const saveManualFields = (invoiceId: string, fields: ManualFields, etag: string, key: string) => http<ApiInvoice>(`/m/invoices/${encodeURIComponent(invoiceId)}/manual-fields`, { method: 'PATCH', body: fields, headers: { 'If-Match': etag, 'Idempotency-Key': key } })

export async function getDocument(invoiceId: string): Promise<Blob> {
  const headers = authHeaders()
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => { timer = setTimeout(() => { reject(new Error('Không tải được chứng từ gốc.')); controller.abort() }, Number(import.meta.env.VITE_HTTP_TIMEOUT_MS || 15000)) })
  try {
    return await Promise.race([timeout, (async () => {
      const res = await fetch(`/m/invoices/${encodeURIComponent(invoiceId)}/document`, { headers, signal: controller.signal })
      if (res.status === 401) expireSession(headers.Authorization?.replace(/^Bearer /, ''))
      if (!res.ok) {
        const problem = await res.json().catch(() => null)
        throw new ApiError(res.status, problem?.code ?? '', problem?.detail ?? 'Không tải được chứng từ gốc.')
      }
      return res.blob()
    })()])
  } finally { clearTimeout(timer) }
}
