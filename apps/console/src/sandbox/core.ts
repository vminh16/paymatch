import type {
  Alert, BotId, CaseAction, Incident, IncidentEvent, IncidentImpact, IncidentKind, IncidentSeverity, Postmortem, CaseActionPayload, CaseActionType, CrossAlert, EvidenceChain, EvidenceKey, KillSwitch, KillSwitchReleaseRequest, KillSwitchScope,
  ModelConfig, Staff, StaffRole, StaffSession, ToolGrant,
} from './model'
import type { ConsoleState } from './state'

// In-browser stand-in for console-api (docs/05-api/console-api.md): same roles, maker-checker and ticket rules,
// so the UI is built against the real constraints. Every function takes the acting staff member.

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail?: string
  constructor(status: number, code: string, message: string, detail?: string) {
    super(message)
    this.status = status
    this.code = code
    this.detail = detail
  }
}

const RA: StaffRole = 'risk_analyst'
const RL: StaffRole = 'risk_lead'
const CS: StaffRole = 'support_agent'
const PA: StaffRole = 'platform_admin'
const ANY: StaffRole[] = [RA, RL, CS, PA]
const SESSION_TTL_MS = 8 * 3600_000
// v1 checks only the ticket's shape (no CS system link yet); the shape is CS-<yyyymmdd>-<4 digits>.
export const TICKET_FORMAT = /^CS-\d{8}-\d{4}$/

let state: ConsoleState
const listeners = new Set<() => void>()
let seq = 0

export function initConsole(seed: () => ConsoleState) {
  state = seed()
  seq = 0
  startedAt = Date.now()
  emit()
}
export const getState = () => state
export function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}
function emit() {
  listeners.forEach((fn) => fn())
}

const nextId = (prefix: string) => `${prefix}_n${++seq}`
// The demo day starts at 10:00 (after the seeded events) and then runs in real time, so timelines stay in order (sandbox-demo.md D-CLOCK).
const DAY_START_S = 10 * 3600
let startedAt = Date.now()
export function nowIso(): string {
  const secs = DAY_START_S + Math.floor((Date.now() - startedAt) / 1000)
  const hh = String(Math.min(23, Math.floor(secs / 3600))).padStart(2, '0')
  const mm = String(Math.floor(secs / 60) % 60).padStart(2, '0')
  const ss = String(secs % 60).padStart(2, '0')
  return `${state.today}T${hh}:${mm}:${ss}+07:00`
}

function allow(actor: Staff, roles: StaffRole[]) {
  if (!actor.roles.some((r) => roles.includes(r))) throw new ApiError(403, 'ROLE_NOT_ALLOWED', 'Vai của bạn không làm được việc này')
}
export const can = (actor: Staff, roles: StaffRole[]) => actor.roles.some((r) => roles.includes(r))

function find<T>(list: T[], pred: (x: T) => boolean, what: string): T {
  const hit = list.find(pred)
  if (!hit) throw new ApiError(404, 'NOT_FOUND', `Không tìm thấy ${what}`)
  return hit
}
function requireNote(text: string, field: string) {
  if (!text.trim()) throw new ApiError(422, 'VALIDATION_FAILED', 'Cần ghi lý do', field)
}
function checker(actor: Staff, maker: string) {
  allow(actor, [RL])
  if (actor.staff_id === maker) throw new ApiError(409, 'MAKER_CHECKER_VIOLATION', 'Người duyệt phải khác người đề xuất')
}

// ---------- session (sim /identity/staff-tokens → /console/auth/session) ----------
export function createStaffSession(staff_id: string): StaffSession {
  const staff = find(state.staff, (s) => s.staff_id === staff_id, 'nhân viên')
  // shortcut: opaque sandbox token, not a signed JWT; real console-api verifies the SSO token.
  return { staff_jwt: `sbx.${staff_id}.${Date.now().toString(36)}`, expires_at: Date.now() + SESSION_TTL_MS, staff: structuredClone(staff) }
}

// ---------- alerts and cases ----------
export const ALERT_ROLES = [RA, RL]

export function assignAlert(actor: Staff, alert_id: string, assignee_staff_id: string) {
  allow(actor, ALERT_ROLES)
  const alert = find(state.alerts, (a) => a.alert_id === alert_id, 'cảnh báo')
  find(state.staff, (s) => s.staff_id === assignee_staff_id && can(s, ALERT_ROLES), 'người nhận')
  if (alert.status === 'dismissed') throw new ApiError(409, 'INVALID_STATE', 'Cảnh báo đã đóng', alert.status)
  alert.assignee = assignee_staff_id
  if (alert.status === 'open') alert.status = 'assigned'
  emit()
}

export function dismissAlert(actor: Staff, alert_id: string, note: string) {
  allow(actor, ALERT_ROLES)
  requireNote(note, 'note')
  const alert = find(state.alerts, (a) => a.alert_id === alert_id, 'cảnh báo')
  if (alert.status === 'dismissed' || alert.status === 'escalated') throw new ApiError(409, 'INVALID_STATE', 'Cảnh báo không bỏ qua được ở trạng thái này', alert.status)
  alert.status = 'dismissed'
  emit()
}

export function openCase(actor: Staff, alert_ids: string[], summary: string) {
  allow(actor, ALERT_ROLES)
  requireNote(summary, 'summary')
  const alerts = alert_ids.map((id) => find(state.alerts, (a) => a.alert_id === id, 'cảnh báo'))
  const c = { case_id: nextId('case'), alert_ids, status: 'open' as const, summary, created_by: actor.staff_id, created_at: nowIso() }
  state.cases.unshift(c)
  // Only live alerts move to the case; a dismissed alert linked for context keeps its status.
  alerts.filter((a) => a.status === 'open' || a.status === 'assigned').forEach((a) => (a.status = 'escalated'))
  emit()
  return c
}

export function addCaseAction(actor: Staff, case_id: string, type: CaseActionType, payload: CaseActionPayload): CaseAction {
  allow(actor, ALERT_ROLES)
  const c = find(state.cases, (x) => x.case_id === case_id, 'case')
  if (c.status === 'closed') throw new ApiError(409, 'INVALID_STATE', 'Case đã đóng', c.status)
  if (type === 'note') requireNote((payload as { text: string }).text, 'text')
  if (type === 'propose_hard_block') {
    const { indicator_ids } = payload as { indicator_ids: string[] }
    // Hard blocks only follow an official list (D6): stand-in for GET /sim/simo/indicators:check.
    if (!indicator_ids.length || indicator_ids.some((id) => !state.official_list[id])) throw new ApiError(422, 'VALIDATION_FAILED', 'Dấu hiệu không có trong danh sách chính thức', 'NOT_ON_OFFICIAL_LIST')
  }
  if (type === 'propose_cross_alert_withdrawal') {
    const x = find(state.cross_alerts, (a) => a.cross_alert_id === (payload as { cross_alert_id: string }).cross_alert_id, 'cảnh báo chéo')
    if (x.status !== 'published') throw new ApiError(409, 'INVALID_STATE', 'Cảnh báo chéo đã gỡ', x.status)
  }
  const now = nowIso()
  const action: CaseAction = { action_id: nextId('cac'), case_id, type, payload, maker: actor.staff_id, checker: null, status: type === 'note' ? 'applied' : 'proposed', created_at: now, decided_at: type === 'note' ? now : null }
  state.case_actions.push(action)
  emit()
  return action
}

export function approveCaseAction(actor: Staff, action_id: string) {
  const a = find(state.case_actions, (x) => x.action_id === action_id, 'đề xuất')
  checker(actor, a.maker)
  if (a.status !== 'proposed') throw new ApiError(409, 'INVALID_STATE', 'Đề xuất đã được xử lý', a.status)
  const now = nowIso()
  if (a.type === 'propose_hard_block') {
    const p = a.payload as { indicator_ids: string[]; list_ref: string }
    state.hard_blocks.push({ hard_block_id: nextId('hbk'), indicator_ids: p.indicator_ids, list_ref: p.list_ref, case_action_id: a.action_id, applied_at: now })
  }
  if (a.type === 'propose_cross_alert_withdrawal') {
    const x = find(state.cross_alerts, (c) => c.cross_alert_id === (a.payload as { cross_alert_id: string }).cross_alert_id, 'cảnh báo chéo')
    x.status = 'withdrawn'
    x.withdrawn_at = now
  }
  Object.assign(a, { checker: actor.staff_id, status: 'applied', decided_at: now })
  emit()
}

export function rejectCaseAction(actor: Staff, action_id: string, note: string) {
  const a = find(state.case_actions, (x) => x.action_id === action_id, 'đề xuất')
  checker(actor, a.maker)
  requireNote(note, 'note')
  if (a.status !== 'proposed') throw new ApiError(409, 'INVALID_STATE', 'Đề xuất đã được xử lý', a.status)
  Object.assign(a, { checker: actor.staff_id, status: 'rejected', decided_at: nowIso() })
  state.case_actions.push({ action_id: nextId('cac'), case_id: a.case_id, type: 'note', payload: { text: `Từ chối đề xuất: ${note}` }, maker: actor.staff_id, checker: null, status: 'applied', created_at: nowIso(), decided_at: nowIso() })
  emit()
}

export function closeCase(actor: Staff, case_id: string, note: string) {
  allow(actor, ALERT_ROLES)
  requireNote(note, 'note')
  const c = find(state.cases, (x) => x.case_id === case_id, 'case')
  if (state.case_actions.some((a) => a.case_id === case_id && a.status === 'proposed')) throw new ApiError(409, 'INVALID_STATE', 'Còn đề xuất chờ duyệt', 'proposed_actions')
  c.status = 'closed'
  state.case_actions.push({ action_id: nextId('cac'), case_id, type: 'note', payload: { text: `Đóng case: ${note}` }, maker: actor.staff_id, checker: null, status: 'applied', created_at: nowIso(), decided_at: nowIso() })
  emit()
}

// ---------- cross-alerts (F3): one analyst publishes; withdrawal goes through a case action + checker ----------
export function publishCrossAlert(actor: Staff, alert_id: string, indicator_ids: string[], reason_codes: string[], note: string): CrossAlert {
  allow(actor, ALERT_ROLES)
  requireNote(note, 'note')
  const alert = find(state.alerts, (a) => a.alert_id === alert_id, 'cảnh báo')
  if (!indicator_ids.length || indicator_ids.some((id) => !alert.indicator_ids.includes(id))) throw new ApiError(422, 'VALIDATION_FAILED', 'Chọn ít nhất một dấu hiệu của cảnh báo', 'indicator_ids')
  // shortcut: affected count = other tenants that saw the alert; core-worker counts real unpaid invoices.
  const affected = (state.occurrences[alert_id] ?? []).length
  const x: CrossAlert = { cross_alert_id: nextId('xal'), indicator_ids, reason_codes, published_by: actor.staff_id, status: 'published', affected_invoice_count: affected, published_at: nowIso(), withdrawn_at: null }
  state.cross_alerts.unshift(x)
  if (alert.status !== 'dismissed') alert.status = 'escalated'
  emit()
  return x
}

// ---------- kill switch (F4): one person engages, a second risk lead must approve the release ----------
export function engageKillSwitch(actor: Staff, scope: KillSwitchScope, target_id: string | null, reason: string, incident_id: string | null = null): KillSwitch {
  allow(actor, ALERT_ROLES)
  requireNote(reason, 'reason')
  const inc = incident_id ? liveIncident(incident_id) : null
  if (scope === 'auto_pay_global' ? target_id !== null : !targetExists(scope, target_id)) throw new ApiError(422, 'VALIDATION_FAILED', 'Đối tượng không hợp lệ', 'target_id')
  if (state.kill_switches.some((k) => k.status === 'engaged' && k.scope === scope && k.target_id === target_id)) throw new ApiError(409, 'INVALID_STATE', 'Đối tượng này đã bị ngắt', 'engaged')
  const k: KillSwitch = { kill_switch_id: nextId('ksw'), scope, target_id, reason, engaged_by: actor.staff_id, engaged_at: nowIso(), status: 'engaged', released_at: null, incident_id }
  state.kill_switches.unshift(k)
  if (inc) log(inc, actor, 'kill_switch', reason, k.kill_switch_id)
  emit()
  return k
}

function targetExists(scope: KillSwitchScope, id: string | null): boolean {
  if (!id) return false
  if (scope === 'indicator') return state.indicators.some((x) => x.indicator_id === id)
  if (scope === 'tenant') return state.tenants.some((x) => x.tenant_id === id)
  if (scope === 'bot') return state.bots.some((x) => x.bot_id === id)
  return state.tools.some((x) => x.tool_id === id)
}

export function requestRelease(actor: Staff, kill_switch_id: string, reason: string): KillSwitchReleaseRequest {
  allow(actor, ALERT_ROLES)
  requireNote(reason, 'reason')
  const k = find(state.kill_switches, (x) => x.kill_switch_id === kill_switch_id, 'kill switch')
  if (k.status !== 'engaged') throw new ApiError(409, 'INVALID_STATE', 'Kill switch đã gỡ', k.status)
  if (state.release_requests.some((r) => r.kill_switch_id === kill_switch_id && r.status === 'proposed')) throw new ApiError(409, 'INVALID_STATE', 'Đã có yêu cầu gỡ đang chờ', 'proposed')
  const r: KillSwitchReleaseRequest = { request_id: nextId('krr'), kill_switch_id, reason, maker: actor.staff_id, checker: null, status: 'proposed', created_at: nowIso(), decided_at: null }
  state.release_requests.push(r)
  emit()
  return r
}

export function approveRelease(actor: Staff, request_id: string) {
  const r = find(state.release_requests, (x) => x.request_id === request_id, 'yêu cầu gỡ')
  checker(actor, r.maker)
  if (r.status !== 'proposed') throw new ApiError(409, 'INVALID_STATE', 'Yêu cầu đã được xử lý', r.status)
  const k = find(state.kill_switches, (x) => x.kill_switch_id === r.kill_switch_id, 'kill switch')
  const now = nowIso()
  Object.assign(r, { checker: actor.staff_id, status: 'approved', decided_at: now })
  Object.assign(k, { status: 'released', released_at: now })
  emit()
}

export function rejectRelease(actor: Staff, request_id: string, note: string) {
  const r = find(state.release_requests, (x) => x.request_id === request_id, 'yêu cầu gỡ')
  checker(actor, r.maker)
  requireNote(note, 'note')
  if (r.status !== 'proposed') throw new ApiError(409, 'INVALID_STATE', 'Yêu cầu đã được xử lý', r.status)
  Object.assign(r, { checker: actor.staff_id, status: 'rejected', decided_at: nowIso() })
  emit()
}

// ---------- evidence for support (F6): ticket required, every call logged, PII masked ----------
export const EVIDENCE_ROLES = [CS, RL]

export function lookupEvidence(actor: Staff, ticket_id: string, key: EvidenceKey): EvidenceChain {
  const resource = `evidence?${Object.entries(key).map(([k, v]) => `${k}=${v}`).join('&')}`
  return logged(actor, ticket_id, resource, () => {
    const [field, value] = Object.entries(key)[0]
    const hit = state.evidence.find((e) =>
      field === 'invoice_ref' ? `${e.invoice.seller_tax_id}:${e.invoice.symbol}:${e.invoice.number}` === value.trim() : e.payment_intent?.[field as 'payment_intent_id' | 'rail_txn_id'] === value.trim(),
    )
    if (!hit) throw new ApiError(404, 'NOT_FOUND', 'Không tìm thấy giao dịch hoặc hóa đơn')
    return { ...structuredClone(hit), ticket_id }
  })
}

function logged<T>(actor: Staff, ticket_id: string, resource: string, run: () => T): T {
  const entry = { at: nowIso(), staff_id: actor.staff_id, ticket_id, resource, outcome: 'ok' as 'ok' | 'not_found' | 'denied' }
  try {
    if (!TICKET_FORMAT.test(ticket_id.trim())) throw new ApiError(403, 'TICKET_REQUIRED', 'Cần mã ticket CSKH hợp lệ (CS-yyyymmdd-nnnn)')
    allow(actor, EVIDENCE_ROLES)
    return run()
  } catch (e) {
    entry.outcome = e instanceof ApiError && e.status === 404 ? 'not_found' : 'denied'
    throw e
  } finally {
    // Logged even on failure (console-api.md §5).
    state.access_log.unshift(entry)
    emit()
  }
}

export function readAccessLog(actor: Staff) {
  allow(actor, [RL, PA])
  return state.access_log
}

export function readTrace(actor: Staff, job_id: string) {
  allow(actor, [PA, RL])
  return find(Object.entries(state.traces), ([id]) => id === job_id, 'trace')[1]
}

// ---------- platform ----------
export function grantTool(actor: Staff, tenant_id: string, tool_id: string): ToolGrant {
  allow(actor, [PA])
  find(state.tenants, (t) => t.tenant_id === tenant_id, 'cửa hàng')
  find(state.tools, (t) => t.tool_id === tool_id, 'tool')
  const existing = state.grants.find((g) => g.tenant_id === tenant_id && g.tool_id === tool_id)
  if (existing?.status === 'active') throw new ApiError(409, 'INVALID_STATE', 'Tool đã được cấp', 'active')
  const g: ToolGrant = { grant_id: nextId('grt'), tenant_id, tool_id, status: 'active', granted_at: nowIso(), revoked_at: null, reason: null }
  state.grants = [...state.grants.filter((x) => x !== existing), g]
  emit()
  return g
}

export function revokeGrant(actor: Staff, grant_id: string, reason: string) {
  allow(actor, [PA])
  requireNote(reason, 'reason')
  const g = find(state.grants, (x) => x.grant_id === grant_id, 'quyền dùng tool')
  if (g.status === 'revoked') throw new ApiError(409, 'INVALID_STATE', 'Đã thu hồi', g.status)
  Object.assign(g, { status: 'revoked', revoked_at: nowIso(), reason })
  emit()
}

export function patchModelConfig(actor: Staff, purpose: ModelConfig['purpose'], patch: Partial<Omit<ModelConfig, 'purpose' | 'etag'>>, if_match: string, incident_id: string | null = null) {
  allow(actor, [PA])
  const inc = incident_id ? liveIncident(incident_id) : null
  const m = find(state.model_configs, (x) => x.purpose === purpose, 'cấu hình mô hình')
  if (m.etag !== if_match) throw new ApiError(412, 'PRECONDITION_FAILED', 'Cấu hình vừa được người khác sửa, tải lại rồi thử lại')
  if (patch.max_tokens !== undefined && !(Number.isInteger(patch.max_tokens) && patch.max_tokens > 0)) throw new ApiError(422, 'VALIDATION_FAILED', 'Số token phải là số nguyên dương', 'max_tokens')
  if (patch.timeout_s !== undefined && !(Number.isInteger(patch.timeout_s) && patch.timeout_s > 0)) throw new ApiError(422, 'VALIDATION_FAILED', 'Thời gian chờ phải là số nguyên dương', 'timeout_s')
  Object.assign(m, patch, { etag: `W/"mc-${purpose}-${nextId('v')}"` })
  if (inc) log(inc, actor, 'model_switch', `Mô hình ${purpose}: ${m.primary_model}`, purpose)
  emit()
}

// ---------- agent incidents (console-api.md §7): contain → measure → fix → recheck → postmortem ----------
export const INCIDENT_ROLES = [RA, RL, PA]
const SEV_RANK: Record<IncidentSeverity, number> = { sev1: 3, sev2: 2, sev3: 1 }

function liveIncident(id: string): Incident {
  const inc = find(state.incidents, (x) => x.incident_id === id, 'sự cố')
  if (inc.status === 'closed') throw new ApiError(409, 'INVALID_STATE', 'Sự cố đã đóng', inc.status)
  return inc
}
function log(inc: Incident, actor: Staff, kind: IncidentEvent['kind'], text: string, ref: string | null = null) {
  inc.timeline.push({ at: nowIso(), staff_id: actor.staff_id, kind, text, ref })
}
function commanderOnly(actor: Staff, inc: Incident) {
  if (inc.commander !== actor.staff_id) throw new ApiError(403, 'ROLE_NOT_ALLOWED', 'Chỉ người chỉ huy sự cố làm được bước này')
}

export function botErrors(actor: Staff) {
  allow(actor, INCIDENT_ROLES)
  return state.bot_errors
}

export function openIncident(actor: Staff, input: { kind: IncidentKind; severity: IncidentSeverity; title: string; bot_ids: BotId[]; tool_ids: string[]; window_from: string }): Incident {
  allow(actor, INCIDENT_ROLES)
  requireNote(input.title, 'title')
  const floor = state.incident_kinds[input.kind].floor
  // Severity is never below the kind's floor: when unsure, the higher level wins.
  if (SEV_RANK[input.severity] < SEV_RANK[floor]) throw new ApiError(422, 'VALIDATION_FAILED', `Loại sự cố này tối thiểu ${floor}`, 'SEVERITY_BELOW_FLOOR')
  input.bot_ids.forEach((b) => find(state.bots, (x) => x.bot_id === b, 'bot'))
  input.tool_ids.forEach((t) => find(state.tools, (x) => x.tool_id === t, 'tool'))
  const now = nowIso()
  const inc: Incident = { incident_id: nextId('inc'), ...input, status: 'investigating', commander: actor.staff_id, window_to: null, opened_at: now, closed_by: null, rechecked_at: null, timeline: [], postmortem: null }
  log(inc, actor, 'opened', `Mở sự cố ${input.severity}`)
  state.incidents.unshift(inc)
  emit()
  return inc
}

export function addIncidentNote(actor: Staff, id: string, text: string) {
  allow(actor, INCIDENT_ROLES)
  requireNote(text, 'text')
  log(liveIncident(id), actor, 'note', text)
  emit()
}

// Counted from the read model; the console never sees which invoices.
export function incidentImpact(id: string): IncidentImpact {
  const inc = find(state.incidents, (x) => x.incident_id === id, 'sự cố')
  const to = inc.window_to ?? nowIso()
  const jobs = state.recent_jobs.filter((j) => j.at >= inc.window_from && j.at <= to && j.bot_ids.some((b) => inc.bot_ids.includes(b)))
  const paid = jobs.filter((j) => j.paid_vnd !== null)
  return {
    window_from: inc.window_from, window_to: to, jobs: jobs.length,
    by_severity: { green: jobs.filter((j) => j.severity === 'green').length, yellow: jobs.filter((j) => j.severity === 'yellow').length, red: jobs.filter((j) => j.severity === 'red').length },
    tenants: new Set(jobs.map((j) => j.tenant_id)).size,
    unpaid_invoices: jobs.length - paid.length,
    paid: { count: paid.length, total_vnd: paid.reduce((n, j) => n + j.paid_vnd!, 0) },
    rechecked_at: inc.rechecked_at,
  }
}

// Only tightens: unpaid invoices go back to investigation, paid ones are reported to the store to reconcile.
export function recheckIncident(actor: Staff, id: string, reason: string): IncidentImpact {
  allow(actor, ALERT_ROLES)
  requireNote(reason, 'reason')
  const inc = liveIncident(id)
  const impact = incidentImpact(id)
  const to = impact.window_to
  state.recent_jobs.filter((j) => j.paid_vnd === null && j.at >= inc.window_from && j.at <= to && j.bot_ids.some((b) => inc.bot_ids.includes(b))).forEach((j) => (j.rechecking = true))
  inc.rechecked_at = nowIso()
  log(inc, actor, 'recheck', `Điều tra lại ${impact.unpaid_invoices} hóa đơn chưa chi; báo ${impact.paid.count} khoản đã chi cho cửa hàng đối soát. ${reason}`)
  emit()
  return { ...impact, rechecked_at: inc.rechecked_at }
}

export function rollbackBot(actor: Staff, bot_id: BotId, to_version: number, reason: string, incident_id: string | null = null) {
  allow(actor, [PA])
  requireNote(reason, 'reason')
  const inc = incident_id ? liveIncident(incident_id) : null
  const bot = find(state.bots, (b) => b.bot_id === bot_id, 'bot')
  // Only a version that was active before (already reviewed) can come back.
  if (to_version === bot.active_version || !bot.versions.some((x) => x.version === to_version)) throw new ApiError(422, 'VALIDATION_FAILED', 'Chỉ quay về một phiên bản đã từng chạy', 'to_version')
  const from = bot.active_version
  bot.active_version = to_version
  if (inc) log(inc, actor, 'rollback', `${bot.name} v${from} → v${to_version}: ${reason}`, `${bot_id}@${to_version}`)
  emit()
}

export function setIncidentStatus(actor: Staff, id: string, to: 'mitigated' | 'resolved', note: string) {
  requireNote(note, 'note')
  const inc = liveIncident(id)
  commanderOnly(actor, inc)
  const ok = to === 'mitigated' ? inc.status === 'investigating' : inc.status === 'investigating' || inc.status === 'mitigated'
  if (!ok) throw new ApiError(409, 'INVALID_STATE', 'Sự cố không chuyển được sang bước này', inc.status)
  inc.status = to
  if (to === 'resolved') inc.window_to = nowIso()
  log(inc, actor, 'status', `${to === 'mitigated' ? 'Đã khoanh vùng' : 'Đã khắc phục'}: ${note}`)
  emit()
}

export function savePostmortem(actor: Staff, id: string, pm: Postmortem) {
  const inc = liveIncident(id)
  commanderOnly(actor, inc)
  if (inc.status !== 'resolved') throw new ApiError(409, 'INVALID_STATE', 'Viết postmortem sau khi đã khắc phục', inc.status)
  for (const f of ['summary', 'root_cause', 'regression_case'] as const) requireNote(pm[f], f)
  inc.postmortem = { ...pm, follow_ups: pm.follow_ups.filter((x) => x.trim()) }
  log(inc, actor, 'note', 'Đã viết postmortem')
  emit()
}

export function closeIncident(actor: Staff, id: string) {
  const inc = liveIncident(id)
  checker(actor, inc.commander)
  if (!inc.postmortem) throw new ApiError(409, 'INVALID_STATE', 'Cần postmortem trước khi đóng', 'postmortem')
  // A closed incident must not leave its own containment behind: the tool or bot would stay off with nobody watching.
  if (state.kill_switches.some((k) => k.incident_id === id && k.status === 'engaged')) throw new ApiError(409, 'INVALID_STATE', 'Còn ngắt khẩn cấp của sự cố đang bật: đề xuất gỡ và chờ duyệt trước khi đóng', 'kill_switches_engaged')
  inc.status = 'closed'
  inc.closed_by = actor.staff_id
  log(inc, actor, 'status', 'Đóng sự cố')
  emit()
}

// ---------- read helpers the screens share ----------
export const staffName = (id: string | null) => (id ? (state.staff.find((s) => s.staff_id === id)?.name ?? id) : '—')
export const activeKillSwitch = (scope: KillSwitchScope, target_id: string | null) =>
  state.kill_switches.find((k) => k.status === 'engaged' && k.scope === scope && k.target_id === target_id) ?? null
export const openAlerts = (): Alert[] => state.alerts.filter((a) => a.status === 'open' || a.status === 'assigned')
export { ANY }
