import type {
  AccessLogEntry, Alert, BotId, BotMetrics, Case, CaseAction, ConsoleBot, CrossAlert, EvidenceChain, HardBlock, HealthLimits, Incident, IncidentKind, IncidentKindConfig, Indicator, JobTrace, BotErrorGroup, RecentJob,
  KillSwitch, KillSwitchReleaseRequest, ModelConfig, Occurrence, PlatformLimits, Staff, Tenant, ToolDefinition, ToolGrant,
} from './model'

// Everything console-api would read from the risk/control schemas and the console read model.
export type ConsoleState = {
  today: string
  staff: Staff[]
  tenants: Tenant[]
  indicators: Indicator[]
  alerts: Alert[]
  occurrences: Record<string, Occurrence[]>
  official_list: Record<string, string>
  cases: Case[]
  case_actions: CaseAction[]
  hard_blocks: HardBlock[]
  cross_alerts: CrossAlert[]
  kill_switches: KillSwitch[]
  release_requests: KillSwitchReleaseRequest[]
  tools: ToolDefinition[]
  grants: ToolGrant[]
  bots: ConsoleBot[]
  metrics: Record<BotId, BotMetrics>
  health_limits: HealthLimits
  model_configs: ModelConfig[]
  limits: PlatformLimits
  evidence: EvidenceChain[]
  traces: Record<string, JobTrace>
  access_log: AccessLogEntry[]
  incidents: Incident[]
  incident_kinds: Record<IncidentKind, IncidentKindConfig>
  bot_errors: BotErrorGroup[]
  recent_jobs: RecentJob[]
}
