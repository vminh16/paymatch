import type { Verification } from '../sandbox/model'
import { ApiError, http } from './http'
import type { ApiInvoiceSummary } from './invoices'

export type ApprovalPreview = {
  invoice_id: string
  job_id: string
  intent_hash: string
  payee: {
    vendor_account_id: string
    account_name: string
    bank_name: string | null
    account_number_masked: string | null
    merchant_id: string | null
  } | null
  amount_vnd: number
  channel: 'bank_transfer' | 'virtual_card' | 'escrow'
  gate_decision: 'ALLOW' | 'REQUIRE_APPROVAL' | 'DENY'
  allowed_methods: ('single' | 'bulk')[]
  verification_required: boolean
  phone_on_file_masked: string | null
  gate_reasons: { code: string; detail: string }[]
  action_hash: string
  expires_at: string
}

export type ApprovalInput = { intent_hash: string; job_id: string; auth_proof: string; verification?: Verification }
export type RejectReason = 'PRICE_ABOVE_CONTRACT' | 'PACK_SIZE_CHANGED' | 'QUANTITY_ABOVE_NORM' | 'NO_GOODS_RECEIPT' | 'DUPLICATE_INVOICE' | 'OTHER'
export type AdjustmentLetter = { subject: string; body: string }

const invoicePath = (id: string) => `/m/invoices/${id}`
const actionHeaders = () => ({ 'Idempotency-Key': crypto.randomUUID() })

export const getApprovalPreview = (id: string, verification?: Verification) =>
  http<ApprovalPreview>(`${invoicePath(id)}/approval-preview`, verification ? { body: { verification } } : undefined)

export const approveInvoice = (id: string, body: ApprovalInput) =>
  http<{ invoice: ApiInvoiceSummary }>(`${invoicePath(id)}:approve`, { body, headers: actionHeaders() })

export const payInvoiceNow = (id: string) =>
  http<ApiInvoiceSummary>(`${invoicePath(id)}:pay-now`, { body: {}, headers: actionHeaders() })

export const cancelInvoicePayment = (id: string) =>
  http<ApiInvoiceSummary>(`${invoicePath(id)}:cancel-payment`, { body: {}, headers: actionHeaders() })

export const rejectInvoice = (id: string, reason_code: RejectReason, note?: string) =>
  http<{ invoice: ApiInvoiceSummary; adjustment_request: AdjustmentLetter | null }>(`${invoicePath(id)}:reject`, { body: { reason_code, note }, headers: actionHeaders() })

export const getAdjustmentRequest = (id: string, reason?: RejectReason) => http<AdjustmentLetter>(`${invoicePath(id)}/adjustment-request${reason ? `?reason_code=${encodeURIComponent(reason)}` : ''}`).catch((error: unknown) => {
  if (error instanceof ApiError && error.status === 404) return null
  throw error
})
