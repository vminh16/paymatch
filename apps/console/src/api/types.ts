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

export function hasRole(staff: Pick<StaffProfile, 'roles'>, allowed: StaffRole[]): boolean {
  return allowed.some((r) => staff.roles.includes(r))
}
