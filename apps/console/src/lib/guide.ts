import type { Alert, BotErrorKind, BotMetrics, HealthLimits, Incident, IncidentEvent, IncidentKind, KillSwitch, PlaybookStep } from '../sandbox/model'

// Which bot metrics are past the display threshold. Shown as "needs a look"; nothing is switched off automatically.
export type HealthIssue = { metric: keyof HealthLimits; label: string; value: number; limit: number }
const METRIC_LABEL: Record<keyof HealthLimits, string> = { timeout_rate: 'Quá thời gian', invalid_output_rate: 'Kết quả sai định dạng', false_alarm_rate: 'Báo nhầm' }

export function healthIssues(m: BotMetrics, limits: HealthLimits): HealthIssue[] {
  return (Object.keys(limits) as (keyof HealthLimits)[])
    .map((metric) => ({ metric, label: METRIC_LABEL[metric], value: m[metric] ?? 0, limit: limits[metric] }))
    .filter((x) => x.value > x.limit)
}
export const metricLabel = (k: keyof HealthLimits) => METRIC_LABEL[k]

// A suggested next step for an alert, so an analyst is never left wondering what the console expects.
export type NextStep = 'kill_indicator' | 'cross_alert' | 'case_hard_block' | 'review'
// `killed`: every indicator of the alert already has an engaged kill switch, so stopping it again is not the next step.
export function nextStep(a: Alert, killed = false): NextStep {
  if (a.source === 'rail') return killed ? 'review' : 'kill_indicator'
  if (a.source === 'simo') return 'case_hard_block'
  return a.source_tenant_count >= 2 ? 'cross_alert' : 'review'
}
export const NEXT_STEP: Record<NextStep, { title: string; why: string }> = {
  kill_indicator: { title: 'Ngắt khẩn cấp dấu hiệu này', why: 'Kênh thanh toán báo dấu hiệu bị dùng sai ngay lúc này; ngắt trước, xác minh sau. Gỡ cần trưởng nhóm thứ hai duyệt.' },
  cross_alert: { title: 'Phát cảnh báo chéo', why: 'Cùng dấu hiệu xuất hiện ở nhiều cửa hàng. Cảnh báo chéo chỉ kéo hóa đơn chưa chi về vàng, bắt buộc xác minh; không chặn tiền.' },
  case_hard_block: { title: 'Mở case và đề xuất chặn cứng', why: 'Dấu hiệu nằm trong danh sách chính thức. Chặn cứng cần trưởng nhóm thứ hai duyệt.' },
  review: { title: 'Nhận xử lý và theo dõi', why: 'Mới thấy ở một cửa hàng. Theo dõi thêm, hoặc bỏ qua kèm ghi chú nếu là báo nhầm.' },
}

// ---------- incidents: which playbook steps are done, computed from the record so nobody ticks boxes by hand ----------
export function stepDone(step: PlaybookStep, inc: Incident, killSwitches: KillSwitch[]): boolean {
  const scopes = inc.timeline.filter((e) => e.kind === 'kill_switch').map((e) => killSwitches.find((k) => k.kill_switch_id === e.ref)?.scope)
  const has = (kind: IncidentEvent['kind']) => inc.timeline.some((e) => e.kind === kind)
  switch (step) {
    case 'safe_mode': return scopes.includes('auto_pay_global')
    case 'kill_bot': return scopes.includes('bot')
    case 'kill_tool': return scopes.includes('tool')
    case 'fallback_model': return has('model_switch')
    case 'rollback': return has('rollback')
    case 'recheck': return inc.rechecked_at !== null
    case 'mitigate': return inc.status !== 'investigating'
    case 'resolve': return inc.status === 'resolved' || inc.status === 'closed'
    case 'postmortem': return inc.postmortem !== null
  }
}

// Suggested kind when an incident is opened from a bot error row; the analyst can change it.
export const ERROR_TO_KIND: Record<BotErrorKind, IncidentKind> = { timeout: 'tool_outage', tool_error: 'tool_outage', invalid_output: 'model_failure', guardrail_block: 'prompt_injection' }
