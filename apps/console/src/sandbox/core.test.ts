import { beforeEach, describe, expect, it } from 'vitest'
import * as core from './core'
import { seedState } from './seed'

const who = (id: string) => core.getState().staff.find((s) => s.staff_id === id)!
const an = () => who('stf_ra') // risk analyst only
const binh = () => who('stf_binh') // risk lead
const dung = () => who('stf_dung') // support
const huy = () => who('stf_huy') // platform admin

// The demo seeds two accounts; role boundaries are tested with single-role staff added here.
beforeEach(() => {
  core.initConsole(seedState)
  core.getState().staff.push(
    { staff_id: 'stf_chi', name: 'Ngô Mai Chi', roles: ['risk_lead'] },
    { staff_id: 'stf_dung', name: 'Vũ Thảo Dung', roles: ['support_agent'] },
    { staff_id: 'stf_huy', name: 'Lý Quốc Huy', roles: ['platform_admin'] },
    { staff_id: 'stf_ra', name: 'Trần Văn Ra', roles: ['risk_analyst'] },
  )
})
const err = (code: string) => expect.objectContaining({ code })

describe('maker-checker', () => {
  it('a kill switch engages with one person but releases only with a second risk lead', () => {
    const k = core.engageKillSwitch(an(), 'tenant', 'tnt_may', 'Nghi chiếm tài khoản')
    const r = core.requestRelease(an(), k.kill_switch_id, 'Đã xác minh chủ tài khoản')
    expect(() => core.approveRelease(an(), r.request_id)).toThrow(err('ROLE_NOT_ALLOWED'))
    core.approveRelease(binh(), r.request_id)
    expect(core.activeKillSwitch('tenant', 'tnt_may')).toBeNull()
  })

  it('a risk lead cannot approve their own release request', () => {
    const k = core.engageKillSwitch(binh(), 'bot', 'tax', 'Bot thuế quá thời gian hàng loạt')
    const r = core.requestRelease(binh(), k.kill_switch_id, 'Cổng HĐĐT đã ổn')
    expect(() => core.approveRelease(binh(), r.request_id)).toThrow(err('MAKER_CHECKER_VIOLATION'))
    expect(core.activeKillSwitch('bot', 'tax')).not.toBeNull()
  })

  it('a hard block applies only after a different risk lead approves it', () => {
    const before = core.getState().hard_blocks.length
    expect(() => core.approveCaseAction(an(), 'cac_102')).toThrow(err('ROLE_NOT_ALLOWED'))
    core.approveCaseAction(binh(), 'cac_102')
    expect(core.getState().hard_blocks).toHaveLength(before + 1)
  })

  it('a hard block must name indicators on the official list', () => {
    expect(() => core.addCaseAction(an(), 'case_031', 'propose_hard_block', { indicator_ids: ['ind_phone_7741'], list_ref: 'x' })).toThrow(
      expect.objectContaining({ status: 422, detail: 'NOT_ON_OFFICIAL_LIST' }),
    )
  })
})

describe('evidence lookup', () => {
  it('needs a ticket and logs every attempt, including refusals', () => {
    const log = () => core.getState().access_log.length
    const n = log()
    expect(() => core.lookupEvidence(dung(), '', { payment_intent_id: 'pi_milk_1126' })).toThrow(err('TICKET_REQUIRED'))
    expect(() => core.lookupEvidence(an(), 'CS-20261127-0001', { payment_intent_id: 'pi_milk_1126' })).toThrow(err('ROLE_NOT_ALLOWED'))
    const chain = core.lookupEvidence(dung(), 'CS-20261127-0001', { rail_txn_id: 'MOMO70000412' })
    expect(chain.invoice.payee_account).toMatch(/•/)
    expect(log()).toBe(n + 3)
    expect(core.getState().access_log[0]).toMatchObject({ staff_id: 'stf_dung', ticket_id: 'CS-20261127-0001', outcome: 'ok' })
  })

  it('finds a chain by invoice reference', () => {
    expect(core.lookupEvidence(dung(), 'CS-20261127-0002', { invoice_ref: '0312345678:1C26TSD:0000981' }).job_id).toBe('job_milk_1126')
  })
})

describe('roles and platform', () => {
  it('support staff cannot engage a kill switch; platform admin manages tool grants', () => {
    expect(() => core.engageKillSwitch(dung(), 'auto_pay_global', null, 'x')).toThrow(err('ROLE_NOT_ALLOWED'))
    const g = core.getState().grants.find((x) => x.tenant_id === 'tnt_may' && x.tool_id === 'momo_revenue')!
    expect(() => core.revokeGrant(an(), g.grant_id, 'x')).toThrow(err('ROLE_NOT_ALLOWED'))
    core.revokeGrant(huy(), g.grant_id, 'Chuỗi đóng quán')
    expect(g.status).toBe('revoked')
    core.grantTool(huy(), 'tnt_may', 'momo_revenue')
    expect(core.getState().grants.filter((x) => x.tenant_id === 'tnt_may' && x.tool_id === 'momo_revenue' && x.status === 'active')).toHaveLength(1)
  })

  it('model config edits need the current ETag', () => {
    const m = core.getState().model_configs[0]
    expect(() => core.patchModelConfig(huy(), 'bot', { timeout_s: 25 }, 'W/"stale"')).toThrow(err('PRECONDITION_FAILED'))
    core.patchModelConfig(huy(), 'bot', { timeout_s: 25 }, m.etag)
    expect(core.getState().model_configs[0].timeout_s).toBe(25)
  })

  it('publishing a cross-alert escalates the alert and counts affected invoices', () => {
    const x = core.publishCrossAlert(an(), 'alt_0409', ['ind_phone_7741'], ['PAYEE_CHANGE_REQUEST'], 'Cùng SĐT đòi đổi TK ở 3 chuỗi')
    expect(x.affected_invoice_count).toBe(3)
    expect(core.getState().alerts.find((a) => a.alert_id === 'alt_0409')!.status).toBe('escalated')
  })
})

describe('agent incidents', () => {
  const chi = () => who('stf_chi') // second risk lead
  const open = () => core.openIncident(an(), { kind: 'prompt_injection', severity: 'sev1', title: 'Thư có lệnh ẩn lái bot', bot_ids: ['fraud-control'], tool_ids: ['inbox'], window_from: '2026-11-27T09:00:00+07:00' })

  it('cannot be opened below the severity floor of its kind', () => {
    expect(() => core.openIncident(an(), { kind: 'wrong_payment', severity: 'sev2', title: 'Chi nhầm', bot_ids: ['treasury'], tool_ids: [], window_from: '2026-11-27T08:00:00+07:00' }))
      .toThrow(expect.objectContaining({ code: 'VALIDATION_FAILED', detail: 'SEVERITY_BELOW_FLOOR' }))
  })

  it('links containment to the incident timeline', () => {
    const inc = open()
    const k = core.engageKillSwitch(an(), 'tool', 'inbox', 'Chặn thư nguồn ngoài', inc.incident_id)
    expect(k.incident_id).toBe(inc.incident_id)
    expect(core.getState().incidents[0].timeline.at(-1)).toMatchObject({ kind: 'kill_switch', ref: k.kill_switch_id })
  })

  it('counts the blast radius in the error window and rechecks only unpaid invoices', () => {
    const inc = open()
    const before = core.incidentImpact(inc.incident_id)
    expect(before.jobs).toBe(before.unpaid_invoices + before.paid.count)
    expect(before.jobs).toBeGreaterThan(0)
    core.recheckIncident(an(), inc.incident_id, 'Xem có hóa đơn bị lái')
    const rechecked = core.getState().recent_jobs.filter((j) => j.rechecking)
    expect(rechecked).toHaveLength(before.unpaid_invoices)
    expect(rechecked.every((j) => j.paid_vnd === null && j.at >= inc.window_from)).toBe(true)
    expect(core.getState().incidents[0].rechecked_at).not.toBeNull()
  })

  it('rolls a bot back only to a version that ran before, and only as platform admin', () => {
    const inc = open()
    expect(() => core.rollbackBot(an(), 'fraud-control', 3, 'Bỏ bước đọc hộp thư', inc.incident_id)).toThrow(err('ROLE_NOT_ALLOWED'))
    expect(() => core.rollbackBot(huy(), 'fraud-control', 9, 'x', inc.incident_id)).toThrow(err('VALIDATION_FAILED'))
    core.rollbackBot(huy(), 'fraud-control', 3, 'Bỏ bước đọc hộp thư', inc.incident_id)
    expect(core.getState().bots.find((b) => b.bot_id === 'fraud-control')!.active_version).toBe(3)
  })

  it('closes only with a postmortem approved by a risk lead other than the commander', () => {
    const inc = core.openIncident(binh(), { kind: 'tool_outage', severity: 'sev2', title: 'Cổng thuế lỗi', bot_ids: ['tax'], tool_ids: ['einvoice_portal'], window_from: '2026-11-27T08:10:00+07:00' })
    const id = inc.incident_id
    expect(() => core.setIncidentStatus(an(), id, 'resolved', 'x')).toThrow(err('ROLE_NOT_ALLOWED'))
    core.setIncidentStatus(binh(), id, 'resolved', 'Cổng đã ổn')
    expect(() => core.closeIncident(chi(), id)).toThrow(err('INVALID_STATE'))
    core.savePostmortem(binh(), id, { summary: 's', root_cause: 'r', follow_ups: ['f'], regression_case: 'eval/tax/portal-504' })
    expect(() => core.closeIncident(binh(), id)).toThrow(err('MAKER_CHECKER_VIOLATION'))
    core.closeIncident(chi(), id)
    expect(core.getState().incidents[0].status).toBe('closed')
    expect(() => core.addIncidentNote(binh(), id, 'muộn')).toThrow(err('INVALID_STATE'))
  })

  it('support staff cannot open an incident', () => {
    expect(() => core.openIncident(dung(), { kind: 'quality_drift', severity: 'sev3', title: 'x', bot_ids: ['tax'], tool_ids: [], window_from: '2026-11-27T08:00:00+07:00' })).toThrow(err('ROLE_NOT_ALLOWED'))
  })
})

describe('incident close keeps containment honest', () => {
  it('refuses to close while a kill switch engaged for the incident is still on', () => {
    const chi = who('stf_chi')
    const inc = core.openIncident(binh(), { kind: 'tool_outage', severity: 'sev2', title: 'Cổng thuế lỗi', bot_ids: ['tax'], tool_ids: ['einvoice_portal'], window_from: '2026-11-27T08:10:00+07:00' })
    const k = core.engageKillSwitch(binh(), 'tool', 'einvoice_portal', 'Cổng thuế 504', inc.incident_id)
    core.setIncidentStatus(binh(), inc.incident_id, 'resolved', 'Cổng đã ổn')
    core.savePostmortem(binh(), inc.incident_id, { summary: 's', root_cause: 'r', follow_ups: [], regression_case: 'eval/tax/portal-504' })
    expect(() => core.closeIncident(chi, inc.incident_id)).toThrow(expect.objectContaining({ code: 'INVALID_STATE', detail: 'kill_switches_engaged' }))
    core.approveRelease(chi, core.requestRelease(binh(), k.kill_switch_id, 'Cổng ổn định 30 phút').request_id)
    core.closeIncident(chi, inc.incident_id)
    expect(core.getState().incidents[0].status).toBe('closed')
  })

  it('stamps actions after the seeded morning, so timelines stay in order', () => {
    expect(core.nowIso() >= '2026-11-27T10:00:00+07:00').toBe(true)
  })
})
