import type { InvoiceStatus } from '../api/types'
import { BOTS } from '../bots'
import { vnd } from '../lib/format'
import { autoPaidToday, channelOf, escrowHashOf, evaluate, heldEscrowOf, bulkAllowed } from './gate'
import { hashOf } from './hash'
import { botsFor, FIRST_TOOL, investigate, packOf, perUnit } from './investigate'
import type { AdjustmentRequest, Approval, ExpenseRecord, Finding, Invoice, Job, JobEvent, Mandate, ParsedInvoice, PaymentIntent, UntrustedMessage, User, Verification } from './model'
import { floorSeverity, maxSeverity, QT03 } from './reasons'
import { mandateOf, type SandboxState, type TraceEvent } from './state'
import { arithmeticOk, parseInvoiceXml } from './xml'

// In-browser stand-in for core (merchant-api + core-worker), Gate and sim-world rails/identity.
// shortcut: one module and one in-memory state instead of services over HTTP; swap for /m/* calls when core runs.

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

// ---------- store and clock ----------
let state: SandboxState
let seedFn: () => SandboxState
const listeners = new Set<() => void>()
let clockMs = () => Date.now()
let dayStartMs = 0
// shortcut: the sandbox day starts at 10:00 and runs on real elapsed time, so the auto-pay window check is stable in demos.
const DAY_START_MIN = 10 * 60

export const JOB_STEP_MS = 1100
export const EXECUTE_DELAY_MS = 2500

export function initSandbox(seed: () => SandboxState, clock: () => number = () => Date.now()) {
  seedFn = seed
  clockMs = clock
  dayStartMs = clock()
  state = seed()
  emit()
}
export const getState = () => state
export const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}
function emit() {
  listeners.forEach((fn) => fn())
}
export const nowMs = () => clockMs()
export function nowIso(): string {
  const min = Math.min(DAY_START_MIN + Math.floor((clockMs() - dayStartMs) / 60000), 23 * 60 + 59)
  const sec = ((Math.floor((clockMs() - dayStartMs) / 1000) % 60) + 60) % 60
  const p = (n: number) => String(n).padStart(2, '0')
  return `${state.today}T${p(Math.floor(min / 60))}:${p(min % 60)}:${p(sec)}+07:00`
}
const nextId = (prefix: string) => `${prefix}_${++state.seq}`

function trace(e: Omit<TraceEvent, 'seq' | 'at'>) {
  state.trace.push({ ...e, seq: ++state.seq, at: nowIso() })
}
function move(inv: Invoice, to: InvoiceStatus, actor: TraceEvent['actor'], detail: string) {
  const from = inv.status
  if (from === to) return
  inv.status = to
  inv.updated_at = nowIso()
  trace({ event: 'invoice.status_changed', actor, invoice_id: inv.invoice_id, from, to, detail })
}
function notify(kind: SandboxState['notifications'][number]['kind'], invoice_ids: string[], title: string, body: string) {
  state.notifications.unshift({ notification_id: nextId('ntf'), kind, invoice_ids, title, body, read_at: null, created_at: nowIso() })
}
const mutate = <T>(fn: () => T): T => {
  const out = fn()
  emit()
  return out
}

export const invoiceOf = (id: string) => {
  const inv = state.invoices.find((i) => i.invoice_id === id)
  if (!inv) throw new ApiError(404, 'NOT_FOUND', 'Không tìm thấy hóa đơn')
  return inv
}
const vendorOf = (inv: Invoice) => state.vendors.find((v) => v.vendor_id === inv.vendor_id) ?? null
const activeApproval = (inv: Invoice) => state.approvals.find((a) => a.invoice_id === inv.invoice_id && a.status === 'active') ?? null
const liveIntent = (inv: Invoice) => state.intents.find((i) => i.invoice_id === inv.invoice_id && ['created', 'authorized', 'executing'].includes(i.status)) ?? null

function supersede(inv: Invoice, reason: string) {
  for (const a of state.approvals.filter((x) => x.invoice_id === inv.invoice_id && x.status === 'active')) {
    a.status = 'superseded'
    a.superseded_reason = reason
    trace({ event: 'approval.superseded', actor: 'core', invoice_id: inv.invoice_id, detail: reason })
  }
  const intent = liveIntent(inv)
  if (intent && intent.status === 'authorized') {
    intent.status = 'expired'
    trace({ event: 'payment.expired', actor: 'gate', invoice_id: inv.invoice_id, detail: `Hủy lệnh chi đã giữ chỗ (${reason}).` })
  }
  inv.scheduled_for = null
}

// ---------- step-up (sim identity) ----------
export type AuthProof = { jti: string; action_hash: string; exp: number }

export function stepUpChallenge(action_hash: string) {
  return mutate(() => {
    // shortcut: the OTP is generated here and shown as a sandbox hint; the real one comes from the MoMo identity SDK.
    const otp = String(100000 + ((state.seq * 7919 + action_hash.charCodeAt(0) * 31) % 900000))
    const c = { challenge_id: nextId('chl'), action_hash, otp, expires_at: nowMs() + 5 * 60_000, verified: false }
    state.challenges.push(c)
    return { challenge_id: c.challenge_id, expires_at: c.expires_at, sandbox_otp: otp }
  })
}
export function verifyStepUp(challenge_id: string, otp: string): AuthProof {
  const c = state.challenges.find((x) => x.challenge_id === challenge_id)
  if (!c || c.expires_at < nowMs()) throw new ApiError(410, 'CHALLENGE_EXPIRED', 'Mã xác thực đã hết hạn')
  if (c.otp !== otp.trim()) throw new ApiError(401, 'OTP_INVALID', 'Mã OTP không đúng')
  c.verified = true
  return { jti: `jti_${challenge_id}`, action_hash: c.action_hash, exp: nowMs() + 5 * 60_000 }
}
function checkProof(proof: AuthProof | undefined, expected: string) {
  if (!proof || proof.action_hash !== expected || proof.exp < nowMs() || state.usedJti.includes(proof.jti))
    throw new ApiError(403, 'STEP_UP_REQUIRED', 'Cần xác thực lại cho đúng giao dịch này')
  state.usedJti.push(proof.jti)
}

// ---------- ingest + investigation ----------
export type IngestInput = {
  invoice_id?: string
  source: Invoice['source']
  xml?: string
  pdf?: { parsed: ParsedInvoice; note: string; entered_by: string }
  messages?: UntrustedMessage[]
  store_id?: string | null
  invoice_type?: Invoice['invoice_type']
  utility?: Invoice['utility']
  due_on?: string
  received_at?: string
}

const addDays = (date: string, n: number) => {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

export function ingest(input: IngestInput, opts: { instant?: boolean } = {}): Invoice {
  const parsed = input.xml ? parseInvoiceXml(input.xml) : input.pdf!.parsed
  if (input.xml && !arithmeticOk(parsed)) throw new ApiError(422, 'AMOUNT_MISMATCH', 'Tổng tiền trên hóa đơn không khớp các dòng hàng')
  if (parsed.buyer_tax_id && parsed.buyer_tax_id !== state.tenant.tax_id) throw new ApiError(422, 'BUYER_MISMATCH', 'Hóa đơn không xuất cho cửa hàng của bạn')
  const vendor = state.vendors.find((v) => v.tax_id === parsed.seller_tax_id) ?? null
  const duplicate = state.invoices.find((i) => i.parsed.seller_tax_id === parsed.seller_tax_id && i.parsed.symbol === parsed.symbol && i.parsed.number === parsed.number)
  const po = vendor ? state.purchaseOrders.find((p) => p.vendor_id === vendor.vendor_id && p.status === 'open' && !state.invoices.some((i) => i.purchase_order_id === p.purchase_order_id)) : null
  const content = input.xml ?? input.pdf!.note
  const inv: Invoice = {
    invoice_id: input.invoice_id ?? nextId('inv'),
    store_id: input.store_id ?? po?.store_id ?? null,
    vendor_id: vendor?.vendor_id ?? null,
    invoice_type: input.invoice_type ?? vendor?.invoice_type ?? 'goods',
    source: input.source,
    document: { format: input.xml ? 'xml' : 'pdf', sha256: hashOf(content), content, received_at: input.received_at ?? nowIso() },
    parsed,
    manual_fields: input.pdf ? { entered_by: input.pdf.entered_by, entered_at: input.received_at ?? nowIso() } : null,
    messages: input.messages ?? [],
    status: 'new',
    severity: null,
    reason_codes: [],
    findings: [],
    brief: [],
    job_id: null,
    due_on: input.due_on ?? addDays(parsed.issued_on, vendor?.payment_terms_days ?? 0),
    scheduled_for: null,
    purchase_order_id: po?.purchase_order_id ?? null,
    duplicate_of: duplicate?.invoice_id ?? null,
    verification_required: false,
    utility: input.utility ?? null,
    rejected: null,
    updated_at: nowIso(),
  }
  state.invoices.unshift(inv)
  trace({ event: 'invoice.ingested', actor: 'core', invoice_id: inv.invoice_id, detail: `Nhận ${inv.document.format === 'xml' ? 'file XML' : 'hóa đơn PDF nhập tay'} từ ${input.source === 'upload' ? 'tải lên' : input.source}.` })
  startJob(inv, opts.instant)
  emit()
  return inv
}

function startJob(inv: Invoice, instant = false) {
  move(inv, 'investigating', 'core', 'Bắt đầu điều tra')
  const vendor = vendorOf(inv)
  const result = investigate({
    invoice: inv,
    vendor,
    accounts: state.accounts.filter((a) => a.vendor_id === inv.vendor_id),
    contract: state.contract.filter((c) => c.vendor_id === inv.vendor_id),
    purchaseOrder: state.purchaseOrders.find((p) => p.purchase_order_id === inv.purchase_order_id) ?? null,
    receipts: state.receipts,
    taxRiskList: state.taxRiskList,
    crossAlerts: state.crossAlerts,
    mandate: mandateOf(state),
    balance_vnd: state.balance_vnd,
    today: state.today,
  })
  const start = nowMs()
  const bots = botsFor(inv.invoice_type)
  const at = (ms: number) => ({ at: new Date(start + ms).toISOString(), at_ms: instant ? start : start + ms })
  const events: JobEvent[] = [{ event: 'supervisor.step', bot_id: 'chief-accountant', ...at(0) }]
  bots.forEach((bot, i) => {
    const t = 400 + i * JOB_STEP_MS
    const sev = result.findings.find((f) => f.bot_id === bot)?.severity
    events.push({ event: 'bot.started', bot_id: bot, ...at(t) }, { event: 'bot.tool_called', bot_id: bot, tool_id: FIRST_TOOL[bot], ...at(t + 350) }, { event: 'bot.finished', bot_id: bot, severity: sev, ...at(t + JOB_STEP_MS - 150) })
  })
  const end = 400 + bots.length * JOB_STEP_MS + 300
  events.push({ event: 'job.completed', severity: result.severity, ...at(end) })
  const job: Job = { job_id: nextId('job'), invoice_id: inv.invoice_id, events, result, completes_at: instant ? start : start + end, applied: false }
  state.jobs.push(job)
  if (instant) applyJob(job)
}

function applyJob(job: Job) {
  const inv = invoiceOf(job.invoice_id)
  const r = job.result
  job.applied = true
  supersede(inv, 'Có kết quả điều tra mới')
  inv.job_id = job.job_id
  inv.findings = r.findings
  inv.brief = r.brief
  inv.severity = r.severity
  inv.reason_codes = r.reason_codes
  inv.verification_required = r.verification_required
  trace({ event: 'job.completed', actor: 'bot', invoice_id: inv.invoice_id, detail: `${r.findings.length} kết luận, mức ${r.severity === 'red' ? 'đỏ' : r.severity === 'yellow' ? 'vàng' : 'xanh'}.` })
  suspendIfNeeded(inv)
  routeAfterInvestigation(inv, r.proposed_pay_on)
}

// QT-03: one of these codes takes the vendor out of auto-pay until the owner lifts it.
function suspendIfNeeded(inv: Invoice) {
  const codes = inv.reason_codes.filter((c) => QT03.has(c))
  if (!codes.length || !inv.vendor_id || !mandateOf(state).auto_pay_vendor_ids.includes(inv.vendor_id)) return
  if (state.suspensions.some((s) => s.vendor_id === inv.vendor_id && !s.lifted_at)) return
  state.suspensions.push({ vendor_id: inv.vendor_id, reason_codes: codes, source_invoice_id: inv.invoice_id, suspended_at: nowIso(), lifted_at: null })
  trace({ event: 'auto_pay.suspended', actor: 'core', invoice_id: inv.invoice_id, detail: `${vendorOf(inv)?.name} bị tạm dừng tự chi.` })
}

function routeAfterInvestigation(inv: Invoice, payOn: string) {
  if (inv.severity === 'red') {
    move(inv, 'blocked', 'core', 'Mức đỏ: chặn chi')
    if (inv.reason_codes.includes('PAYEE_CHANGE_REQUEST')) notify('verification_needed', [inv.invoice_id], 'Cần xác minh đổi tài khoản', `${vendorOf(inv)?.name ?? 'Người bán'}: có yêu cầu đổi tài khoản nhận tiền. Gọi lại số lưu trong hợp đồng trước khi làm gì.`)
    return
  }
  const ev = evaluate(state, inv, nowIso())
  if (ev.decision !== 'ALLOW') return move(inv, 'pending_approval', 'core', 'Chờ chủ chuỗi duyệt')
  move(inv, 'auto_pay_eligible', 'gate', 'Đủ điều kiện tự chi theo quy tắc chi tiền')
  const approval = newApproval(inv, ev.intent_hash, ev.payee!.vendor_account_id, ev.channel, 'mandate', null, null)
  approval.approver = 'mandate'
  schedule(inv, payOn, 'core')
}

function newApproval(inv: Invoice, intent_hash: string, payee: string, channel: Approval['channel'], method: Approval['method'], verification: Verification | null, jti: string | null, batch: string | null = null): Approval {
  const a: Approval = {
    approval_id: nextId('apr'), invoice_id: inv.invoice_id, purchase_order_id: null, source_invoice_id: null, job_id: inv.job_id, status: 'active',
    intent_hash, amount_vnd: inv.parsed.total_vnd, payee_account_id: payee, channel, method, approver: 'owner',
    mandate_version: mandateOf(state).version, bulk_batch_id: batch, verification, auth_proof_jti: jti, created_at: nowIso(), superseded_reason: null,
  }
  state.approvals.push(a)
  trace({ event: 'approval.created', actor: method === 'mandate' ? 'core' : 'owner', invoice_id: inv.invoice_id, detail: method === 'mandate' ? `Tự duyệt theo quy tắc chi tiền v${a.mandate_version}` : method === 'bulk' ? 'Duyệt hàng loạt' : 'Chủ chuỗi duyệt' })
  return a
}

function schedule(inv: Invoice, date: string, actor: TraceEvent['actor']) {
  inv.scheduled_for = date < state.today ? state.today : date
  if (inv.status !== 'escrow_held') move(inv, 'scheduled', actor, `Hẹn trả ngày ${inv.scheduled_for.slice(8, 10)}/${inv.scheduled_for.slice(5, 7)}`)
}

// ---------- worker (core-worker + Gate execution + rails) ----------
export function tick(): boolean {
  const now = nowMs()
  let changed = false
  for (const job of state.jobs.filter((j) => !j.applied && j.completes_at <= now)) {
    applyJob(job)
    changed = true
  }
  for (const inv of state.invoices.filter((i) => i.status === 'scheduled' && i.scheduled_for && i.scheduled_for <= state.today && !liveIntent(i))) {
    authorize(inv)
    changed = true
  }
  for (const intent of state.intents.filter((i) => i.status === 'authorized' && i.execute_at <= now)) {
    execute(intent)
    changed = true
  }
  for (const inv of state.invoices.filter((i) => i.status === 'escrow_held')) changed = releaseEscrow(inv) || changed
  // Running jobs reveal events over time, so the UI refreshes while any is open.
  if (changed || state.jobs.some((j) => !j.applied)) emit()
  return changed
}

const memoOf = (inv: Invoice) => `${inv.parsed.seller_tax_id} · ${inv.parsed.symbol} · ${inv.parsed.number}`

function authorize(inv: Invoice) {
  const approval = activeApproval(inv)
  const ev = evaluate(state, inv, nowIso(), approval ?? undefined)
  const intent: PaymentIntent = {
    payment_intent_id: nextId('pi'), invoice_id: inv.invoice_id, intent_hash: ev.intent_hash, approval_id: approval?.approval_id ?? '',
    payee_account_id: ev.payee?.vendor_account_id ?? '', channel: ev.channel, amount_vnd: inv.parsed.total_vnd, status: 'created', gate_reasons: ev.reasons,
    rail: { rail_txn_id: null, failure_code: null }, transfer_memo: memoOf(inv), authorized_at: null, settled_at: null, created_at: nowIso(), execute_at: nowMs() + EXECUTE_DELAY_MS,
  }
  state.intents.push(intent)
  if (!approval || ev.decision !== 'ALLOW') {
    intent.status = 'denied'
    trace({ event: 'payment.denied', actor: 'gate', invoice_id: inv.invoice_id, detail: ev.reasons.map((r) => r.detail).join(' ') || 'Thiếu lần duyệt hợp lệ.' })
    supersede(inv, 'Payment Gate từ chối')
    move(inv, ev.reasons.some((r) => r.code === 'BLOCKED_INVOICE') ? 'blocked' : 'pending_approval', 'gate', 'Gate từ chối lệnh chi')
    return
  }
  intent.status = 'authorized'
  intent.authorized_at = nowIso()
  trace({ event: 'payment.authorized', actor: 'gate', invoice_id: inv.invoice_id, detail: `Gate kiểm lại và giữ chỗ ${vnd(intent.amount_vnd)}.` })
  move(inv, 'paying', 'gate', 'Đang chuyển tiền')
}

function execute(intent: PaymentIntent) {
  const inv = invoiceOf(intent.invoice_id)
  const approval = state.approvals.find((a) => a.approval_id === intent.approval_id)!
  intent.status = 'executing'
  // Gate re-checks at execute time: an approval superseded while waiting (cross alert, reinvestigation) stops here.
  const ev = evaluate(state, { ...inv, status: 'scheduled' }, nowIso(), approval)
  if (ev.decision !== 'ALLOW' || ev.intent_hash !== intent.intent_hash) {
    intent.status = 'denied'
    intent.gate_reasons = ev.reasons
    trace({ event: 'payment.denied', actor: 'gate', invoice_id: inv.invoice_id, detail: ev.reasons.map((r) => r.detail).join(' ') })
    supersede(inv, 'Payment Gate từ chối lúc chi')
    move(inv, ev.reasons.some((r) => r.code === 'BLOCKED_INVOICE') ? 'blocked' : 'pending_approval', 'gate', 'Gate từ chối lệnh chi')
    return
  }
  if (state.balance_vnd < intent.amount_vnd) {
    intent.status = 'failed'
    intent.rail.failure_code = 'INSUFFICIENT_FUNDS'
    approval.status = 'superseded'
    approval.superseded_reason = 'Chi thất bại'
    trace({ event: 'payment.failed', actor: 'rail', invoice_id: inv.invoice_id, detail: 'Ví không đủ số dư.' })
    move(inv, 'payment_failed', 'rail', 'Chi thất bại: không đủ số dư')
    move(inv, 'pending_approval', 'core', 'Cần duyệt lại sau khi nạp tiền')
    notify('payment_failed', [inv.invoice_id], 'Chi thất bại', `${vendorOf(inv)?.name}: ví không đủ ${vnd(intent.amount_vnd)}.`)
    return
  }
  state.balance_vnd -= intent.amount_vnd
  intent.status = 'settled'
  intent.settled_at = nowIso()
  intent.rail.rail_txn_id = `MOMO${String(state.seq).padStart(8, '0')}`
  approval.status = 'consumed'
  state.ledger.unshift({
    entry_id: nextId('led'), kind: 'payment', invoice_id: inv.invoice_id, purchase_order_id: inv.purchase_order_id, ref_id: intent.payment_intent_id, amount_vnd: intent.amount_vnd,
    channel: intent.channel, payee_account_id: intent.payee_account_id, rail_txn_id: intent.rail.rail_txn_id, memo: intent.transfer_memo, at: intent.settled_at, balance_after_vnd: state.balance_vnd,
  })
  trace({ event: 'payment.executed', actor: 'rail', invoice_id: inv.invoice_id, detail: `Đã chuyển ${vnd(intent.amount_vnd)}, mã giao dịch ${intent.rail.rail_txn_id}.` })
  move(inv, 'paid', 'core', 'Đã trả')
}

// ---------- merchant endpoints: one invoice ----------
export const approveActionHash = (invoice_id: string, intent_hash: string, job_id: string | null, verification: Pick<Verification, 'result'> | null) =>
  hashOf({ action: 'invoice.approve', invoice_id, intent_hash, job_id, verification: verification?.result ?? null })

export function approvalPreview(invoice_id: string) {
  const inv = invoiceOf(invoice_id)
  const ev = evaluate(state, inv, nowIso())
  const vendor = vendorOf(inv)
  return {
    invoice_id, job_id: inv.job_id, intent_hash: ev.intent_hash, amount_vnd: inv.parsed.total_vnd, channel: ev.channel,
    payee: ev.payee && { vendor_account_id: ev.payee.vendor_account_id, kind: ev.payee.kind, bank_name: ev.payee.bank_name, account_number_masked: mask(ev.payee.account_number ?? ev.payee.merchant_id ?? ''), account_name: ev.payee.account_name },
    gate_decision: ev.decision, gate_reasons: ev.reasons, allowed_methods: ev.allowed_methods, verification_required: ev.verification_required,
    phone_on_file_masked: vendor ? mask(vendor.phone_on_file) : null,
    pay_on: inv.findings.find((f) => f.proposed_pay_on)?.proposed_pay_on ?? state.today,
    action_hash: approveActionHash(invoice_id, ev.intent_hash, inv.job_id, null),
    review_only: mandateOf(state).mode === 'review_only',
  }
}
export type ApprovalPreview = ReturnType<typeof approvalPreview>
const mask = (s: string) => (s.length <= 4 ? s : `${'•'.repeat(Math.min(s.length - 4, 6))}${s.slice(-4)}`)

export function approve(invoice_id: string, body: { intent_hash: string; job_id: string | null; auth_proof?: AuthProof; verification?: Pick<Verification, 'result' | 'note'>; pay_on?: string }) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (mandateOf(state).mode === 'review_only') throw new ApiError(409, 'MANDATE_REVIEW_ONLY', 'Quy tắc chi tiền đang ở chế độ chỉ đối soát')
    if (!['pending_approval', 'escrow_held'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Hóa đơn không ở trạng thái chờ duyệt')
    if (body.job_id !== inv.job_id) throw new ApiError(409, 'INTENT_HASH_MISMATCH', 'Đã có kết quả điều tra mới, xem lại trước khi duyệt')
    const ev = evaluate(state, inv, nowIso())
    if (ev.decision === 'DENY') throw new ApiError(422, 'GATE_DENIED', ev.reasons.map((r) => r.detail).join(' '))
    if (ev.intent_hash !== body.intent_hash) throw new ApiError(409, 'INTENT_HASH_MISMATCH', 'Hóa đơn, người nhận hoặc số tiền đã đổi, xem lại trước khi duyệt')
    if (ev.verification_required && body.verification?.result !== 'confirmed')
      throw new ApiError(400, 'VALIDATION_FAILED', 'Cần gọi số lưu sẵn và được người bán xác nhận trước khi duyệt')
    checkProof(body.auth_proof, approveActionHash(invoice_id, body.intent_hash, body.job_id, body.verification ?? null))
    const verification: Verification | null = body.verification ? { called_phone_on_file: true, result: body.verification.result, note: body.verification.note, at: nowIso() } : null
    const approval = newApproval(inv, ev.intent_hash, ev.payee!.vendor_account_id, ev.channel, 'single', verification, body.auth_proof!.jti)
    if (inv.status === 'escrow_held') return { approval, invoice: inv }
    move(inv, 'approved', 'owner', 'Chủ chuỗi duyệt (đã xác thực)')
    schedule(inv, body.pay_on ?? approvalPreview(invoice_id).pay_on, 'core')
    return { approval, invoice: inv }
  })
}

export function payNow(invoice_id: string) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (!['approved', 'scheduled'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Chỉ trả ngay được khoản đã duyệt')
    schedule(inv, state.today, 'owner')
    return inv
  })
}
export function reschedule(invoice_id: string, date: string) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (!['approved', 'scheduled'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Chỉ đổi lịch được khoản đã duyệt')
    schedule(inv, date, 'owner')
    return inv
  })
}
export function cancelPayment(invoice_id: string) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (!['approved', 'scheduled'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Khoản này đang chuyển hoặc chưa được duyệt')
    supersede(inv, 'Chủ chuỗi hủy lịch trả')
    move(inv, 'pending_approval', 'owner', 'Hủy lịch trả')
    return inv
  })
}
export function reinvestigate(invoice_id: string) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (!['pending_approval', 'blocked', 'approved', 'scheduled', 'payment_failed'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Không điều tra lại được ở trạng thái này')
    supersede(inv, 'Điều tra lại')
    startJob(inv)
    return { job_id: state.jobs[state.jobs.length - 1].job_id }
  })
}

export type RejectReason = 'PRICE_ABOVE_CONTRACT' | 'PACK_SIZE_CHANGED' | 'QUANTITY_ABOVE_NORM' | 'NO_GOODS_RECEIPT' | 'DUPLICATE_INVOICE' | 'OTHER'
const FRAUD_SIGNALS = ['PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION']

export function adjustmentDraft(inv: Invoice, reason: RejectReason): AdjustmentRequest | null {
  if (!['PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM', 'NO_GOODS_RECEIPT'].includes(reason)) return null
  const vendor = vendorOf(inv)
  if (!vendor) return null
  const p = inv.parsed
  const date = `${p.issued_on.slice(8, 10)}/${p.issued_on.slice(5, 7)}/${p.issued_on.slice(0, 4)}`
  const cited: number[] = []
  const rows: string[] = []
  let corrected = 0
  for (const line of p.lines) {
    const item = state.contract.find((c) => c.vendor_id === vendor.vendor_id && (c.sku === line.sku_text || line.name.toLowerCase().includes(c.name.toLowerCase())))
    const pack = packOf(line.unit, line.name)
    const contractAmount = item ? Math.round(line.quantity * pack * perUnit(item.pack_price, item.pack_qty)) : line.amount_vnd
    const rate = parseFloat(line.vat_rate) / 100 || 0
    corrected += Math.round(contractAmount * (1 + rate))
    if (item && contractAmount !== line.amount_vnd) {
      cited.push(line.position)
      rows.push(`- Dòng ${line.position}, ${line.name}: hóa đơn ${vnd(line.unit_price)}/${line.unit?.toLowerCase()} (${vnd(perUnit(line.unit_price, pack))}/${item.base_unit}); hợp đồng ${item.contract_no} là ${vnd(perUnit(item.pack_price, item.pack_qty))}/${item.base_unit}. Thành tiền theo hợp đồng: ${vnd(contractAmount)}.`)
    }
  }
  const body = reason === 'NO_GOODS_RECEIPT'
    ? `Kính gửi ${vendor.name},\n\n${state.tenant.name} chưa nhận được hàng cho hóa đơn ${p.symbol} số ${p.number} ngày ${date} (tổng ${vnd(p.total_vnd)}). Chúng tôi sẽ thanh toán sau khi quán xác nhận nhận đủ hàng.\n\nTrân trọng.`
    : `Kính gửi ${vendor.name},\n\n${state.tenant.name} đã nhận hóa đơn ${p.symbol} số ${p.number} ngày ${date}, tổng ${vnd(p.total_vnd)}. Khi đối chiếu với hợp đồng, chúng tôi thấy:\n${rows.join('\n')}\n\nĐề nghị Quý công ty lập hóa đơn điều chỉnh theo đúng đơn giá hợp đồng, tổng thanh toán ${vnd(corrected)} (đã gồm VAT). Chúng tôi sẽ thanh toán ngay khi nhận hóa đơn điều chỉnh.\n\nTrân trọng.`
  return { invoice_id: inv.invoice_id, to_vendor_id: vendor.vendor_id, subject: `Đề nghị điều chỉnh hóa đơn ${p.symbol} số ${p.number}`, body, cited_lines: cited }
}

export function reject(invoice_id: string, reason_code: RejectReason, note: string | null) {
  return mutate(() => {
    const inv = invoiceOf(invoice_id)
    if (!['pending_approval', 'blocked', 'approved', 'scheduled'].includes(inv.status)) throw new ApiError(409, 'INVALID_STATE', 'Không từ chối được ở trạng thái này')
    supersede(inv, 'Chủ chuỗi từ chối')
    inv.rejected = { reason_code, note, at: nowIso() }
    move(inv, 'rejected', 'owner', 'Từ chối hóa đơn')
    const adjustment = adjustmentDraft(inv, reason_code)
    if (adjustment) state.adjustments.push(adjustment)
    const signals = inv.reason_codes.filter((c) => FRAUD_SIGNALS.includes(c))
    if (signals.length) trace({ event: 'indicator.flagged', actor: 'core', invoice_id, detail: 'Gửi dấu hiệu (đã băm, không kèm tên cửa hàng) cho mạng cảnh báo chéo của MoMo.' })
    return { invoice: inv, adjustment_request: adjustment }
  })
}

// ---------- F12: vendor account change ----------
const verificationHash = (id: string) => {
  const v = state.verifications.find((x) => x.verification_id === id)!
  return hashOf({ action: 'vendor_verification.approve', verification_id: id, target_status: v.target_status, proposed_account: v.proposed_account })
}
export const verificationActionHash = verificationHash

export function recordCallback(verification_id: string, result: Verification['result'], note?: string) {
  return mutate(() => {
    const v = state.verifications.find((x) => x.verification_id === verification_id && x.status === 'pending')
    if (!v) throw new ApiError(409, 'INVALID_STATE', 'Yêu cầu xác minh không còn chờ')
    v.callback = { result, at: nowIso() }
    if (note) v.evidence_note = note
    trace({ event: 'vendor_verification.callback', actor: 'owner', invoice_id: v.origin.ref_id, detail: result === 'confirmed' ? 'Gọi số lưu sẵn: người bán xác nhận.' : result === 'denied_by_vendor' ? 'Gọi số lưu sẵn: người bán nói không hề yêu cầu đổi.' : 'Gọi số lưu sẵn: không liên lạc được.' })
    return v
  })
}

export function approveVerification(verification_id: string, auth_proof?: AuthProof, evidence_note?: string) {
  return mutate(() => {
    const v = state.verifications.find((x) => x.verification_id === verification_id && x.status === 'pending')
    if (!v) throw new ApiError(409, 'INVALID_STATE', 'Yêu cầu xác minh không còn chờ')
    if (evidence_note?.trim()) v.evidence_note = evidence_note.trim()
    if (v.target_status === 'verified' && v.callback?.result !== 'confirmed') throw new ApiError(400, 'VALIDATION_FAILED', 'Cần gọi lại và được người bán xác nhận')
    if (v.target_status === 'escrow_only' && !v.evidence_note) throw new ApiError(400, 'VALIDATION_FAILED', 'Cần ghi chú bằng chứng')
    checkProof(auth_proof, verificationHash(verification_id))
    const vendor = state.vendors.find((x) => x.vendor_id === v.vendor_id)!
    let retired: string | null = null
    if (v.target_status === 'verified') {
      const old = state.accounts.find((a) => a.vendor_id === v.vendor_id && a.kind === 'bank_account' && a.status === 'verified')
      if (old) {
        old.status = 'retired'
        retired = old.vendor_account_id
      }
    }
    const account = { vendor_account_id: nextId('acc'), vendor_id: v.vendor_id, kind: 'bank_account' as const, bank_name: v.proposed_account.bank_name, account_number: v.proposed_account.account_number, merchant_id: null, account_name: v.proposed_account.account_name, status: v.target_status, verified_at: nowIso() }
    state.accounts.push(account)
    v.status = 'approved'
    v.decided_at = nowIso()
    trace({ event: 'vendor_account.changed', actor: 'owner', invoice_id: v.origin.ref_id, detail: `${vendor.name}: thêm tài khoản ${account.bank_name} ${account.account_number} (${v.target_status === 'verified' ? 'đã xác minh' : 'chỉ nhận cọc'})${retired ? ', tài khoản cũ ngừng dùng' : ''}.` })
    if (v.target_status === 'verified')
      for (const inv of state.invoices.filter((i) => i.vendor_id === v.vendor_id && i.status === 'blocked' && i.reason_codes.includes('PAYEE_CHANGE_REQUEST'))) startJob(inv)
    return { verification: v, account }
  })
}
export function rejectVerification(verification_id: string, note?: string) {
  return mutate(() => {
    const v = state.verifications.find((x) => x.verification_id === verification_id && x.status === 'pending')
    if (!v) throw new ApiError(409, 'INVALID_STATE', 'Yêu cầu xác minh không còn chờ')
    v.status = 'rejected'
    v.decided_at = nowIso()
    if (note) v.evidence_note = note
    trace({ event: 'vendor_verification.rejected', actor: 'owner', invoice_id: v.origin.ref_id, detail: 'Không chấp nhận tài khoản mới; tài khoản cũ giữ nguyên.' })
    return v
  })
}

// ---------- F7: escrow ----------
export function escrowPreview(purchase_order_id: string, vendor_account_id: string) {
  const po = state.purchaseOrders.find((p) => p.purchase_order_id === purchase_order_id)
  if (!po) throw new ApiError(404, 'NOT_FOUND', 'Không tìm thấy đơn đặt hàng')
  const acc = state.accounts.find((a) => a.vendor_account_id === vendor_account_id)
  const reasons: { code: string; detail: string }[] = []
  if (!acc || acc.vendor_id !== po.vendor_id || !['verified', 'escrow_only'].includes(acc.status)) reasons.push({ code: 'PAYEE_NOT_VERIFIED', detail: 'Tài khoản nhận cọc phải là tài khoản công ty đã được ghi nhận của người bán.' })
  if (state.escrows.some((e) => e.purchase_order_id === purchase_order_id && ['pending', 'held'].includes(e.status))) reasons.push({ code: 'ALREADY_PAID', detail: 'Đơn đặt này đã có một khoản cọc đang giữ.' })
  if (state.balance_vnd < po.total_vnd) reasons.push({ code: 'LOW_BALANCE', detail: 'Ví không đủ số dư để đặt cọc.' })
  const expires_on = addDays(state.today, 14)
  const intent_hash = escrowHashOf(purchase_order_id, vendor_account_id, po.total_vnd)
  return { purchase_order_id, vendor_account_id, amount_vnd: po.total_vnd, expires_on, intent_hash, action_hash: hashOf({ action: 'escrow.create', intent_hash, expires_on }), gate_decision: reasons.length ? 'DENY' : 'REQUIRE_APPROVAL', gate_reasons: reasons }
}

export function createEscrow(body: { purchase_order_id: string; vendor_account_id: string; source_invoice_id: string | null; auth_proof?: AuthProof }) {
  return mutate(() => {
    const preview = escrowPreview(body.purchase_order_id, body.vendor_account_id)
    if (preview.gate_decision === 'DENY') throw new ApiError(422, 'GATE_DENIED', preview.gate_reasons.map((r) => r.detail).join(' '))
    checkProof(body.auth_proof, preview.action_hash)
    const approval: Approval = {
      approval_id: nextId('apr'), invoice_id: null, purchase_order_id: body.purchase_order_id, source_invoice_id: body.source_invoice_id, job_id: null, status: 'consumed',
      intent_hash: preview.intent_hash, amount_vnd: preview.amount_vnd, payee_account_id: body.vendor_account_id, channel: 'escrow', method: 'single', approver: 'owner',
      mandate_version: mandateOf(state).version, bulk_batch_id: null, verification: null, auth_proof_jti: body.auth_proof!.jti, created_at: nowIso(), superseded_reason: null,
    }
    state.approvals.push(approval)
    state.balance_vnd -= preview.amount_vnd
    const escrow = {
      escrow_id: nextId('esc'), purchase_order_id: body.purchase_order_id, vendor_account_id: body.vendor_account_id, amount_vnd: preview.amount_vnd, status: 'held' as const,
      source_invoice_id: body.source_invoice_id, release_invoice_id: null, goods_receipt_id: null, approval_id: approval.approval_id, rail_ref: `ESC${String(state.seq).padStart(8, '0')}`,
      expires_on: preview.expires_on, created_at: nowIso(), released_at: null,
    }
    state.escrows.push(escrow)
    state.ledger.unshift({ entry_id: nextId('led'), kind: 'escrow_hold', invoice_id: body.source_invoice_id, purchase_order_id: body.purchase_order_id, ref_id: escrow.escrow_id, amount_vnd: escrow.amount_vnd, channel: 'escrow', payee_account_id: body.vendor_account_id, rail_txn_id: escrow.rail_ref, memo: `Cọc đơn đặt hàng ngày ${state.purchaseOrders.find((p) => p.purchase_order_id === body.purchase_order_id)!.created_at.slice(8, 10)}/${state.purchaseOrders.find((p) => p.purchase_order_id === body.purchase_order_id)!.created_at.slice(5, 7)}`, at: nowIso(), balance_after_vnd: state.balance_vnd })
    trace({ event: 'escrow.held', actor: 'gate', invoice_id: body.source_invoice_id, purchase_order_id: body.purchase_order_id, detail: `Giữ cọc ${vnd(escrow.amount_vnd)} tại MoMo, hết hạn ${escrow.expires_on.slice(8, 10)}/${escrow.expires_on.slice(5, 7)}.` })
    if (body.source_invoice_id) move(invoiceOf(body.source_invoice_id), 'escrow_held', 'gate', 'Đã đặt cọc tạm giữ')
    return escrow
  })
}

export function confirmGoodsReceipt(purchase_order_id: string, lines: { sku: string; quantity_received: number }[], confirmed_by: string) {
  return mutate(() => {
    const po = state.purchaseOrders.find((p) => p.purchase_order_id === purchase_order_id && p.status === 'open')
    if (!po) throw new ApiError(409, 'INVALID_STATE', 'Đơn đặt không còn mở')
    const gr = { goods_receipt_id: nextId('gr'), purchase_order_id, store_id: po.store_id, lines, confirmed_by, confirmed_at: nowIso() }
    state.receipts.push(gr)
    po.status = 'received'
    trace({ event: 'goods_receipt.confirmed', actor: 'store_manager', invoice_id: null, purchase_order_id, detail: `${confirmed_by} xác nhận nhận hàng.` })
    for (const inv of state.invoices.filter((i) => i.purchase_order_id === purchase_order_id && i.status === 'pending_approval' && i.reason_codes.includes('NO_GOODS_RECEIPT'))) startJob(inv)
    return gr
  })
}

function releaseEscrow(inv: Invoice): boolean {
  const escrow = heldEscrowOf(state, inv)
  const approval = activeApproval(inv)
  const gr = state.receipts.find((r) => r.purchase_order_id === inv.purchase_order_id)
  if (!escrow || !approval || approval.channel !== 'escrow' || !gr) return false
  const ev = evaluate(state, inv, nowIso(), approval)
  if (ev.decision !== 'ALLOW') return false
  escrow.status = 'released'
  escrow.release_invoice_id = inv.invoice_id
  escrow.goods_receipt_id = gr.goods_receipt_id
  escrow.released_at = nowIso()
  approval.status = 'consumed'
  state.ledger.unshift({ entry_id: nextId('led'), kind: 'escrow_release', invoice_id: inv.invoice_id, purchase_order_id: inv.purchase_order_id, ref_id: escrow.escrow_id, amount_vnd: escrow.amount_vnd, channel: 'escrow', payee_account_id: escrow.vendor_account_id, rail_txn_id: escrow.rail_ref, memo: memoOf(inv), at: nowIso(), balance_after_vnd: state.balance_vnd })
  const po = state.purchaseOrders.find((p) => p.purchase_order_id === inv.purchase_order_id)
  if (po) po.status = 'closed'
  trace({ event: 'escrow.released', actor: 'gate', invoice_id: inv.invoice_id, purchase_order_id: inv.purchase_order_id, detail: `Giải ngân ${vnd(escrow.amount_vnd)} từ cọc cho người bán.` })
  move(inv, 'paid', 'core', 'Đã giải ngân cọc')
  return true
}

// ---------- bulk approval ----------
export function bulkPreview() {
  return mutate(() => {
    const items = state.invoices.filter((i) => i.status === 'pending_approval').map((inv) => {
      const ev = evaluate(state, inv, nowIso())
      const excluded_reason = ev.decision === 'DENY' ? 'GATE_DENIED' : inv.verification_required ? 'VERIFICATION_REQUIRED' : !bulkAllowed(state, inv) ? 'NOT_BULK_APPROVABLE' : null
      return { invoice_id: inv.invoice_id, intent_hash: ev.intent_hash, eligible: !excluded_reason, excluded_reason, amount_vnd: inv.parsed.total_vnd }
    })
    const preview_id = nextId('bpv')
    const eligible = items.filter((i) => i.eligible)
    const p = { preview_id, mandate_version: mandateOf(state).version, action_hash: hashOf({ action: 'approval_batch.create', preview_id, items: eligible.map((i) => [i.invoice_id, i.intent_hash]) }), items, expires_at: nowMs() + 5 * 60_000 }
    state.bulkPreviews.push(p)
    return { ...p, eligible_total_vnd: eligible.reduce((s, i) => s + i.amount_vnd, 0) }
  })
}
export function bulkApprove(preview_id: string, auth_proof?: AuthProof) {
  return mutate(() => {
    const p = state.bulkPreviews.find((x) => x.preview_id === preview_id)
    if (!p || p.expires_at < nowMs()) throw new ApiError(410, 'PREVIEW_EXPIRED', 'Danh sách đã cũ, xem lại')
    if (p.mandate_version !== mandateOf(state).version) throw new ApiError(409, 'MANDATE_CHANGED', 'Quy tắc chi tiền vừa đổi, xem lại danh sách')
    checkProof(auth_proof, p.action_hash)
    const batch_id = nextId('bat')
    const items = p.items.filter((i) => i.eligible).map((item) => {
      const inv = invoiceOf(item.invoice_id)
      const ev = evaluate(state, inv, nowIso())
      if (inv.status !== 'pending_approval' || ev.intent_hash !== item.intent_hash || ev.decision === 'DENY') return { ...item, result: 'excluded' as const, excluded_reason: 'INTENT_HASH_MISMATCH', approval_id: null }
      const a = newApproval(inv, ev.intent_hash, ev.payee!.vendor_account_id, ev.channel, 'bulk', null, auth_proof!.jti, batch_id)
      move(inv, 'approved', 'owner', 'Duyệt hàng loạt')
      schedule(inv, approvalPreview(inv.invoice_id).pay_on, 'core')
      return { ...item, result: 'approved' as const, approval_id: a.approval_id }
    })
    return { batch_id, preview_id, items }
  })
}

// ---------- mandate, QT-03 ----------
export const mandateActionHash = (m: Omit<Mandate, 'version' | 'signed_at'>) => hashOf({ action: 'mandate.create', ...m })
export function updateMandate(next: Omit<Mandate, 'version' | 'signed_at'>, auth_proof?: AuthProof) {
  return mutate(() => {
    if (next.limits.per_invoice_vnd > state.platform.per_invoice_vnd || next.limits.per_day_vnd > state.platform.per_day_vnd)
      throw new ApiError(422, 'MANDATE_ABOVE_PLATFORM_CEILING', `Hạn mức không được vượt trần MoMo: ${vnd(state.platform.per_invoice_vnd)} mỗi hóa đơn, ${vnd(state.platform.per_day_vnd)} mỗi ngày`)
    if (next.limits.per_invoice_vnd > next.limits.per_day_vnd) throw new ApiError(400, 'VALIDATION_FAILED', 'Hạn mức mỗi hóa đơn không được lớn hơn hạn mức ngày')
    if (next.bulk_approvable.some((r) => r.reason_codes.some((c) => floorSeverity('green', [c]) === 'red'))) throw new ApiError(422, 'VALIDATION_FAILED', 'Không được duyệt hàng loạt các lý do mức đỏ')
    checkProof(auth_proof, mandateActionHash(next))
    const m: Mandate = { ...next, version: mandateOf(state).version + 1, signed_at: nowIso() }
    state.mandates.push(m)
    trace({ event: 'mandate.created', actor: 'owner', invoice_id: null, detail: `Quy tắc chi tiền v${m.version}.` })
    return m
  })
}
export const liftActionHash = (vendor_id: string) => hashOf({ action: 'auto_pay_suspension.lift', vendor_id })
export function liftSuspension(vendor_id: string, auth_proof?: AuthProof) {
  return mutate(() => {
    const s = state.suspensions.find((x) => x.vendor_id === vendor_id && !x.lifted_at)
    if (!s) throw new ApiError(409, 'INVALID_STATE', 'Nhà cung cấp không bị tạm dừng')
    checkProof(auth_proof, liftActionHash(vendor_id))
    s.lifted_at = nowIso()
    trace({ event: 'auto_pay.lifted', actor: 'owner', invoice_id: s.source_invoice_id, detail: `Mở lại tự chi cho ${state.vendors.find((v) => v.vendor_id === vendor_id)?.name}.` })
    return s
  })
}

export function markNotificationsRead() {
  mutate(() => state.notifications.forEach((n) => (n.read_at ??= nowIso())))
}

// ---------- session: stand-in for POST /sim/identity/merchant-tokens + POST /m/auth/session ----------
const SESSION_TTL_MS = 12 * 60 * 60 * 1000
export type Session = { session_jwt: string; expires_at: number; user: User }

export function createSession(user_id: string): Session {
  const user = state.users.find((u) => u.user_id === user_id)
  if (!user) throw new ApiError(401, 'UNAUTHENTICATED', 'Không tìm thấy người dùng')
  // shortcut: an opaque sandbox token, not a signed JWT; real core verifies momo_token against JWKS.
  return { session_jwt: `sbx.${user_id}.${hashOf({ user_id, at: nowMs() }).slice(0, 16)}`, expires_at: nowMs() + SESSION_TTL_MS, user: structuredClone(user) }
}

// Simulated MoMo ID sign-in: same error for an unknown phone and a wrong password.
export function signInWithPassword(phone: string, password: string): Session {
  const login = state.logins.find((l) => l.phone === phone.replace(/\s/g, '') && l.password === password)
  if (!login) throw new ApiError(401, 'UNAUTHENTICATED', 'Sai số điện thoại hoặc mật khẩu')
  return createSession(login.user_id)
}

// ---------- expense records (QT-05): recorded only, never paid ----------
export type ExpenseInput = Pick<ExpenseRecord, 'store_id' | 'amount_vnd' | 'payee_name' | 'reason' | 'spent_on'>

export function recordExpense(input: ExpenseInput, recorded_by: string): ExpenseRecord {
  const field =
    !Number.isInteger(input.amount_vnd) || input.amount_vnd <= 0 ? 'amount_vnd'
    : !input.payee_name.trim() ? 'payee_name'
    : !input.reason.trim() ? 'reason'
    : !/^\d{4}-\d{2}-\d{2}$/.test(input.spent_on) || input.spent_on > state.today ? 'spent_on'
    : input.store_id && !state.stores.some((x) => x.store_id === input.store_id) ? 'store_id'
    : null
  if (field) throw new ApiError(400, 'VALIDATION_FAILED', field)
  return mutate(() => {
    const record = { expense_id: nextId('exp'), ...input, payee_name: input.payee_name.trim(), reason: input.reason.trim(), recorded_by, created_at: nowIso() }
    state.expenses.unshift(record)
    return record
  })
}

// ---------- sim-world scenario controls ----------
export function publishCrossAlert(vendor_id: string) {
  return mutate(() => {
    const vendor = state.vendors.find((v) => v.vendor_id === vendor_id)!
    const alert = { cross_alert_id: nextId('xal'), indicator: { kind: 'phone' as const, value: vendor.phone_on_file }, reason_codes: ['PAYEE_CHANGE_REQUEST'], published_at: nowIso() }
    state.crossAlerts.push(alert)
    const hit: Finding = {
      bot_id: 'system', severity: 'yellow', reason_codes: ['CROSS_ALERT_HIT'],
      evidence: [{ kind: 'tool_call', where: `Cảnh báo chéo của MoMo, ${alert.published_at.slice(8, 10)}/${alert.published_at.slice(5, 7)} ${alert.published_at.slice(11, 16)}`, text: 'Số điện thoại của người bán này vừa bị một cửa hàng khác trên MoMo báo liên quan lừa đảo đổi tài khoản. Cần gọi lại số lưu sẵn để xác minh trước khi trả.' }],
    }
    const affected = state.invoices.filter((i) => i.vendor_id === vendor_id && !['paid', 'rejected', 'investigating', 'new', 'paying'].includes(i.status))
    for (const inv of affected) {
      inv.findings = [hit, ...inv.findings.filter((f) => !f.reason_codes.includes('CROSS_ALERT_HIT'))]
      inv.reason_codes = [...new Set([...inv.reason_codes, 'CROSS_ALERT_HIT'])]
      inv.severity = maxSeverity([inv.severity ?? 'green', floorSeverity('green', inv.reason_codes)])
      inv.verification_required = true
      inv.brief = [...inv.brief.slice(0, -1), 'Cảnh báo chéo của MoMo khớp người bán này: gọi số lưu trong hợp đồng để xác minh rồi mới duyệt.']
      trace({ event: 'cross_alert.published', actor: 'momo', invoice_id: inv.invoice_id, detail: 'Khớp cảnh báo chéo: thêm kết luận hệ thống, cần xác minh trước khi trả.' })
      if (['approved', 'scheduled', 'auto_pay_eligible'].includes(inv.status)) {
        supersede(inv, 'Khớp cảnh báo chéo')
        move(inv, 'pending_approval', 'core', 'Kéo về chờ duyệt do cảnh báo chéo')
      }
      suspendIfNeeded(inv)
    }
    if (affected.length) notify('cross_alert_affected', affected.map((i) => i.invoice_id), 'Cảnh báo chéo từ MoMo', `${vendor.name}: số điện thoại vừa bị cửa hàng khác báo lừa đảo. ${affected.length} hóa đơn đã được kéo về chờ duyệt và cần gọi xác minh.`)
    return { alert, affected: affected.map((i) => i.invoice_id) }
  })
}

export function advanceDay() {
  return mutate(() => {
    const summary = dailySummary(state.today)
    state.today = addDays(state.today, 1)
    dayStartMs = nowMs()
    notify('daily_summary', [], `Tóm tắt ngày ${summary.date.slice(8, 10)}/${summary.date.slice(5, 7)}`, `Tự chi ${summary.auto_paid.count} khoản (${vnd(summary.auto_paid.total_vnd)}), bạn duyệt ${summary.single_approved.count + summary.bulk_approved.count} khoản, còn ${summary.pending.count} khoản chờ duyệt và ${summary.blocked_count} khoản bị chặn.`)
    for (const e of state.escrows.filter((x) => x.status === 'held' && x.expires_on < state.today)) {
      e.status = 'refunded'
      state.balance_vnd += e.amount_vnd
      state.ledger.unshift({ entry_id: nextId('led'), kind: 'escrow_refund', invoice_id: e.source_invoice_id, purchase_order_id: e.purchase_order_id, ref_id: e.escrow_id, amount_vnd: e.amount_vnd, channel: 'escrow', payee_account_id: e.vendor_account_id, rail_txn_id: e.rail_ref, memo: 'Hoàn cọc quá hạn', at: nowIso(), balance_after_vnd: state.balance_vnd })
      if (e.source_invoice_id) move(invoiceOf(e.source_invoice_id), 'rejected', 'gate', 'Cọc quá hạn, hoàn tiền')
    }
    trace({ event: 'day.advanced', actor: 'core', invoice_id: null, detail: `Sang ngày ${state.today.slice(8, 10)}/${state.today.slice(5, 7)}.` })
  })
}

// Seeding helpers: run a step as if it happened at `time` today, and settle a due payment without waiting.
export function seedAt<T>(time: string, fn: () => T): T {
  const [h, m] = time.split(':').map(Number)
  const real = clockMs
  const at = dayStartMs + (h * 60 + m - DAY_START_MIN) * 60000
  clockMs = () => at
  try {
    return fn()
  } finally {
    clockMs = real
  }
}
export function settleDueNow() {
  for (const inv of state.invoices.filter((i) => i.status === 'scheduled' && i.scheduled_for! <= state.today && !liveIntent(i))) authorize(inv)
  for (const intent of state.intents.filter((i) => i.status === 'authorized')) execute(intent)
}
export function setState(next: SandboxState) {
  state = next
}

export function resetDemo() {
  dayStartMs = nowMs()
  state = seedFn()
  emit()
}

// ---------- read models ----------
// Numbers behind /m/reports spending_by_vendor and price_changes, computed by code over [from, to] (LocalDate).
export function spendingReport(from: string, to: string) {
  const inRange = (iso: string) => iso.slice(0, 10) >= from && iso.slice(0, 10) <= to
  const paid = state.ledger.filter((e) => (e.kind === 'payment' || e.kind === 'escrow_release') && inRange(e.at))
  const vendorOf = (account: string) => state.accounts.find((a) => a.vendor_account_id === account)!.vendor_id
  const sum = (xs: { amount_vnd: number }[]) => xs.reduce((n, x) => n + x.amount_vnd, 0)
  const by_vendor = [...new Set(paid.map((e) => vendorOf(e.payee_account_id)))]
    .map((vendor_id) => ({ vendor_id, amount_vnd: sum(paid.filter((e) => vendorOf(e.payee_account_id) === vendor_id)) }))
    .sort((a, b) => b.amount_vnd - a.amount_vnd)
  const days: string[] = []
  for (let d = new Date(`${from}T00:00:00Z`); d.toISOString().slice(0, 10) <= to; d.setUTCDate(d.getUTCDate() + 1)) days.push(d.toISOString().slice(0, 10))
  const received = state.invoices.filter((i) => inRange(i.document.received_at))
  const stopped = received.filter((i) => i.status === 'blocked' || i.status === 'rejected')
  return {
    paid_vnd: sum(paid),
    payment_count: paid.length,
    by_vendor,
    by_day: days.map((date) => ({ date, amount_vnd: sum(paid.filter((e) => e.at.startsWith(date))) })),
    escrow_held_vnd: sum(state.escrows.filter((e) => e.status === 'held')),
    pending_vnd: sum(received.filter((i) => i.status === 'pending_approval').map((i) => ({ amount_vnd: i.parsed.total_vnd }))),
    stopped: { count: stopped.length, amount_vnd: sum(stopped.map((i) => ({ amount_vnd: i.parsed.total_vnd }))) },
    price_changes: received.filter((i) => (latestJobOf(i.invoice_id)?.result.reason_codes ?? []).some((c) => c === 'PRICE_ABOVE_CONTRACT' || c === 'PACK_SIZE_CHANGED')).map((i) => i.invoice_id),
    expenses_vnd: sum(state.expenses.filter((e) => e.spent_on >= from && e.spent_on <= to)),
  }
}

export function dailySummary(date = state.today) {
  const approvalsOf = (method: Approval['method']) => new Set(state.approvals.filter((a) => a.method === method).map((a) => a.approval_id))
  const settled = state.intents.filter((i) => i.status === 'settled' && i.settled_at?.startsWith(date))
  const sum = (list: { amount_vnd: number }[]) => ({ count: list.length, total_vnd: list.reduce((s, x) => s + x.amount_vnd, 0) })
  const mandate = approvalsOf('mandate')
  const created = (m: Approval['method']) => state.approvals.filter((a) => a.method === m && a.created_at.startsWith(date))
  const pending = state.invoices.filter((i) => i.status === 'pending_approval')
  return {
    date,
    auto_paid: sum(settled.filter((i) => mandate.has(i.approval_id))),
    paid_by_owner: sum(settled.filter((i) => !mandate.has(i.approval_id))),
    bulk_approved: sum(created('bulk')),
    single_approved: sum(created('single')),
    pending: sum(pending.map((i) => ({ amount_vnd: i.parsed.total_vnd }))),
    blocked_count: state.invoices.filter((i) => i.status === 'blocked').length,
    failed_payments: state.intents.filter((i) => i.status === 'failed' && i.created_at.startsWith(date)).map((i) => i.invoice_id),
    scheduled: state.invoices.filter((i) => i.status === 'scheduled').map((i) => ({ invoice_id: i.invoice_id, scheduled_for: i.scheduled_for!, amount_vnd: i.parsed.total_vnd })),
    balance_vnd: state.balance_vnd,
    auto_paid_today_vnd: autoPaidToday(state),
  }
}
export type DailySummary = ReturnType<typeof dailySummary>

export const jobOf = (job_id: string) => state.jobs.find((j) => j.job_id === job_id) ?? null
export const latestJobOf = (invoice_id: string) => [...state.jobs].reverse().find((j) => j.invoice_id === invoice_id) ?? null
export const visibleEvents = (job_id: string) => (jobOf(job_id)?.events ?? []).filter((e) => e.at_ms <= nowMs())
export const traceOf = (invoice_id: string) => {
  const inv = invoiceOf(invoice_id)
  return state.trace.filter((t) => t.invoice_id === invoice_id || (inv.purchase_order_id && t.purchase_order_id === inv.purchase_order_id))
}
export const intentOf = (invoice_id: string) => [...state.intents].reverse().find((i) => i.invoice_id === invoice_id) ?? null
export const channelFor = (inv: Invoice) => channelOf(state, inv)
export const botName = (id: Finding['bot_id']) => (id === 'system' ? 'Kiểm tra tự động' : BOTS[id].name)
