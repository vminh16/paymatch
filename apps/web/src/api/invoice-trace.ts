import { http } from './http'

export type InvoiceTraceData = {
  items: {
    at: string
    actor: string
    description: string
    investigation?: { number: number; replaced: boolean } | null
    evidence: { source: string; document: string; facts: string[]; amount_vnd: number | null }
  }[]
}

export const traceOf = (invoiceId: string) => http<InvoiceTraceData>(`/m/invoices/${encodeURIComponent(invoiceId)}/trace`)
