export interface PlatformTenant { tenant_id: string; name: string; created_at: string; mandate_mode: 'review_only' | 'ask_first' | 'auto_pay' | null }
export interface PlatformStore { store_id: string; name: string; address: string }
export interface PlatformTool { tool_id: string; description: string; granted_tenant_count: number }
export interface PlatformGrant { grant_id: string; tenant_id: string; tool_id: string; status: 'active' | 'revoked'; version: number; created_at: string; required_bot_ids: string[] }
export interface PlatformBot { bot_id: string; name: string | null; active_version: number | null; enabled: boolean; archived: boolean; tenant_bot_count: number | null }
export interface PlatformMetrics { window_days: number; jobs: number; findings_by_severity: { green: number; yellow: number; red: number }; timeout_rate: number | null; invalid_output_rate: number | null; false_alarm_rate: number | null }
export interface PlatformModel { purpose: 'bot' | 'brief'; primary_model: string; fallback_model: string; max_tokens: number; timeout_s: number }
export interface PlatformPolicies { platform_limits: { auto_pay_per_invoice_vnd: number; auto_pay_per_day_vnd: number; updated_at: string }; kill_switches: { policy_id: string; scope: string; status: 'engaged'; engaged_at: string | null }[] }
