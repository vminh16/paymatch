import { useSyncExternalStore } from 'react'
import type { InvoiceSummary, PurchaseOrder as PurchaseOrderView } from '../api/types'
import * as core from './core'
import type { Invoice } from './model'
import { seedState } from './seed'
import type { SandboxState } from './state'

// React side of the sandbox: one in-memory tenant, and a subscription that stands in for GET /m/events (SSE).
core.initSandbox(seedState)
let version = 0
core.subscribe(() => void version++)

export function useSandbox(): SandboxState {
  useSyncExternalStore(core.subscribe, () => version)
  return core.getState()
}

const WORKER_MS = 250
export function startWorker() {
  const id = setInterval(core.tick, WORKER_MS)
  return () => clearInterval(id)
}

export const storeName = (s: SandboxState, id: string | null) => s.stores.find((x) => x.store_id === id)?.name ?? 'Chưa gắn quán'
export const vendorName = (s: SandboxState, inv: Invoice) => s.vendors.find((v) => v.vendor_id === inv.vendor_id)?.name ?? null

export function summaryOf(s: SandboxState, inv: Invoice): InvoiceSummary {
  return {
    invoice_id: inv.invoice_id, store_name: storeName(s, inv.store_id), vendor_name: vendorName(s, inv), symbol: inv.parsed.symbol, number: inv.parsed.number,
    total_vnd: inv.parsed.total_vnd, status: inv.status, severity: inv.severity, reason_codes: inv.reason_codes, due_on: inv.scheduled_for ?? inv.due_on, updated_at: inv.updated_at,
  }
}
export const summaries = (s: SandboxState) => s.invoices.map((i) => summaryOf(s, i))

export function purchaseOrderViews(s: SandboxState): PurchaseOrderView[] {
  return s.purchaseOrders.map((p) => ({
    purchase_order_id: p.purchase_order_id, vendor_name: s.vendors.find((v) => v.vendor_id === p.vendor_id)?.name ?? '', store_name: storeName(s, p.store_id),
    lines: p.lines, total_vnd: p.total_vnd, status: p.status, created_at: p.created_at, expected_on: p.expected_on,
    invoice_id: s.invoices.find((i) => i.purchase_order_id === p.purchase_order_id)?.invoice_id ?? null,
  }))
}
