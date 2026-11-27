// Console-side shapes, named after docs/05-api/schemas.md §8 and console-api.md. Only what the console reads or writes.

export type StaffRole = 'risk_analyst' | 'risk_lead' | 'support_agent' | 'platform_admin'
export type Staff = { staff_id: string; name: string; roles: StaffRole[] }
export type StaffSession = { staff_jwt: string; expires_at: number; staff: Staff }

export type Severity = 'green' | 'yellow' | 'red'
export type IndicatorKind = 'account_hash' | 'tax_id' | 'phone' | 'card_id' | 'merchant_id'
export type Indicator = { indicator_id: string; kind: IndicatorKind; value_hash: string; first_seen_at: string; flags_count: number }

export type AlertStatus = 'open' | 'assigned' | 'dismissed' | 'escalated'
export type Alert = {
  alert_id: string
  indicator_ids: string[]
  reason_codes: string[]
  source: 'finding' | 'rail' | 'simo'
  source_tenant_count: number
  status: AlertStatus
  assignee: string | null
  created_at: string
}
// tenant_ref is an anonymous code, never the store name.
export type Occurrence = { tenant_ref: string; at: string; reason_codes: string[] }

export type Case = { case_id: string; alert_ids: string[]; status: 'open' | 'closed'; summary: string; created_by: string; created_at: string }
export type CaseActionType = 'note' | 'propose_hard_block' | 'propose_cross_alert_withdrawal'
export type CaseActionPayload = { text: string } | { indicator_ids: string[]; list_ref: string } | { cross_alert_id: string }
export type CaseAction = {
  action_id: string
  case_id: string
  type: CaseActionType
  payload: CaseActionPayload
  maker: string
  checker: string | null
  status: 'proposed' | 'approved' | 'rejected' | 'applied'
  created_at: string
  decided_at: string | null
}
export type HardBlock = { hard_block_id: string; indicator_ids: string[]; list_ref: string; case_action_id: string; applied_at: string }

export type CrossAlert = {
  cross_alert_id: string
  indicator_ids: string[]
  reason_codes: string[]
  published_by: string
  status: 'published' | 'withdrawn'
  affected_invoice_count: number
  published_at: string
  withdrawn_at: string | null
}

export type KillSwitchScope = 'indicator' | 'tenant' | 'bot' | 'tool' | 'auto_pay_global'
export type KillSwitch = {
  kill_switch_id: string
  scope: KillSwitchScope
  target_id: string | null
  reason: string
  engaged_by: string
  engaged_at: string
  status: 'engaged' | 'released'
  released_at: string | null
  incident_id?: string | null
}
export type KillSwitchReleaseRequest = {
  request_id: string
  kill_switch_id: string
  reason: string
  maker: string
  checker: string | null
  status: 'proposed' | 'approved' | 'rejected'
  created_at: string
  decided_at: string | null
}

export type MandateMode = 'review_only' | 'ask_first' | 'auto_pay'
export type Tenant = { tenant_id: string; name: string; created_at: string; mandate_mode: MandateMode }

export type ToolDefinition = { tool_id: string; description: string; default_provenance: 'trusted' | 'untrusted' }
export type ToolGrant = { grant_id: string; tenant_id: string; tool_id: string; status: 'active' | 'revoked'; granted_at: string; revoked_at: string | null; reason: string | null }

export type BotId = 'chief-accountant' | 'procurement' | 'accounts-payable' | 'fraud-control' | 'tax' | 'branch-operations' | 'treasury'
// System bot as /console/bots shows it: manifest name, tools and how many tenants run it.
export type BotVersionInfo = { version: number; activated_at: string; note: string }
export type ConsoleBot = { bot_id: BotId; name: string; description: string; active_version: number; tools: string[]; tenant_count: number; versions: BotVersionInfo[] }
export type BotMetrics = {
  window_days: number
  jobs: number
  findings_by_severity: Record<Severity, number>
  timeout_rate: number
  invalid_output_rate: number
  false_alarm_rate: number | null
}

export type ModelConfig = { purpose: 'bot' | 'brief'; primary_model: string; fallback_model: string; max_tokens: number; timeout_s: number; etag: string }
export type PlatformLimits = { auto_pay_per_invoice_vnd: number; auto_pay_per_day_vnd: number; updated_at: string }

export type EvidenceChain = {
  ticket_id: string
  tenant_ref: string
  payment_intent: { payment_intent_id: string; rail_txn_id: string | null; channel: string; amount_vnd: number; status: string; payee_account: string } | null
  invoice: { seller_name: string; seller_tax_id: string; symbol: string; number: string; total_vnd: number; payee_account: string; document_id: string }
  contract_items_matched: { sku: string; name: string; unit_price: number }[]
  findings: { bot_id: BotId; severity: Severity; reason_codes: string[]; summary: string }[]
  tool_calls: { tool_call_id: string; tool_id: string; bot_id: BotId; provenance: 'trusted' | 'untrusted'; at: string }[]
  trace_id: string
  job_id: string
  approval: { approved_by_role: string; at: string; verification: string | null } | null
}
export type EvidenceKey = { payment_intent_id: string } | { rail_txn_id: string } | { invoice_ref: string }
export type AccessLogEntry = { at: string; staff_id: string; ticket_id: string; resource: string; outcome: 'ok' | 'not_found' | 'denied' }

export type TraceSpan = { name: string; bot_id: BotId | null; tool_id: string | null; started_at: string; duration_ms: number; status: 'ok' | 'error' | 'timeout' }
export type JobTrace = { trace_id: string; spans: TraceSpan[]; tool_calls: { tool_call_id: string; tool_id: string; provenance: 'trusted' | 'untrusted' }[] }

// Display-only thresholds for "needs a look" on bot health; not a spec value (see sandbox-demo.md D-CONSOLE-HEALTH).
export type HealthLimits = { timeout_rate: number; invalid_output_rate: number; false_alarm_rate: number }

// ---------- agent incidents (console-api.md §7, proposal) ----------
export type IncidentKind = 'wrong_payment' | 'prompt_injection' | 'model_failure' | 'tool_outage' | 'quality_drift'
export type IncidentSeverity = 'sev1' | 'sev2' | 'sev3'
export type IncidentStatus = 'investigating' | 'mitigated' | 'resolved' | 'closed'
export type IncidentEvent = { at: string; staff_id: string; kind: 'opened' | 'note' | 'status' | 'kill_switch' | 'rollback' | 'model_switch' | 'recheck'; text: string; ref: string | null }
export type Postmortem = { summary: string; root_cause: string; follow_ups: string[]; regression_case: string }
export type Incident = {
  incident_id: string
  kind: IncidentKind
  severity: IncidentSeverity
  title: string
  status: IncidentStatus
  commander: string
  bot_ids: BotId[]
  tool_ids: string[]
  window_from: string
  window_to: string | null
  opened_at: string
  closed_by: string | null
  rechecked_at: string | null
  timeline: IncidentEvent[]
  postmortem: Postmortem | null
}
export type PlaybookStep = 'safe_mode' | 'kill_bot' | 'kill_tool' | 'fallback_model' | 'rollback' | 'recheck' | 'mitigate' | 'resolve' | 'postmortem'
// Seeded per kind: the lowest severity allowed and the ordered steps to work through.
export type IncidentKindConfig = { floor: IncidentSeverity; playbook: PlaybookStep[] }
export type IncidentImpact = {
  window_from: string
  window_to: string
  jobs: number
  by_severity: Record<Severity, number>
  tenants: number
  unpaid_invoices: number
  paid: { count: number; total_vnd: number }
  rechecked_at: string | null
}
export type BotErrorKind = 'timeout' | 'invalid_output' | 'tool_error' | 'guardrail_block'
export type BotErrorGroup = { bot_id: BotId; tool_id: string | null; error: BotErrorKind; count: number; first_at: string; last_at: string; sample_job_ids: string[] }
// One finished investigation as the read model keeps it: enough to count an incident's blast radius, no invoice content.
export type RecentJob = { job_id: string; bot_ids: BotId[]; tenant_id: string; at: string; severity: Severity; paid_vnd: number | null; rechecking: boolean }
