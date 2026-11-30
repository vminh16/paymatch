import { ApiError, http } from './http'
import type { ApiInvoiceSummary } from './invoices'
import type { Channel, InvoiceType } from '../api/model'

export type MandatePayload = {
  mode: 'review_only' | 'ask_first' | 'auto_pay'
  limits: { per_invoice_vnd: number; per_day_vnd: number }
  auto_pay_vendor_ids: string[]
  channel_rules: { invoice_type: InvoiceType; channel: Channel }[]
  bulk_approvable: { reason_codes: string[]; max_amount_vnd: number }[]
  auto_pay_window: { start: string; end: string }
}
export type Mandate = MandatePayload & { mandate_id: string; version: number; signed: { at: string }; created_at: string }
export type PlatformLimits = { auto_pay_per_invoice_vnd: number; auto_pay_per_day_vnd: number; updated_at: string }
export type Suspension = { vendor_id: string; reason_codes: string[]; source_invoice_id: string; suspended_at: string; lifted_at: string | null; lifted_by: string | null }
export type Vendor = { vendor_id: string; name: string; status: 'active' | 'inactive' }
export type ApprovalQueue = { groups: { key: string; label: string; count: number; total_vnd: number; bulk_approvable_count: number; invoices: ApiInvoiceSummary[] }[] }
export type ExclusionCode = 'INTENT_HASH_MISMATCH' | 'NOT_BULK_APPROVABLE' | 'INVALID_STATE' | 'VERIFICATION_REQUIRED' | 'GATE_DENIED'
export type BatchPreview = { preview_id: string; mandate_version: number; action_hash: string; expires_at: string; eligible_total_vnd: number; items: { invoice_id: string; intent_hash: string | null; eligible: boolean; excluded_reason: ExclusionCode | null; amount_vnd: number | null }[] }
export type Batch = { batch_id: string; preview_id: string; mandate_version: number; created_by: string; created_at: string; items: { invoice_id: string; intent_hash: string | null; result: 'approved' | 'excluded'; excluded_reason: ExclusionCode | null; approval_id: string | null }[] }
const headers = () => ({ 'Idempotency-Key': crypto.randomUUID() })
export const getMandate = () => http<Mandate>('/m/mandate').catch((e: unknown) => {
  if (e instanceof ApiError && e.status === 404) return null
  throw e
})
export const getPlatformLimits = () => http<PlatformLimits>('/m/platform-limits')
export const getSuspensions = () => http<Suspension[]>('/m/auto-pay-suspensions')
export async function getVendors() {
  const vendors: Vendor[] = []
  let cursor: string | null = null
  do {
    const page: { items: Vendor[]; next_cursor: string | null } = await http(`/m/vendors?limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    vendors.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return vendors
}
export const previewOperation = (action: 'sign_mandate' | 'lift_auto_pay_suspension', resource_id: string, payload: MandatePayload | Record<string, never>) => http<{ action_hash: string }>('/m/step-up-previews', { body: { action, resource_id, payload } })
export const signMandate = (payload: MandatePayload, auth_proof: string) => http<Mandate>('/m/mandates', { body: { ...payload, auth_proof }, headers: headers() })
export const liftSuspension = (vendorId: string, auth_proof: string) => http<Suspension>(`/m/auto-pay-suspensions/${vendorId}:lift`, { body: { auth_proof }, headers: headers() })
export const getApprovalQueue = () => http<ApprovalQueue>('/m/approval-queue')
export const previewBatch = (invoice_ids: string[], idempotencyKey?: string) =>
  http<BatchPreview>('/m/approval-batches:preview', { body: { invoice_ids }, headers: { 'Idempotency-Key': idempotencyKey ?? crypto.randomUUID() } })
export const createBatch = (preview_id: string, auth_proof: string, idempotencyKey?: string) =>
  http<Batch>('/m/approval-batches', { body: { preview_id, auth_proof }, headers: { 'Idempotency-Key': idempotencyKey ?? crypto.randomUUID() } })
