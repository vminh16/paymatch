import type { BotId, InvoiceStatus, Severity } from '../api/types'
import type { Investigation } from './investigate'

// Records of the browser sandbox. Shapes follow docs/05-api/schemas.md; fields the UI never needs are left out.

export type InvoiceType = 'goods' | 'utility' | 'software'
export type Channel = 'bank_transfer' | 'virtual_card' | 'escrow'
export type DocField = 'seller' | 'seller_bank_account' | 'buyer' | 'totals' | `other_info:${number}`

export type Vendor = { vendor_id: string; name: string; tax_id: string; phone_on_file: string; status: 'active' | 'inactive'; payment_terms_days: number; invoice_type: InvoiceType }
export type VendorAccount = {
  vendor_account_id: string
  vendor_id: string
  kind: 'bank_account' | 'card_merchant'
  bank_name: string | null
  account_number: string | null
  merchant_id: string | null
  account_name: string
  status: 'verified' | 'escrow_only' | 'retired'
  verified_at: string | null
}
export type ContractItem = { contract_no: string; vendor_id: string; sku: string; name: string; base_unit: string; pack_qty: number; pack_price: number }
export type Store = { store_id: string; name: string }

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
  anchor?: { line?: number; field?: DocField }
}
// 'system' = checks core runs itself (ingest, cross alerts), not a bot.
export type Finding = { bot_id: BotId | 'system'; severity: Severity; reason_codes: string[]; evidence: Evidence[]; proposed_pay_on?: string; proposed_channel?: Channel }

export type JobEvent = { event: 'supervisor.step' | 'bot.started' | 'bot.tool_called' | 'bot.finished' | 'bot.failed' | 'job.completed'; bot_id?: BotId; tool_id?: string; severity?: Severity; at: string; at_ms: number }
export type Job = { job_id: string; invoice_id: string; events: JobEvent[]; result: Investigation; completes_at: number; applied: boolean }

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

export type Approval = {
  approval_id: string
  invoice_id: string | null
  purchase_order_id: string | null
  source_invoice_id: string | null
  job_id: string | null
  status: 'active' | 'superseded' | 'consumed'
  intent_hash: string
  amount_vnd: number
  payee_account_id: string
  channel: Channel
  method: 'single' | 'bulk' | 'mandate'
  approver: string
  mandate_version: number | null
  bulk_batch_id: string | null
  verification: Verification | null
  auth_proof_jti: string | null
  created_at: string
  superseded_reason: string | null
}

export type GateReason = { code: string; layer: 'hard_rule' | 'platform_policy' | 'mandate'; detail: string }

export type PaymentIntent = {
  payment_intent_id: string
  invoice_id: string
  intent_hash: string
  approval_id: string
  payee_account_id: string
  channel: Channel
  amount_vnd: number
  status: 'created' | 'authorized' | 'executing' | 'settled' | 'failed' | 'expired' | 'denied'
  gate_reasons: GateReason[]
  rail: { rail_txn_id: string | null; failure_code: string | null }
  transfer_memo: string
  authorized_at: string | null
  settled_at: string | null
  created_at: string
  execute_at: number
}

export type Escrow = {
  escrow_id: string
  purchase_order_id: string
  vendor_account_id: string
  amount_vnd: number
  status: 'pending' | 'held' | 'released' | 'refunded' | 'failed'
  source_invoice_id: string | null
  release_invoice_id: string | null
  goods_receipt_id: string | null
  approval_id: string
  rail_ref: string
  expires_on: string
  created_at: string
  released_at: string | null
}

export type LedgerEntry = {
  entry_id: string
  kind: 'payment' | 'escrow_hold' | 'escrow_release' | 'escrow_refund'
  invoice_id: string | null
  purchase_order_id: string | null
  ref_id: string
  amount_vnd: number
  channel: Channel
  payee_account_id: string
  rail_txn_id: string
  memo: string
  at: string
  balance_after_vnd: number
}

export type PurchaseOrder = {
  purchase_order_id: string
  vendor_id: string
  store_id: string
  // shortcut: unit_price here includes VAT so the escrow cap (≤ PO total) can cover a VAT invoice; see docs discrepancy D-PO-VAT.
  lines: { sku: string; name: string; quantity: number; unit_price: number }[]
  total_vnd: number
  status: 'open' | 'received' | 'closed' | 'cancelled'
  created_at: string
  expected_on: string
}
export type GoodsReceipt = { goods_receipt_id: string; purchase_order_id: string; store_id: string; lines: { sku: string; quantity_received: number }[]; confirmed_by: string; confirmed_at: string }

export type VendorVerification = {
  verification_id: string
  vendor_id: string
  target_status: 'verified' | 'escrow_only'
  proposed_account: { bank_name: string; account_number: string; account_name: string }
  origin: { kind: 'invoice' | 'message' | 'manual'; ref_id: string | null }
  callback: { result: Verification['result']; at: string } | null
  evidence_note: string | null
  status: 'pending' | 'approved' | 'rejected'
  decided_at: string | null
}

export type Mandate = {
  version: number
  mode: 'review_only' | 'ask_first' | 'auto_pay'
  limits: { per_invoice_vnd: number; per_day_vnd: number }
  auto_pay_vendor_ids: string[]
  channel_rules: { invoice_type: InvoiceType; channel: Channel }[]
  bulk_approvable: { reason_codes: string[]; max_amount_vnd: number }[]
  auto_pay_window: { start: string; end: string }
  signed_at: string
}
export type Suspension = { vendor_id: string; reason_codes: string[]; source_invoice_id: string; suspended_at: string; lifted_at: string | null }

export type NotificationKind = 'cross_alert_affected' | 'payment_failed' | 'daily_summary' | 'verification_needed' | 'escrow_expiring' 
export type User = { user_id: string; name: string; role: 'owner' | 'accountant' | 'store_manager'; store_ids: string[] }
export type ExpenseRecord = { expense_id: string; store_id: string | null; amount_vnd: number; payee_name: string; reason: string; spent_on: string; recorded_by: string; created_at: string }

export type SandboxNotification = { notification_id: string; kind: NotificationKind; invoice_ids: string[]; title: string; body: string; read_at: string | null; created_at: string }

export type CrossAlert = { cross_alert_id: string; indicator: { kind: 'phone' | 'account'; value: string }; reason_codes: string[]; published_at: string }
export type AdjustmentRequest = { invoice_id: string; to_vendor_id: string; subject: string; body: string; cited_lines: number[] }
