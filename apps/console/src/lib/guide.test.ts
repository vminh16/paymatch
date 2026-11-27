import { describe, expect, it } from 'vitest'
import type { Alert, BotMetrics } from '../sandbox/model'
import { healthIssues, nextStep } from './guide'

const limits = { timeout_rate: 0.05, invalid_output_rate: 0.03, false_alarm_rate: 0.2 }
const m = (over: Partial<BotMetrics>): BotMetrics => ({ window_days: 7, jobs: 100, findings_by_severity: { green: 90, yellow: 9, red: 1 }, timeout_rate: 0, invalid_output_rate: 0, false_alarm_rate: null, ...over })
const alert = (over: Partial<Alert>): Alert => ({ alert_id: 'a', indicator_ids: [], reason_codes: [], source: 'finding', source_tenant_count: 1, status: 'open', assignee: null, created_at: '', ...over })

describe('bot health', () => {
  it('flags only metrics above their limit, and treats unknown false alarms as fine', () => {
    expect(healthIssues(m({ timeout_rate: 0.07 }), limits).map((i) => i.metric)).toEqual(['timeout_rate'])
    expect(healthIssues(m({ timeout_rate: 0.05, false_alarm_rate: null }), limits)).toEqual([])
  })
})

describe('next step for an alert', () => {
  it('follows the source and how many stores saw it', () => {
    expect(nextStep(alert({ source: 'rail' }))).toBe('kill_indicator')
    expect(nextStep(alert({ source: 'simo' }))).toBe('case_hard_block')
    expect(nextStep(alert({ source_tenant_count: 3 }))).toBe('cross_alert')
    expect(nextStep(alert({}))).toBe('review')
  })
})

describe('next step for an alert whose indicator is already stopped', () => {
  it('does not suggest stopping it again', () => {
    const rail = { alert_id: 'a', indicator_ids: ['i'], reason_codes: [], source: 'rail' as const, source_tenant_count: 1, status: 'open' as const, assignee: null, created_at: '' }
    expect(nextStep(rail)).toBe('kill_indicator')
    expect(nextStep(rail, true)).toBe('review')
  })
})
