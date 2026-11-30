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

export function hasRole(staff: Pick<StaffProfile, 'roles'>, allowed: StaffRole[]): boolean {
  return allowed.some((r) => staff.roles.includes(r))
}
