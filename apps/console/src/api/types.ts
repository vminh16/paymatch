export type StaffRole = 'risk_analyst' | 'risk_lead' | 'support_agent' | 'platform_admin'

export interface StaffProfile {
  staff_id: string
  name: string
  roles: StaffRole[]
}

export interface StaffSession {
  staff_jwt: string
  expires_at: string
  staff: StaffProfile
}

export interface DemoStaffAccount {
  staff_id: string
  name: string
  roles: StaffRole[]
}

export type IndicatorKind = 'account_hash' | 'tax_id' | 'phone' | 'card_id' | 'merchant_id'

// Indicator kinds that Payment Gate actually extracts and enforces for kill switches.
export const ENFORCED_INDICATOR_KINDS: ReadonlySet<IndicatorKind> = new Set([
  'account_hash',
  'tax_id',
  'phone',
  'merchant_id',
])

export interface KillSwitchTargetOption {
  target_id: string
  label: string
  kind?: IndicatorKind
}

export interface KillSwitchTargetsResponse {
  indicators: KillSwitchTargetOption[]
  tenants: KillSwitchTargetOption[]
  bots: KillSwitchTargetOption[]
  tools: KillSwitchTargetOption[]
}

export interface Indicator {
  indicator_id: string
  kind: IndicatorKind
  value_hash: string
  first_seen_at: string
  flags_count: number
}

export type AlertStatus = 'open' | 'assigned' | 'dismissed' | 'escalated'
export type AlertSource = 'finding' | 'rail' | 'simo'

export interface Alert {
  alert_id: string
  indicator_ids: string[]
  reason_codes: string[]
  source: AlertSource
  source_tenant_count: number
  status: AlertStatus
  assignee: string | null
  assignee_name?: string | null
  dismiss_note?: string | null
  created_at: string
}

export interface AlertOccurrence {
  tenant_ref: string
  at: string
  reason_codes: string[]
}

export interface AlertDetail extends Alert {
  indicators: Indicator[]
  occurrences: AlertOccurrence[]
}

export type CrossAlertStatus = 'published' | 'withdrawn'

export interface CrossAlert {
  cross_alert_id: string
  alert_id?: string | null
  indicator_ids: string[]
  indicators?: Indicator[]
  reason_codes: string[]
  note?: string
  published_by: string
  published_by_name?: string | null
  status: CrossAlertStatus
  affected_invoice_count: number
  published_at: string
  withdrawn_at?: string | null
}

export type KillSwitchScope = 'indicator' | 'tenant' | 'bot' | 'tool' | 'auto_pay_global'
export type KillSwitchStatus = 'engaged' | 'released'
export type KillSwitchReleaseStatus = 'proposed' | 'approved' | 'rejected'

export interface KillSwitchReleaseRequest {
  request_id: string
  kill_switch_id: string
  reason: string
  maker: string
  maker_name?: string | null
  checker: string | null
  checker_name?: string | null
  decision_note?: string | null
  status: KillSwitchReleaseStatus
  created_at: string
  decided_at: string | null
}

export interface KillSwitch {
  kill_switch_id: string
  scope: KillSwitchScope
  target_id: string | null
  target_label?: string | null
  status: KillSwitchStatus
  reason: string
  engaged_by: string
  engaged_by_name?: string | null
  engaged_at: string
  released_by: string | null
  released_by_name?: string | null
  released_at: string | null
  release_requests?: KillSwitchReleaseRequest[]
}

export interface Page<T> {
  items: T[]
  next_cursor: string | null
}

export type CaseStatus = 'open' | 'closed'
export type CaseActionType = 'note' | 'propose_hard_block' | 'propose_cross_alert_withdrawal'
export type CaseActionStatus = 'proposed' | 'approved' | 'rejected' | 'applied' | 'withdrawn'

export interface Case {
  case_id: string
  alert_ids: string[]
  status: CaseStatus
  summary: string
  created_by: string
  created_by_name?: string | null
  close_note?: string | null
  closed_by?: string | null
  closed_by_name?: string | null
  closed_at?: string | null
  created_at: string
  pending_action_count?: number
  pending_checker_count?: number
}

export interface CaseAction {
  action_id: string
  case_id: string
  type: CaseActionType
  payload: Record<string, unknown>
  maker: string
  maker_name?: string | null
  checker: string | null
  checker_name?: string | null
  decision_note?: string | null
  status: CaseActionStatus
  created_at: string
  decided_at: string | null
}

export interface CaseDetail extends Case {
  actions: CaseAction[]
  indicators: Indicator[]
}

export interface EvidencePaymentIntent {
  payment_intent_id: string
  status: string
  channel: string
  amount_vnd: number
  payee_account_masked?: string | null
  rail_txn_id?: string | null
  failure_code?: string | null
  transfer_memo?: string | null
  settled_at?: string | null
  created_at?: string | null
}

export interface EvidenceInvoice {
  invoice_id: string
  document_id: string
  document_format: 'xml' | 'pdf' | 'image'
  document_sha256: string
  seller_name?: string | null
  seller_tax_id: string
  symbol: string
  number: string
  issued_on?: string | null
  total_vnd?: number | null
  status: string
  severity?: 'green' | 'yellow' | 'red' | null
  reason_codes: string[]
  payee_account_masked?: string | null
  seller_phone_masked?: string | null
}

export interface EvidenceContractItem {
  item_id: string
  sku: string
  name: string
  base_unit?: string | null
  pack_spec?: string | null
  unit_price: string
}

export interface EvidenceFinding {
  finding_id: string
  bot_id: string
  severity: 'green' | 'yellow' | 'red'
  reason_codes: string[]
  provenance: 'trusted' | 'untrusted'
  created_at: string
}

export interface EvidenceToolCall {
  tool_call_id: string
  tool_id: string
  bot_id: string
  provenance: 'trusted' | 'untrusted'
  at: string
}

export interface EvidenceApproval {
  approval_id: string
  status: string
  method: string
  channel: string
  amount_vnd: number
  payee_account_masked?: string | null
  approver_role?: string | null
  verification_result?: string | null
  created_at: string
}

export interface EvidenceChain {
  ticket_id: string
  tenant_ref: string
  payment_intent: EvidencePaymentIntent | null
  invoice: EvidenceInvoice
  contract_items_matched: EvidenceContractItem[]
  findings: EvidenceFinding[]
  tool_calls: EvidenceToolCall[]
  trace_id: string | null
  approval: EvidenceApproval | null
}

export interface MaskedEvidenceDocument {
  document_id: string
  ticket_id: string
  format: 'xml' | 'pdf' | 'image'
  content_type: string
  sha256: string
  masked_text: string
  received_at: string
}

export type AccessLogOutcome = 'ok' | 'refused' | 'not_found' | 'ambiguous' | 'error'

export interface AccessLogEntry {
  log_id: string
  ticket_id: string
  staff_id: string
  staff_name?: string | null
  resource_type: string
  resource_id: string
  outcome: AccessLogOutcome
  accessed_at: string
}

// ---------- Phase 2 A2: Read-only Console agent traces ----------

export type TaskType = 'investigate_invoice' | 'question' | 'report'
export type JobStatus = 'queued' | 'running' | 'completed' | 'failed'

export type TraceErrorCode =
  | 'TOOL_NOT_GRANTED'
  | 'TOOL_NOT_GRANTED_LOCAL'
  | 'SKILL_NOT_GRANTED'
  | 'UNKNOWN_TOOL'
  | 'KILL_SWITCH_ACTIVE'
  | 'LEASE_LOST'
  | 'INVALID_INPUT'
  | 'NOT_FOUND'
  | 'BOT_TIMEOUT'
  | 'BOT_INVALID_OUTPUT'
  | 'BOT_NOT_RUN'
  | 'BOT_DISABLED'
  | 'UPSTREAM_TIMEOUT'
  | 'UPSTREAM_UNAVAILABLE'
  | 'UNTRUSTED_DATA_BLOCKED'
  | 'LLM_ERROR'
  | 'RUNTIME_ERROR'
  | 'TOOL_ERROR'
  | 'UNSUPPORTED_TASK_TYPE'

export interface TraceSkillUsed {
  skill_id: string
  version: number
  content_sha256?: string | null
}

export type ConsoleTraceSpanKind = 'supervisor' | 'bot' | 'tool' | 'rewrite' | 'load_skill'
export type ConsoleTraceSpanSource = 'core' | 'runtime' | 'runtime_local'
export type ConsoleTraceSpanStatus =
  | 'running'
  | 'ok'
  | 'error'
  | 'denied'
  | 'timeout'
  | 'invalid_output'
  | 'incomplete'

export interface ConsoleTraceSpan {
  span_id: string
  parent_span_id?: string | null
  kind: ConsoleTraceSpanKind
  name: string
  source: ConsoleTraceSpanSource
  bot_id?: string | null
  bot_version?: number | null
  tool_id?: string | null
  tool_call_id?: string | null
  correlation_id?: string | null
  model?: string | null
  prompt_hash?: string | null
  skills_used: TraceSkillUsed[]
  started_at: string
  ended_at?: string | null
  duration_ms?: number | null
  status: ConsoleTraceSpanStatus
  error_code?: TraceErrorCode | null
  provenance?: 'trusted' | 'untrusted' | null
  missing_end: boolean
}

export interface ConsoleTraceToolCall {
  tool_call_id: string
  tool_id: string
  bot_id: string
  bot_version?: number | null
  provenance: 'trusted' | 'untrusted'
  status: 'ok' | 'error'
  error_code?: TraceErrorCode | null
  started_at: string
  ended_at?: string | null
  duration_ms?: number | null
  parent_span_id?: string | null
  correlation_id?: string | null
  source: 'core_evidence'
}

export interface ConsoleTraceDeniedToolCall {
  event_id: string
  tool_id: string
  bot_id: string
  bot_version?: number | null
  source: 'core_gateway' | 'runtime_local'
  status: 'denied'
  error_code: TraceErrorCode
  at: string
  duration_ms?: number | null
  parent_span_id?: string | null
  correlation_id?: string | null
}

export interface ConsoleTraceSkippedBot {
  bot_id: string
  reason: 'KILL_SWITCH' | 'DISABLED'
}

export interface ConsoleTraceBotSummary {
  bot_id: string
  bot_version?: number | null
  prompt_hash?: string | null
  skills_used: TraceSkillUsed[]
  model?: string | null
  status: ConsoleTraceSpanStatus
  error_code?: TraceErrorCode | null
  started_at?: string | null
  ended_at?: string | null
  duration_ms?: number | null
}

export type ConsoleJobAttemptStatus =
  | 'running'
  | 'completed'
  | 'failed'
  | 'lease_lost'
  | 'superseded'
  | 'legacy'

export type ConsoleTraceMissingReason =
  | 'legacy_no_trace_rows'
  | 'incomplete_span'
  | 'missing_runtime_spans'
  | 'lease_lost'

export interface ConsoleJobAttemptTrace {
  attempt: number
  worker_id?: string | null
  status: ConsoleJobAttemptStatus
  started_at?: string | null
  ended_at?: string | null
  lease_expires_at?: string | null
  duration_ms?: number | null
  error_code?: TraceErrorCode | null
  model?: string | null
  required_bot_ids: string[]
  skipped_bots: ConsoleTraceSkippedBot[]
  bots: ConsoleTraceBotSummary[]
  has_missing_logs: boolean
  missing_reasons: ConsoleTraceMissingReason[]
  spans: ConsoleTraceSpan[]
  tool_calls: ConsoleTraceToolCall[]
  denied_tool_calls: ConsoleTraceDeniedToolCall[]
  timeline_total: number
  timeline_offset: number
  timeline_limit: number
  has_more_timeline: boolean
}

export interface ConsoleJobSummary {
  job_id: string
  trace_id: string
  task_type: TaskType
  status: JobStatus
  tenant_ref: string
  current_attempt: number
  attempt_count: number
  bot_ids: string[]
  denied_count: number
  error_code?: TraceErrorCode | null
  has_missing_logs: boolean
  legacy_data: boolean
  created_at: string
  started_at?: string | null
  completed_at?: string | null
  duration_ms?: number | null
}

export interface ConsoleJobTrace {
  job_id: string
  trace_id: string
  task_type: TaskType
  status: JobStatus
  tenant_ref: string
  current_attempt: number
  created_at: string
  started_at?: string | null
  completed_at?: string | null
  has_missing_logs: boolean
  legacy_data: boolean
  spans: ConsoleTraceSpan[]
  tool_calls: ConsoleTraceToolCall[]
  attempts: ConsoleJobAttemptTrace[]
}

export interface ConsoleJobsFilter {
  from?: string
  to?: string
  task_type?: TaskType | ''
  status?: JobStatus | ''
  bot_id?: string
  tenant_ref?: string
  cursor?: string | null
  limit?: number
}

export function hasRole(staff: Pick<StaffProfile, 'roles'>, allowed: StaffRole[]): boolean {
  return allowed.some((r) => staff.roles.includes(r))
}
export interface ConsoleToolTenant {
  tenant_id: string
  name: string
  created_at: string
  mandate_mode: 'review_only' | 'ask_first' | 'auto_pay' | null
}

export interface ConsoleTool {
  tool_id: string
  description: string
  granted_tenant_count: number
}

export interface ConsoleToolGrant {
  grant_id: string
  tenant_id: string
  tool_id: string
  status: 'active' | 'revoked'
  version: number
  created_at: string
  required_bot_ids: string[]
}

export interface ConsoleToolAudit {
  action: 'tool_grant.created' | 'tool_grant.revoked' | 'bot.status_changed'
  staff_id: string
  tool_id: string
  grant_id: string
  previous_version: number | null
  version: number
  reason: string | null
  bot_id: string | null
  created_at: string
}
