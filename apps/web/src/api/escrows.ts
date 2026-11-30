import { http } from './http'
import { listAll } from './purchase-orders'

export type Escrow = { escrow_id: string; status: 'pending' | 'held' | 'released' | 'refunded' | 'failed'; amount_vnd: number; expires_on: string; release_invoice_id?: string | null; released_at?: string | null }
export type EscrowPreview = {
  action_hash: string
  gate_decision: 'ALLOW' | 'REQUIRE_APPROVAL' | 'DENY'
  gate_reasons: { code: string; detail: string }[]
}
export type EscrowInput = {
  purchase_order_id: string; vendor_account_id: string; amount_vnd: number; expires_on: string; source_invoice_id: string; auth_proof: string
}

export const listEscrows = (vendorId: string) =>
  listAll<Escrow & { purchase_order_id: string }>(`/m/escrows?vendor_id=${encodeURIComponent(vendorId)}`)

export const getEscrow = (id: string) => http<Escrow>(`/m/escrows/${id}`)

export const getEscrowPreview = (purchaseOrderId: string, vendorAccountId: string, amountVnd: number) =>
  http<EscrowPreview>(`/m/purchase-orders/${purchaseOrderId}/escrow-preview?${new URLSearchParams({ vendor_account_id: vendorAccountId, amount_vnd: String(amountVnd) })}`)

export const createEscrow = (body: EscrowInput) =>
  http<Escrow>('/m/escrows', { body, headers: { 'Idempotency-Key': crypto.randomUUID() } })
