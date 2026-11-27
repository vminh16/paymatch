import { hashOf } from './hash'
import type { Approval, Channel, GateReason, Invoice, VendorAccount } from './model'
import { mandateOf, type SandboxState } from './state'

// Payment Gate stand-in (payment-gate.md §2): code, not an agent; the only place a payment can be ordered.
// It re-reads invoice, payee, mandate and policy itself and trusts nothing core or a bot computed.

export type Decision = 'ALLOW' | 'REQUIRE_APPROVAL' | 'DENY'
export type Evaluation = {
  decision: Decision
  reasons: GateReason[]
  channel: Channel
  payee: VendorAccount | null
  intent_hash: string
  verification_required: boolean
  allowed_methods: ('single' | 'bulk')[]
}

const hard = (code: string, detail: string): GateReason => ({ code, layer: 'hard_rule', detail })
const policy = (code: string, detail: string): GateReason => ({ code, layer: 'platform_policy', detail })
const rule = (code: string, detail: string): GateReason => ({ code, layer: 'mandate', detail })

export const heldEscrowOf = (s: SandboxState, inv: Invoice) =>
  inv.purchase_order_id ? s.escrows.find((e) => e.purchase_order_id === inv.purchase_order_id && e.status === 'held') ?? null : null

export function channelOf(s: SandboxState, inv: Invoice): Channel {
  if (heldEscrowOf(s, inv)) return 'escrow'
  return inv.findings.find((f) => f.proposed_channel)?.proposed_channel
    ?? mandateOf(s).channel_rules.find((r) => r.invoice_type === inv.invoice_type)?.channel
    ?? 'bank_transfer'
}

// Payee comes only from the vendor registry, never from the document (hard rule 1).
export function payeeOf(s: SandboxState, inv: Invoice, channel: Channel): VendorAccount | null {
  if (channel === 'escrow') {
    const escrow = heldEscrowOf(s, inv)
    return s.accounts.find((a) => a.vendor_account_id === escrow?.vendor_account_id) ?? null
  }
  const kind = channel === 'virtual_card' ? 'card_merchant' : 'bank_account'
  return s.accounts.find((a) => a.vendor_id === inv.vendor_id && a.kind === kind && a.status === 'verified') ?? null
}

export const intentHashOf = (inv: Invoice, payee: VendorAccount | null, channel: Channel) =>
  hashOf({ v: 1, kind: 'invoice', invoice_id: inv.invoice_id, document_sha256: inv.document.sha256, payee_account_id: payee?.vendor_account_id ?? null, amount_vnd: inv.parsed.total_vnd, channel })

export const escrowHashOf = (purchase_order_id: string, vendor_account_id: string, amount_vnd: number) =>
  hashOf({ v: 1, kind: 'escrow', purchase_order_id, vendor_account_id, amount_vnd, channel: 'escrow' })

const crossAlertHit = (inv: Invoice) => inv.reason_codes.includes('CROSS_ALERT_HIT') || inv.verification_required

// Mandate-approved amounts settled or reserved today; manual approvals do not draw on the auto-pay budget.
export function autoPaidToday(s: SandboxState, exceptInvoiceId?: string): number {
  const mandateApprovals = new Set(s.approvals.filter((a) => a.method === 'mandate').map((a) => a.approval_id))
  return s.intents
    .filter((i) => i.invoice_id !== exceptInvoiceId && mandateApprovals.has(i.approval_id) && ['authorized', 'executing', 'settled'].includes(i.status) && (i.settled_at ?? i.created_at).startsWith(s.today))
    .reduce((sum, i) => sum + i.amount_vnd, 0)
}

// Why this invoice may not go out on the mandate alone; empty = auto-pay allowed.
export function autoPayBlockers(s: SandboxState, inv: Invoice, now: string, channel: Channel): GateReason[] {
  const m = mandateOf(s)
  const out: GateReason[] = []
  const amount = inv.parsed.total_vnd
  if (m.mode !== 'auto_pay') out.push(rule('MANDATE_NOT_AUTO_PAY', 'Quy tắc chi tiền đang ở chế độ hỏi trước, không tự chi.'))
  if (inv.severity !== 'green') out.push(rule('APPROVAL_MISSING', 'Hóa đơn có điểm cần xem nên phải được chủ chuỗi duyệt.'))
  if (!inv.vendor_id || !m.auto_pay_vendor_ids.includes(inv.vendor_id)) out.push(rule('VENDOR_NOT_IN_AUTO_PAY', 'Nhà cung cấp chưa nằm trong danh sách tự chi.'))
  if (s.suspensions.some((x) => x.vendor_id === inv.vendor_id && !x.lifted_at)) out.push(rule('VENDOR_SUSPENDED', 'Nhà cung cấp đang bị tạm dừng tự chi sau một hóa đơn bất thường.'))
  const perInvoice = Math.min(m.limits.per_invoice_vnd, s.platform.per_invoice_vnd)
  if (amount > perInvoice) out.push((amount > s.platform.per_invoice_vnd ? policy : rule)('ABOVE_PER_INVOICE_LIMIT', `Vượt hạn mức tự chi ${perInvoice.toLocaleString('vi-VN')}đ mỗi hóa đơn.`))
  const perDay = Math.min(m.limits.per_day_vnd, s.platform.per_day_vnd)
  const used = autoPaidToday(s, inv.invoice_id)
  if (used + amount > perDay) out.push((used + amount > s.platform.per_day_vnd ? policy : rule)('ABOVE_DAILY_LIMIT', `Hôm nay đã tự chi ${used.toLocaleString('vi-VN')}đ, trần ${perDay.toLocaleString('vi-VN')}đ mỗi ngày.`))
  const time = now.slice(11, 16)
  if (time < m.auto_pay_window.start || time > m.auto_pay_window.end) out.push(rule('OUTSIDE_TIME_WINDOW', `Chỉ tự chi từ ${m.auto_pay_window.start} đến ${m.auto_pay_window.end}.`))
  const allowed = m.channel_rules.find((r) => r.invoice_type === inv.invoice_type)?.channel
  if (allowed && allowed !== channel) out.push(rule('CHANNEL_NOT_ALLOWED', 'Kênh trả không đúng quy tắc cho loại hóa đơn này.'))
  return out
}

export function bulkAllowed(s: SandboxState, inv: Invoice): boolean {
  if (inv.status !== 'pending_approval' || inv.verification_required || inv.severity === 'red') return false
  if (inv.severity === 'green') return true
  return mandateOf(s).bulk_approvable.some((r) => inv.reason_codes.every((c) => r.reason_codes.includes(c)) && inv.parsed.total_vnd <= r.max_amount_vnd)
}

/** POST /gate/evaluate (no side effects). With `approval`, the same checks Gate runs before it authorizes an intent. */
export function evaluate(s: SandboxState, inv: Invoice, now: string, approval?: Approval): Evaluation {
  const channel = channelOf(s, inv)
  const payee = payeeOf(s, inv, channel)
  const intent_hash = intentHashOf(inv, payee, channel)
  const deny: GateReason[] = []
  if (s.kill_switch) deny.push(hard('KILL_SWITCH', 'MoMo đang tạm dừng mọi lệnh chi.'))
  if (inv.status === 'paid' || s.intents.some((i) => i.invoice_id === inv.invoice_id && i.status === 'settled'))
    deny.push(hard('ALREADY_PAID', 'Hóa đơn này đã được trả.'))
  if (inv.status === 'blocked' || (inv.severity === 'red' && channel !== 'escrow')) deny.push(hard('BLOCKED_INVOICE', 'Hóa đơn đang bị chặn (đỏ).'))
  if (inv.reason_codes.includes('OFFICIAL_FRAUD_LIST')) deny.push(hard('OFFICIAL_FRAUD_LIST', 'Người nhận nằm trong danh sách lừa đảo chính thức.'))
  if (!payee) deny.push(hard('PAYEE_NOT_VERIFIED', 'Nhà cung cấp chưa có tài khoản đã xác minh cho kênh trả này.'))
  if (approval && crossAlertHit(inv) && approval.verification?.result !== 'confirmed')
    deny.push(hard('CROSS_ALERT_UNVERIFIED', 'Người nhận khớp cảnh báo chéo mà chưa có xác minh qua số điện thoại lưu sẵn.'))
  if (approval && (approval.status !== 'active' || approval.job_id !== inv.job_id || approval.intent_hash !== intent_hash))
    deny.push(hard('APPROVAL_STALE', 'Lần duyệt không còn khớp hóa đơn, người nhận hoặc số tiền hiện tại.'))

  const verification_required = crossAlertHit(inv)
  const allowed_methods: Evaluation['allowed_methods'] = bulkAllowed(s, inv) ? ['single', 'bulk'] : ['single']
  if (deny.length) return { decision: 'DENY', reasons: deny, channel, payee, intent_hash, verification_required, allowed_methods }

  if (approval && approval.method !== 'mandate') return { decision: 'ALLOW', reasons: [], channel, payee, intent_hash, verification_required, allowed_methods }
  // shortcut: escrow invoices never go out on the mandate alone (F7 needs the owner's escrow-channel approval).
  const blockers = channel === 'escrow' ? [rule('APPROVAL_MISSING', 'Giải ngân cọc cần chủ chuỗi duyệt hóa đơn giao hàng.')] : autoPayBlockers(s, inv, now, channel)
  if (blockers.length === 0) return { decision: 'ALLOW', reasons: [], channel, payee, intent_hash, verification_required, allowed_methods }
  // A mandate approval that no longer satisfies the mandate is denied, not sent back for approval.
  if (approval) return { decision: 'DENY', reasons: blockers, channel, payee, intent_hash, verification_required, allowed_methods }
  return { decision: 'REQUIRE_APPROVAL', reasons: blockers, channel, payee, intent_hash, verification_required, allowed_methods }
}

