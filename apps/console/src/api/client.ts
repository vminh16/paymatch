import type {
  AccessLogEntry,
  Alert,
  AlertDetail,
  Case,
  CaseAction,
  CaseActionType,
  CaseDetail,
  ConsoleJobsFilter,
  ConsoleJobSummary,
  ConsoleJobTrace,
  ConsoleTool,
  ConsoleToolAudit,
  ConsoleToolGrant,
  ConsoleToolTenant,
  CrossAlert,
  DemoStaffAccount,
  EvidenceChain,
  KillSwitch,
  KillSwitchReleaseRequest,
  KillSwitchScope,
  KillSwitchTargetsResponse,
  MaskedEvidenceDocument,
  Page,
  StaffProfile,
  StaffSession,
} from './types'

// Two demo staff accounts matching services/sim-world/data/demo/identity.json and core seed.
export const DEMO_STAFF_ACCOUNTS: DemoStaffAccount[] = [
  {
    staff_id: 'stf_01M88AJW8RJ1TCEHH0JBCXPD34',
    name: 'Trần Minh Quân',
    roles: ['risk_analyst', 'support_agent', 'platform_admin'],
  },
  {
    staff_id: 'stf_01M88EBE6FT3ENPT0SZY0RRS6H',
    name: 'Lê Bảo Ngọc',
    roles: ['risk_lead'],
  },
]

export class ConsoleApiError extends Error {
  status: number
  code: string
  unknownOutcome: boolean

  constructor(status: number, code: string, message: string, unknownOutcome = false) {
    super(message)
    this.name = 'ConsoleApiError'
    this.status = status
    this.code = code
    this.unknownOutcome = unknownOutcome
  }
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `idem_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`
}

const DEFAULT_TIMEOUT_MS = 15_000

const CODE_FALLBACK_VI: Record<string, string> = {
  UNAUTHENTICATED: 'Phiên làm việc đã hết hạn, vui lòng đăng nhập lại.',
  TOKEN_EXPIRED: 'Phiên làm việc đã hết hạn, vui lòng đăng nhập lại.',
  FORBIDDEN: 'Tài khoản hiện tại không có quyền thực hiện thao tác này.',
  NOT_FOUND: 'Không tìm thấy dữ liệu yêu cầu.',
  MAKER_CHECKER_VIOLATION: 'Người duyệt phải là Trưởng nhóm Rủi ro khác với người đề xuất.',
  TICKET_REQUIRED: 'Cần mã ticket CSKH hợp lệ theo định dạng CS-YYYYMMDD-NNNN để tra bằng chứng.',
  NOT_ON_OFFICIAL_LIST: 'Chỉ báo chưa có trên danh sách chính thức (SIMO), không thể áp dụng chặn cứng.',
  INVALID_STATE: 'Trạng thái đã thay đổi, vui lòng tải lại và kiểm tra.',
  IDEMPOTENCY_KEY_REUSED: 'Thao tác trùng mã chống lặp với nội dung khác.',
  VALIDATION_FAILED: 'Dữ liệu nhập chưa hợp lệ, vui lòng kiểm tra lại.',
  UPSTREAM_UNAVAILABLE: 'Dịch vụ tạm thời chưa phản hồi, vui lòng thử lại.',
}

interface ProblemBody {
  code?: string
  detail?: string
}

async function requestJson<T>(
  url: string,
  opts: {
    method?: 'GET' | 'POST'
    token?: string
    body?: unknown
    idempotencyKey?: string
    ticketId?: string
    signal?: AbortSignal
  } = {},
): Promise<T> {
  const method = opts.method ?? 'GET'
  const isWrite = method !== 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (opts.token) headers.Authorization = `Bearer ${opts.token}`
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (opts.idempotencyKey) headers['Idempotency-Key'] = opts.idempotencyKey
  if (opts.ticketId !== undefined) headers['X-Ticket-Id'] = opts.ticketId

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS)
  const onExternalAbort = () => controller.abort()
  if (opts.signal) {
    if (opts.signal.aborted) controller.abort()
    else opts.signal.addEventListener('abort', onExternalAbort, { once: true })
  }

  let resp: Response
  try {
    resp = await fetch(url, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: controller.signal,
    })
  } catch (err) {
    clearTimeout(timer)
    if (opts.signal) opts.signal.removeEventListener('abort', onExternalAbort)
    if (opts.signal?.aborted) throw err
    throw new ConsoleApiError(
      0,
      'NETWORK_ERROR',
      isWrite
        ? 'Chưa rõ kết quả thao tác do lỗi kết nối. Bạn có thể bấm thử lại an toàn.'
        : 'Không tải được dữ liệu từ máy chủ. Vui lòng thử lại.',
      isWrite,
    )
  } finally {
    clearTimeout(timer)
    if (opts.signal) opts.signal.removeEventListener('abort', onExternalAbort)
  }

  let parsed: unknown = null
  const text = await resp.text()
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = null
    }
  }

  if (!resp.ok) {
    const prob = (parsed && typeof parsed === 'object' ? parsed : {}) as ProblemBody
    const code = typeof prob.code === 'string' ? prob.code : `HTTP_${resp.status}`
    const isServerError = resp.status >= 500
    const detail =
      typeof prob.detail === 'string' && prob.detail.trim() && !isServerError
        ? prob.detail.trim()
        : isServerError && isWrite
          ? 'Máy chủ gặp lỗi, chưa rõ thao tác đã được ghi nhận hay chưa. Bạn có thể thử lại an toàn.'
          : CODE_FALLBACK_VI[code] ??
            (isWrite ? 'Không thực hiện được thao tác, vui lòng thử lại.' : 'Không tải được dữ liệu, vui lòng thử lại.')
    throw new ConsoleApiError(resp.status, code, detail, isWrite && isServerError)
  }

  return parsed as T
}

export async function signInWithDemoStaff(staffId: string): Promise<StaffSession> {
  const sso = await requestJson<{ sso_token: string }>('/sim/identity/staff-tokens', {
    method: 'POST',
    body: { staff_id: staffId },
  })
  return requestJson<StaffSession>('/console/auth/session', {
    method: 'POST',
    body: { sso_token: sso.sso_token },
  })
}

export function getMe(token: string, signal?: AbortSignal): Promise<StaffProfile> {
  return requestJson<StaffProfile>('/console/me', { token, signal })
}

async function fetchAllPages<T>(basePath: string, token: string, signal?: AbortSignal): Promise<Page<T>> {
  const items: T[] = []
  let cursor: string | null = null
  for (let page = 0; page < 10; page += 1) {
    const sep = basePath.includes('?') ? '&' : '?'
    const url: string = cursor ? `${basePath}${sep}limit=100&cursor=${encodeURIComponent(cursor)}` : `${basePath}${sep}limit=100`
    const resp: Page<T> = await requestJson<Page<T>>(url, { token, signal })
    items.push(...resp.items)
    cursor = resp.next_cursor
    if (!cursor) break
  }
  return { items, next_cursor: cursor }
}

export function listAlerts(token: string, signal?: AbortSignal): Promise<Page<Alert>> {
  return fetchAllPages<Alert>('/console/alerts', token, signal)
}

export function getAlert(token: string, alertId: string, signal?: AbortSignal): Promise<AlertDetail> {
  return requestJson<AlertDetail>(`/console/alerts/${encodeURIComponent(alertId)}`, { token, signal })
}

export function assignAlert(
  token: string,
  alertId: string,
  assigneeStaffId: string,
  idempotencyKey: string,
): Promise<Alert> {
  return requestJson<Alert>(`/console/alerts/${encodeURIComponent(alertId)}:assign`, {
    method: 'POST',
    token,
    body: { assignee_staff_id: assigneeStaffId },
    idempotencyKey,
  })
}

export function dismissAlert(
  token: string,
  alertId: string,
  note: string,
  idempotencyKey: string,
): Promise<Alert> {
  return requestJson<Alert>(`/console/alerts/${encodeURIComponent(alertId)}:dismiss`, {
    method: 'POST',
    token,
    body: { note },
    idempotencyKey,
  })
}

export function listCrossAlerts(token: string, signal?: AbortSignal): Promise<Page<CrossAlert>> {
  return fetchAllPages<CrossAlert>('/console/cross-alerts', token, signal)
}

export function createCrossAlert(
  token: string,
  body: { alert_id: string | null; indicator_ids: string[]; reason_codes: string[]; note: string },
  idempotencyKey: string,
): Promise<CrossAlert> {
  return requestJson<CrossAlert>('/console/cross-alerts', {
    method: 'POST',
    token,
    body,
    idempotencyKey,
  })
}

export function listKillSwitches(token: string, signal?: AbortSignal): Promise<Page<KillSwitch>> {
  return fetchAllPages<KillSwitch>('/console/kill-switches', token, signal)
}

export function listKillSwitchTargets(token: string, signal?: AbortSignal): Promise<KillSwitchTargetsResponse> {
  return requestJson<KillSwitchTargetsResponse>('/console/kill-switches/targets', { token, signal })
}

export function engageKillSwitch(
  token: string,
  body: { scope: KillSwitchScope; target_id: string | null; reason: string },
  idempotencyKey: string,
): Promise<KillSwitch> {
  return requestJson<KillSwitch>('/console/kill-switches', {
    method: 'POST',
    token,
    body,
    idempotencyKey,
  })
}

export function createReleaseRequest(
  token: string,
  killSwitchId: string,
  reason: string,
  idempotencyKey: string,
): Promise<KillSwitchReleaseRequest> {
  return requestJson<KillSwitchReleaseRequest>(
    `/console/kill-switches/${encodeURIComponent(killSwitchId)}/release-requests`,
    {
      method: 'POST',
      token,
      body: { reason },
      idempotencyKey,
    },
  )
}

export function approveReleaseRequest(
  token: string,
  requestId: string,
  idempotencyKey: string,
): Promise<KillSwitch> {
  return requestJson<KillSwitch>(
    `/console/kill-switch-release-requests/${encodeURIComponent(requestId)}:approve`,
    {
      method: 'POST',
      token,
      idempotencyKey,
    },
  )
}

export function rejectReleaseRequest(
  token: string,
  requestId: string,
  note: string,
  idempotencyKey: string,
): Promise<KillSwitchReleaseRequest> {
  return requestJson<KillSwitchReleaseRequest>(
    `/console/kill-switch-release-requests/${encodeURIComponent(requestId)}:reject`,
    {
      method: 'POST',
      token,
      body: { note },
      idempotencyKey,
    },
  )
}

export function listCases(token: string, signal?: AbortSignal): Promise<Page<Case>> {
  return fetchAllPages<Case>('/console/cases', token, signal)
}

export function getCase(token: string, caseId: string, signal?: AbortSignal): Promise<CaseDetail> {
  return requestJson<CaseDetail>(`/console/cases/${encodeURIComponent(caseId)}`, { token, signal })
}

export function createCase(
  token: string,
  body: { alert_ids: string[]; summary: string },
  idempotencyKey: string,
): Promise<Case> {
  return requestJson<Case>('/console/cases', {
    method: 'POST',
    token,
    body,
    idempotencyKey,
  })
}

export function createCaseAction(
  token: string,
  caseId: string,
  body: { type: CaseActionType; payload: Record<string, unknown> },
  idempotencyKey: string,
): Promise<CaseAction> {
  return requestJson<CaseAction>(`/console/cases/${encodeURIComponent(caseId)}/actions`, {
    method: 'POST',
    token,
    body,
    idempotencyKey,
  })
}

export function approveCaseAction(
  token: string,
  actionId: string,
  idempotencyKey: string,
): Promise<CaseAction> {
  return requestJson<CaseAction>(`/console/case-actions/${encodeURIComponent(actionId)}:approve`, {
    method: 'POST',
    token,
    idempotencyKey,
  })
}

export function rejectCaseAction(
  token: string,
  actionId: string,
  note: string,
  idempotencyKey: string,
): Promise<CaseAction> {
  return requestJson<CaseAction>(`/console/case-actions/${encodeURIComponent(actionId)}:reject`, {
    method: 'POST',
    token,
    body: { note },
    idempotencyKey,
  })
}

export function withdrawCaseAction(
  token: string,
  actionId: string,
  idempotencyKey: string,
  note?: string,
): Promise<CaseAction> {
  return requestJson<CaseAction>(`/console/case-actions/${encodeURIComponent(actionId)}:withdraw`, {
    method: 'POST',
    token,
    body: note ? { note } : {},
    idempotencyKey,
  })
}

export function closeCase(
  token: string,
  caseId: string,
  note: string,
  idempotencyKey: string,
): Promise<Case> {
  return requestJson<Case>(`/console/cases/${encodeURIComponent(caseId)}:close`, {
    method: 'POST',
    token,
    body: { note },
    idempotencyKey,
  })
}

export const TICKET_FORMAT = /^CS-\d{8}-\d{4}$/

export function lookupEvidence(
  token: string,
  ticketId: string,
  params: { payment_intent_id?: string; rail_txn_id?: string; invoice_ref?: string },
  signal?: AbortSignal,
): Promise<EvidenceChain> {
  const qs = new URLSearchParams()
  if (params.payment_intent_id) qs.set('payment_intent_id', params.payment_intent_id)
  if (params.rail_txn_id) qs.set('rail_txn_id', params.rail_txn_id)
  if (params.invoice_ref) qs.set('invoice_ref', params.invoice_ref)
  return requestJson<EvidenceChain>(`/console/evidence?${qs.toString()}`, {
    token,
    ticketId,
    signal,
  })
}

export function getEvidenceDocument(
  token: string,
  ticketId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<MaskedEvidenceDocument> {
  return requestJson<MaskedEvidenceDocument>(
    `/console/evidence/documents/${encodeURIComponent(documentId)}`,
    {
      token,
      ticketId,
      signal,
    },
  )
}

export function listAccessLog(
  token: string,
  params: { ticket_id?: string; staff_id?: string } = {},
  signal?: AbortSignal,
): Promise<Page<AccessLogEntry>> {
  const qs = new URLSearchParams()
  qs.set('limit', '100')
  if (params.ticket_id?.trim()) qs.set('ticket_id', params.ticket_id.trim())
  if (params.staff_id?.trim()) qs.set('staff_id', params.staff_id.trim())
  return requestJson<Page<AccessLogEntry>>(`/console/access-log?${qs.toString()}`, { token, signal })
}

// Read-only platform catalog. Keep the existing request timeout and Vietnamese errors.
export function getPlatformTenants(token: string, signal?: AbortSignal, cursor?: string | null): Promise<Page<import('./platform-types').PlatformTenant>> {
  return requestJson(`/console/tenants${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, { token, signal })
}
export function getPlatformStores(token: string, tenantId: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformStore[]> {
  return requestJson(`/console/tenants/${encodeURIComponent(tenantId)}/stores`, { token, signal })
}
export function getPlatformTools(token: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformTool[]> {
  return requestJson('/console/tools', { token, signal })
}
export function getPlatformGrants(token: string, toolId: string, signal?: AbortSignal, cursor?: string | null): Promise<Page<import('./platform-types').PlatformGrant>> {
  return requestJson(`/console/tool-grants?tool_id=${encodeURIComponent(toolId)}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`, { token, signal })
}
export function getPlatformBots(token: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformBot[]> {
  return requestJson('/console/bots', { token, signal })
}
export function getPlatformMetrics(token: string, botId: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformMetrics> {
  return requestJson(`/console/bots/${encodeURIComponent(botId)}/metrics`, { token, signal })
}
export function getPlatformModels(token: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformModel[]> {
  return requestJson('/console/model-configs', { token, signal })
}
export function getPlatformPolicies(token: string, signal?: AbortSignal): Promise<import('./platform-types').PlatformPolicies> {
  return requestJson('/console/policies', { token, signal })
}

export const JOB_ID_FORMAT = /^job_[0-9A-HJKMNP-TV-Z]{26}$/
export const TENANT_REF_FORMAT = /^tref_[0-9a-f]{16}$/

export function listToolTenants(token: string, signal: AbortSignal) {
  return requestJson<Page<ConsoleToolTenant>>('/console/tenants?limit=200', { token, signal })
}

export function listToolCatalog(token: string, signal: AbortSignal) {
  return requestJson<ConsoleTool[]>('/console/tools', { token, signal })
}

export function listToolGrants(token: string, tenantId: string, signal: AbortSignal) {
  const params = new URLSearchParams({ tenant_id: tenantId, limit: '200' })
  return requestJson<Page<ConsoleToolGrant>>(`/console/tool-grants?${params}`, { token, signal })
}

export function listToolAudit(token: string, tenantId: string, cursor: string | null, signal: AbortSignal) {
  const params = new URLSearchParams({ tenant_id: tenantId })
  if (cursor) params.set('cursor', cursor)
  return requestJson<Page<ConsoleToolAudit>>(`/console/audit-log?${params}`, { token, signal })
}

export function grantTool(token: string, tenantId: string, toolId: string, idempotencyKey: string) {
  return requestJson<ConsoleToolGrant>('/console/tool-grants', {
    method: 'POST', token, body: { tenant_id: tenantId, tool_id: toolId }, idempotencyKey,
  })
}

export function revokeTool(token: string, grantId: string, reason: string, confirm: boolean, idempotencyKey: string) {
  return requestJson<ConsoleToolGrant>(`/console/tool-grants/${encodeURIComponent(grantId)}:revoke`, {
    method: 'POST', token, body: { reason, confirm_required_prefetch: confirm }, idempotencyKey,
  })
}

export function listConsoleJobs(
  token: string,
  filter: ConsoleJobsFilter = {},
  signal?: AbortSignal,
): Promise<Page<ConsoleJobSummary>> {
  const qs = new URLSearchParams()
  qs.set('limit', String(filter.limit ?? 30))
  if (filter.from?.trim()) qs.set('from', filter.from.trim())
  if (filter.to?.trim()) qs.set('to', filter.to.trim())
  if (filter.task_type) qs.set('task_type', filter.task_type)
  if (filter.status) qs.set('status', filter.status)
  if (filter.bot_id?.trim()) qs.set('bot_id', filter.bot_id.trim())
  if (filter.tenant_ref?.trim()) qs.set('tenant_ref', filter.tenant_ref.trim())
  if (filter.cursor) qs.set('cursor', filter.cursor)
  return requestJson<Page<ConsoleJobSummary>>(`/console/jobs?${qs.toString()}`, { token, signal })
}

export function getConsoleJobTrace(
  token: string,
  jobId: string,
  opts: { attempt?: number; timeline_limit?: number; timeline_offset?: number } = {},
  signal?: AbortSignal,
): Promise<ConsoleJobTrace> {
  const qs = new URLSearchParams()
  if (opts.attempt !== undefined) qs.set('attempt', String(opts.attempt))
  if (opts.timeline_limit !== undefined) qs.set('timeline_limit', String(opts.timeline_limit))
  if (opts.timeline_offset !== undefined) qs.set('timeline_offset', String(opts.timeline_offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return requestJson<ConsoleJobTrace>(`/console/jobs/${encodeURIComponent(jobId)}/trace${suffix}`, {
    token,
    signal,
  })
}
