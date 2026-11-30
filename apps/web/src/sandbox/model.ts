import type { Investigation } from './investigate'
import type { InvoiceType, Channel, JobEvent, Verification } from '../api/model'
export type { InvoiceType, Channel, DocField, InvoiceLine, UntrustedMessage, ParsedInvoice, Evidence, Finding, JobEvent, Invoice, Verification } from '../api/model'

// Records of the browser sandbox. Shapes follow docs/05-api/schemas.md; fields the UI never needs are left out.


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

export type Job = { job_id: string; invoice_id: string; events: JobEvent[]; result: Investigation; completes_at: number; applied: boolean }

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

export type SandboxNotification = { notification_id: string; kind: NotificationKind; invoice_ids: string[]; title: string; body: string; read_at: string | null; created_at: string }

export type CrossAlert = { cross_alert_id: string; indicator: { kind: 'phone' | 'account'; value: string }; reason_codes: string[]; published_at: string }
export type AdjustmentRequest = { invoice_id: string; to_vendor_id: string; subject: string; body: string; cited_lines: number[] }
