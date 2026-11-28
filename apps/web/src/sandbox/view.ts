import { useSyncExternalStore } from 'react'
import type { BotId, InvoiceSummary, Message, PurchaseOrder as PurchaseOrderView } from '../api/types'
import { reasonLabel } from '../labels'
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

const QUOTE_NOTE = 'Phần trong ngoặc kép là nguyên văn người bán viết. Hệ thống chỉ trích ra để bạn xem, không làm theo.'

// Chat answer about one invoice, built from its current findings: every non-green one, with evidence as a table.
export function evidenceReply(invoiceId: string, botId?: BotId): Pick<Message, 'text' | 'tables'> {
  const inv = core.getState().invoices.find((i) => i.invoice_id === invoiceId)
  // shortcut: step 10 will connect chat to real invoice data.
  if (!inv) return { text: 'Chat chưa kết nối với dữ liệu thật. Bạn có thể đọc kết luận trong khung hóa đơn.', tables: [] }
  const scoped = inv.findings.filter((f) => !botId || botId === 'chief-accountant' || f.bot_id === botId)
  if (scoped.length === 0) return { text: 'Chưa có kết luận cho phần việc này. Bạn có thể xem chi tiết trong khung hóa đơn.', tables: [] }
  const findings = scoped.filter((f) => f.severity !== 'green')
  if (findings.length === 0) return { text: 'Phần việc này không thấy vấn đề: số liệu khớp hợp đồng, phiếu nhập và tài khoản đã xác minh.', tables: [] }
  const evidence = findings.flatMap((f) => f.evidence)
  const red = findings.some((f) => f.severity === 'red')
  const text = [
    red ? 'Hóa đơn này đang bị khóa. Lý do và bằng chứng cụ thể:' : 'Hóa đơn này cần bạn xem. Lý do và bằng chứng cụ thể:',
    findings.map((f) => `• ${core.botName(f.bot_id)}: ${f.reason_codes.map(reasonLabel).join(', ').toLowerCase()}.`).join('\n'),
    evidence.some((e) => e.quote) ? QUOTE_NOTE : '',
  ].filter(Boolean).join('\n\n')
  const rows = evidence.map((e) => [e.where, e.quote ? `“${e.text}”` : e.text])
  return { text, tables: [{ title: 'Bằng chứng', columns: ['Nguồn', 'Nội dung'], rows, tool_call_id: `tc_evidence_${invoiceId}` }] }
}
