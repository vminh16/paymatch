import type { InvoiceSummary } from '../api/types'
import { humanizeCodes } from '../labels'

export function displayText(text: string, invoices: Pick<InvoiceSummary, 'invoice_id' | 'number' | 'vendor_name'>[]) {
  return humanizeCodes(text).replace(/\binv_[A-Za-z0-9_]+\b/g, (id) => {
    const invoice = invoices.find((i) => i.invoice_id === id)
    return invoice ? `${invoice.number}${invoice.vendor_name ? ` · ${invoice.vendor_name}` : ''}` : id
  })
}
