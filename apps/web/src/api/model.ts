import type { BotId, BotMemoryReference, InvoiceStatus, Severity } from './types'

// Invoice, finding and document shapes the real screens share (docs/05-api/schemas.md).

export type InvoiceType = 'goods' | 'utility' | 'software'
export type Channel = 'bank_transfer' | 'virtual_card' | 'escrow'
export type DocField = 'seller' | 'seller_bank_account' | 'buyer' | 'totals' | `other_info:${number}`

export type InvoiceLine = { position: number; sku_text: string | null; name: string; unit: string | null; quantity: number; unit_price: number; amount_vnd: number; vat_rate: string }
export type UntrustedMessage = { channel: 'email' | 'chat'; from: string; received_at: string; body: string }

// What ingest parsed out of the original document; numbers are trusted, words are untrusted (einvoice-xml.md §4).
export type ParsedInvoice = {
  seller_tax_id: string
  symbol: string
  number: string
  issued_on: string
  buyer_tax_id: string
  lines: InvoiceLine[]
  subtotal_vnd: number
  vat_total_vnd: number
  total_vnd: number
  untrusted: {
    seller_name: string
    seller_address: string
    buyer_address: string
    seller_bank_account: { number: string; bank_name: string; holder: string | null } | null
    other_info: { field: string; value: string }[]
  }
}

export type Evidence = {
  kind: 'invoice_line' | 'invoice_document' | 'message' | 'contract_item' | 'purchase_order' | 'goods_receipt' | 'tool_call' | 'vendor_account' | 'utility_reading'
  where: string
  text: string
  quote?: boolean
  // Where the evidence sits on the original document, so the viewer can highlight it.
  anchor?: { line?: number; field?: DocField; document?: true }
}
// 'system' = checks core runs itself (ingest, cross alerts), not a bot.
export type Finding = { finding_id?: string; bot_id: BotId | 'system'; severity: Severity; reason_codes: string[]; evidence: Evidence[]; proposed_pay_on?: string; proposed_channel?: Channel; memory_references?: BotMemoryReference[] }

export type JobEvent = { event: 'supervisor.step' | 'supervisor.tool_called' | 'bot.started' | 'bot.tool_called' | 'bot.finished' | 'bot.failed' | 'job.completed'; bot_id?: BotId; tool_id?: string; severity?: Severity; at: string; at_ms: number }

export type Invoice = {
  invoice_id: string
  store_id: string | null
  vendor_id: string | null
  invoice_type: InvoiceType
  source: 'email' | 'upload' | 'bill_pay' | 'scenario'
  document: { format: 'xml' | 'pdf'; sha256: string; content: string; received_at: string }
  parsed: ParsedInvoice
  manual_fields: { entered_by: string; entered_at: string } | null
  messages: UntrustedMessage[]
  status: InvoiceStatus
  severity: Severity | null
  reason_codes: string[]
  findings: Finding[]
  brief: string[]
  job_id: string | null
  due_on: string | null
  scheduled_for: string | null
  purchase_order_id: string | null
  duplicate_of: string | null
  verification_required: boolean
  utility: { period: string; reading_m3: number; history_m3: number[]; revenue_vnd: number; revenue_prev_vnd: number } | null
  rejected: { reason_code: string; note: string | null; at: string } | null
  updated_at: string
}

export type Verification = { called_phone_on_file: true; result: 'confirmed' | 'not_reachable' | 'denied_by_vendor'; note?: string; at: string }
