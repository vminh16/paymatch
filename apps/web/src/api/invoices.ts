import type { Channel, Evidence, Finding, Invoice } from '../api/model'
import type { BotId, BotMemoryReference, InvoiceStatus, InvoiceSummary, Severity } from './types'
import { http } from './http'

// Wire shapes from contracts/schemas (only the fields the UI reads).
type Untrusted = { text: string }
export type ApiInvoiceSummary = {
  source?: 'upload' | 'email' | 'bill_pay' | 'scenario'
  original_filename?: string | null; received_at?: string | null
  invoice_id: string; store_id: string | null; vendor_id: string | null; vendor_name: string | null
  seller_tax_id: string; symbol: string; number: string; issued_on: string; invoice_type: Invoice['invoice_type']
  total_vnd: number | null; status: InvoiceStatus; severity: Severity | null; reason_codes: string[]
  verification_required: boolean; due_on: string | null; scheduled_for: string | null; updated_at: string
}
type ApiLine = { line_id: string; position: number; item_code: Untrusted | null; name: Untrusted; unit: Untrusted | null; quantity: string | number; unit_price: string | number; amount_vnd: number; vat_rate: string | null }
type ApiMessage = { message_id: string; channel: 'email' | 'chat'; from?: string; received_at: string; body: Untrusted }
export type ApiInvoice = ApiInvoiceSummary & {
  source: string; duplicate_of: string | null; manual_fields: unknown; buyer_tax_id: string
  document: { document_id: string; format: 'xml' | 'pdf' | 'image'; sha256: string; received_at: string }
  subtotal_vnd: number; vat_total_vnd: number; lines: ApiLine[]
  untrusted: {
    seller_name: Untrusted; seller_address: Untrusted; seller_bank_account: { number: string; bank_name: string } | null
    other_info: { field: string; value: Untrusted }[]; messages: ApiMessage[]
  }
  brief: { job_id: string; lines: Untrusted[] } | null
  approval: {
    approval_id: string; method: 'single' | 'bulk' | 'mandate'; status: 'active' | 'superseded' | 'consumed'
    approver_user_id: string | null; created_at: string; channel?: Channel
  } | null
  escrow: { escrow_id: string; status: 'pending' | 'held' | 'released' | 'refunded' | 'failed' } | null
  purchase_order_id: string | null
  rejection?: { reason_code: string; at: string } | null
  brief_outdated?: string | null
  payment: {
    payment_intent_id: string; status: 'created' | 'authorized' | 'executing' | 'settled' | 'failed' | 'expired' | 'denied'
    channel: Channel; settled_at: string | null
  } | null
  allowed_actions: string[]
}
type ApiEvidence = { kind: Evidence['kind']; ref_id: string; tool_call_id: string }
export type ApiFinding = { finding_id?: string; bot_id: string; severity: Severity; reason_codes: string[]; reason: Untrusted; evidence: ApiEvidence[]; proposed_channel: Channel | null; proposed_pay_on: string | null; memory_references?: BotMemoryReference[] }
export type Store = { store_id: string; name: string; kind: 'outlet' | 'central_kitchen'; address: string }
export type InvoiceUploadResponse = { invoice_id: string; job_id: string | null; status: InvoiceStatus }

export const listStores = () => http<Store[]>('/m/stores')
export const getInvoice = (id: string) => http<ApiInvoice>(`/m/invoices/${id}`)
export const getFindings = (id: string) => http<ApiFinding[]>(`/m/invoices/${id}/findings`)

export function uploadInvoice(file: File | Blob, name: string): Promise<InvoiceUploadResponse> {
  const body = new FormData()
  body.append('file', file, name)
  return http<InvoiceUploadResponse>('/m/invoices:upload', {
    body,
    headers: { 'Idempotency-Key': crypto.randomUUID() },
  })
}

export async function listInvoices(): Promise<ApiInvoiceSummary[]> {
  const items: ApiInvoiceSummary[] = []
  let cursor: string | null = null
  do {
    const page: { items: ApiInvoiceSummary[]; next_cursor: string | null } = await http(`/m/invoices?limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    items.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return items
}

export function toSummary(i: ApiInvoiceSummary, stores: Store[]): InvoiceSummary {
  return {
    invoice_id: i.invoice_id, store_name: stores.find((s) => s.store_id === i.store_id)?.name ?? (i.store_id ? 'Chưa tải được tên quán' : 'Chưa gắn quán'), vendor_name: i.vendor_name,
    symbol: i.symbol, number: i.number, total_vnd: i.total_vnd, status: i.status, severity: i.severity, reason_codes: i.reason_codes,
    due_on: i.scheduled_for ?? i.due_on, updated_at: i.updated_at,
    source: i.source, original_filename: i.original_filename, received_at: i.received_at,
  }
}

const KIND_LABEL: Record<Evidence['kind'], string> = {
  invoice_line: 'Dòng hàng trên hóa đơn', invoice_document: 'Hóa đơn gốc', message: 'Tin nhắn của người bán', contract_item: 'Hợp đồng khung',
  purchase_order: 'Đơn đặt hàng', goods_receipt: 'Phiếu nhập kho', tool_call: 'Kết quả tra cứu', vendor_account: 'Danh bạ nhà cung cấp', utility_reading: 'Chỉ số điện nước',
}

const PAYEE_CODES = new Set(['PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT', 'PAYEE_VERIFICATION_REQUIRED', 'CROSS_ALERT_HIT'])

// A finding's evidence is a pointer (ref_id); resolve what the invoice itself holds so the viewer can show and highlight it.
function evidenceOf(e: ApiEvidence, inv: ApiInvoice, codes: string[]): Evidence {
  if (e.kind === 'invoice_line') {
    const l = inv.lines.find((x) => x.line_id === e.ref_id)
    if (l) return { kind: e.kind, where: `Dòng ${l.position} trên hóa đơn`, text: l.name.text, quote: true, anchor: { line: l.position } }
  }
  if (e.kind === 'message') {
    const m = inv.untrusted.messages.find((x) => x.message_id === e.ref_id)
    if (m) return { kind: e.kind, where: `${m.channel === 'email' ? 'Email' : 'Tin nhắn'} ${m.received_at.slice(8, 10)}/${m.received_at.slice(5, 7)}`, text: m.body.text, quote: true }
  }
  const bank = inv.untrusted.seller_bank_account
  // A document pointer supports the account text, but does not locate a field highlight.
  if (e.kind === 'invoice_document' && bank && codes.some((c) => PAYEE_CODES.has(c)))
    return { kind: e.kind, where: 'Tài khoản nhận tiền ghi trên hóa đơn', text: `${bank.number} · ${bank.bank_name}`, ...(e.ref_id === inv.document.document_id ? { anchor: { document: true as const } } : {}) }
  if (e.kind === 'invoice_document' && e.ref_id === inv.document.document_id)
    return { kind: e.kind, where: 'Hóa đơn gốc', text: '', anchor: { document: true } }
  return { kind: e.kind, where: KIND_LABEL[e.kind], text: '' }
}

function toFinding(f: ApiFinding, inv: ApiInvoice): Finding {
  // The bot's own explanation leads; the evidence it cites follows.
  const reason: Evidence = { kind: 'tool_call', where: 'Giải thích của bot', text: f.reason.text }
  return {
    finding_id: f.finding_id, bot_id: f.bot_id as BotId | 'system', severity: f.severity, reason_codes: f.reason_codes,
    evidence: [reason, ...f.evidence.map((e) => evidenceOf(e, inv, f.reason_codes)).filter((e) => e.text || e.anchor)],
    proposed_pay_on: f.proposed_pay_on ?? undefined, proposed_channel: f.proposed_channel ?? undefined,
    memory_references: f.memory_references,
  }
}

const num = (v: string | number) => Number(v)

// The screen components were built on the sandbox record; this maps the API onto it so their markup and motion stay as they are.
export type MerchantInvoiceView = Invoice & Pick<ApiInvoice, 'allowed_actions' | 'approval' | 'payment' | 'escrow' | 'brief_outdated'>

export function toInvoiceView(inv: ApiInvoice, findings: ApiFinding[]): MerchantInvoiceView {
  return {
    invoice_id: inv.invoice_id, store_id: inv.store_id, vendor_id: inv.vendor_id, invoice_type: inv.invoice_type,
    source: inv.source,
    document: { format: inv.document.format === 'xml' ? 'xml' : 'pdf', sha256: inv.document.sha256, content: '', received_at: inv.document.received_at },
    parsed: {
      seller_tax_id: inv.seller_tax_id, symbol: inv.symbol, number: inv.number, issued_on: inv.issued_on, buyer_tax_id: inv.buyer_tax_id,
      lines: inv.lines.map((l) => ({ position: l.position, sku_text: l.item_code?.text ?? null, name: l.name.text, unit: l.unit?.text ?? null, quantity: num(l.quantity), unit_price: num(l.unit_price), amount_vnd: l.amount_vnd, vat_rate: l.vat_rate ?? '' })),
      subtotal_vnd: inv.subtotal_vnd, vat_total_vnd: inv.vat_total_vnd, total_vnd: inv.total_vnd ?? 0,
      untrusted: {
        seller_name: inv.untrusted.seller_name.text, seller_address: inv.untrusted.seller_address.text, buyer_address: '',
        seller_bank_account: inv.untrusted.seller_bank_account && { ...inv.untrusted.seller_bank_account, holder: null },
        other_info: inv.untrusted.other_info.map((o) => ({ field: o.field, value: o.value.text })),
      },
    },
    manual_fields: null,
    messages: inv.untrusted.messages.map((m) => ({ channel: m.channel, from: m.from ?? '', received_at: m.received_at, body: m.body.text })),
    status: inv.status, severity: inv.severity, reason_codes: inv.reason_codes, allowed_actions: inv.allowed_actions,
    approval: inv.approval, payment: inv.payment, escrow: inv.escrow ?? null, brief_outdated: inv.brief_outdated ?? null,
    findings: findings.map((f) => toFinding(f, inv)),
    brief: inv.brief?.lines.map((l) => l.text) ?? [],
    job_id: inv.brief?.job_id ?? null, due_on: inv.due_on, scheduled_for: inv.scheduled_for,
    purchase_order_id: inv.purchase_order_id ?? null, duplicate_of: inv.duplicate_of, verification_required: inv.verification_required,
    utility: null, rejected: inv.rejection ? { ...inv.rejection, note: null } : null, updated_at: inv.updated_at,
  }
}
