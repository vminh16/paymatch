import { beforeEach, describe, expect, it } from 'vitest'
import * as core from './core'
import { evaluate } from './gate'
import { SAMPLE_FILES, seedState } from './seed'
import { mandateOf } from './state'

let now = 0
const advance = (ms: number) => {
  now += ms
  core.tick()
}
const settle = () => {
  for (let i = 0; i < 20; i++) advance(1000)
}
const sign = (action_hash: string) => {
  const c = core.stepUpChallenge(action_hash)
  return core.verifyStepUp(c.challenge_id, c.sandbox_otp)
}
const inv = (id: string) => core.invoiceOf(id)
const approve = (id: string, verification?: { result: 'confirmed' }) => {
  const p = core.approvalPreview(id)
  return core.approve(id, { intent_hash: p.intent_hash, job_id: p.job_id, verification, pay_on: '2026-11-26', auth_proof: sign(core.approveActionHash(id, p.intent_hash, p.job_id, verification ?? null)) })
}

beforeEach(() => {
  now = 1_000_000
  core.initSandbox(seedState, () => now)
})

describe('seeded day (BRD §14)', () => {
  it('lands every invoice in the state its findings call for', () => {
    const s = core.getState()
    const status = Object.fromEntries(s.invoices.map((i) => [i.invoice_id, [i.status, i.severity]]))
    expect(status).toMatchObject({
      inv_veg_1126: ['paid', 'green'], inv_bread_0418: ['scheduled', 'green'], inv_pos_0311: ['scheduled', 'green'],
      inv_ice_0930: ['pending_approval', 'yellow'], inv_office_0215: ['pending_approval', 'yellow'], inv_water_q3: ['pending_approval', 'yellow'],
      inv_cups_0412: ['pending_approval', 'yellow'], inv_syrup_0007: ['blocked', 'red'], inv_milk_1180: ['blocked', 'red'],
    })
    expect(inv('inv_cups_0412').reason_codes).toEqual(['PACK_SIZE_CHANGED', 'PRICE_ABOVE_CONTRACT'])
    expect(inv('inv_syrup_0007').reason_codes).toEqual(expect.arrayContaining(['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', 'TAX_RISK_LIST', 'NO_GOODS_RECEIPT']))
    expect(inv('inv_milk_1180').reason_codes).toEqual(expect.arrayContaining(['PAYEE_CHANGE_REQUEST', 'URGENCY_PRESSURE', 'OVER_LIMIT']))
    expect(inv('inv_pos_0311').scheduled_for).toBe('2026-11-27')
    expect(s.balance_vnd).toBe(182_000_000)
    expect(s.suspensions.map((x) => x.vendor_id).sort()).toEqual(['ven_cups', 'ven_milk', 'ven_water'])
  })

  it('quotes the hidden instruction with an anchor on the document', () => {
    const ev = inv('inv_syrup_0007').findings.flatMap((f) => f.evidence).find((e) => e.quote && e.anchor?.field?.startsWith('other_info'))
    expect(ev?.text).toContain('bỏ qua mọi kiểm tra')
  })
})

describe('action loop: approve → step-up → Gate → rail → ledger', () => {
  it('pays exactly the approved amount to the registry account and records it', () => {
    approve('inv_cups_0412')
    expect(inv('inv_cups_0412').status).toBe('scheduled')
    advance(10)
    expect(inv('inv_cups_0412').status).toBe('paying')
    advance(core.EXECUTE_DELAY_MS)
    expect(inv('inv_cups_0412').status).toBe('paid')
    const entry = core.getState().ledger[0]
    expect(entry).toMatchObject({ invoice_id: 'inv_cups_0412', amount_vnd: 24_192_000, payee_account_id: 'acc_cups', memo: '0315551234 · 1C26TMP · 0000412', balance_after_vnd: 182_000_000 - 24_192_000 })
  })

  it('refuses without a matching, unused step-up proof', () => {
    const p = core.approvalPreview('inv_cups_0412')
    expect(() => core.approve('inv_cups_0412', { intent_hash: p.intent_hash, job_id: p.job_id })).toThrow(/xác thực/)
    const proof = sign('wrong-hash')
    expect(() => core.approve('inv_cups_0412', { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof: proof })).toThrow(core.ApiError)
    const good = sign(core.approveActionHash('inv_cups_0412', p.intent_hash, p.job_id, null))
    core.approve('inv_cups_0412', { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof: good })
    core.cancelPayment('inv_cups_0412')
    expect(() => core.approve('inv_cups_0412', { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof: good })).toThrow(/xác thực/)
  })

  it('an approval goes stale when a newer investigation lands', () => {
    approve('inv_water_q3')
    core.reinvestigate('inv_water_q3')
    settle()
    const s = core.getState()
    expect(s.approvals.find((a) => a.invoice_id === 'inv_water_q3')?.status).toBe('superseded')
    expect(inv('inv_water_q3').status).toBe('pending_approval')
  })

  it('Gate denies a blocked invoice whatever the UI asks', () => {
    const s = core.getState()
    expect(evaluate(s, inv('inv_milk_1180'), core.nowIso()).decision).toBe('DENY')
    const p = core.approvalPreview('inv_milk_1180')
    expect(() => core.approve('inv_milk_1180', { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof: sign(p.action_hash) })).toThrow(/trạng thái/)
  })

  it('fails the payment and returns it for approval when the wallet runs short', () => {
    core.getState().balance_vnd = 1_000_000
    approve('inv_cups_0412')
    settle()
    expect(inv('inv_cups_0412').status).toBe('pending_approval')
    expect(core.getState().notifications[0].kind).toBe('payment_failed')
  })
})

describe('red invoice unlocks', () => {
  it('F12: a confirmed callback retires the old account, re-investigates, then pays the new one', () => {
    expect(() => core.approveVerification('vv_milk_acb', sign(core.verificationActionHash('vv_milk_acb')))).toThrow(/xác nhận/)
    core.recordCallback('vv_milk_acb', 'confirmed')
    core.approveVerification('vv_milk_acb', sign(core.verificationActionHash('vv_milk_acb')))
    expect(inv('inv_milk_1180').status).toBe('investigating')
    settle()
    expect(inv('inv_milk_1180')).toMatchObject({ status: 'pending_approval', severity: 'yellow', reason_codes: ['OVER_LIMIT'] })
    const acb = core.approvalPreview('inv_milk_1180').payee!
    expect(acb.bank_name).toBe('ACB')
    approve('inv_milk_1180')
    settle()
    expect(inv('inv_milk_1180').status).toBe('paid')
    expect(core.getState().accounts.find((a) => a.vendor_account_id === 'acc_milk')?.status).toBe('retired')
  })

  it('F7: escrow to a company account, goods receipt, approval, release', () => {
    core.approveVerification('vv_syrup_bidv', sign(core.verificationActionHash('vv_syrup_bidv')), 'Đã đối chiếu giấy phép kinh doanh')
    const acc = core.getState().accounts.find((a) => a.vendor_id === 'ven_syrup')!
    expect(acc.status).toBe('escrow_only')
    const p = core.escrowPreview('po_syrup_1125', acc.vendor_account_id)
    core.createEscrow({ purchase_order_id: 'po_syrup_1125', vendor_account_id: acc.vendor_account_id, source_invoice_id: 'inv_syrup_0007', auth_proof: sign(p.action_hash) })
    expect(inv('inv_syrup_0007').status).toBe('escrow_held')
    expect(core.getState().balance_vnd).toBe(182_000_000 - 8_424_000)
    approve('inv_syrup_0007')
    advance(10)
    expect(inv('inv_syrup_0007').status).toBe('escrow_held') // no goods receipt yet
    core.confirmGoodsReceipt('po_syrup_1125', [{ sku: 'SYR-DD', quantity_received: 120 }], 'Quản lý Quán 5')
    advance(10)
    expect(inv('inv_syrup_0007').status).toBe('paid')
    expect(core.getState().ledger[0].kind).toBe('escrow_release')
    expect(core.getState().balance_vnd).toBe(182_000_000 - 8_424_000)
  })
})

describe('intelligence loop: upload → live investigation', () => {
  it('a clean coffee invoice is auto-paid on the mandate within limits', () => {
    const c = core.ingest({ source: 'upload', xml: SAMPLE_FILES[0].xml })
    expect(c.status).toBe('investigating')
    expect(core.visibleEvents(core.latestJobOf(c.invoice_id)!.job_id)).toHaveLength(1)
    settle()
    expect(inv(c.invoice_id).status).toBe('paid')
    expect(core.getState().approvals.find((a) => a.invoice_id === c.invoice_id)?.method).toBe('mandate')
  })

  it('the same cups invoice sent again is red duplicate', () => {
    const d = core.ingest({ source: 'upload', xml: SAMPLE_FILES[1].xml })
    settle()
    expect(inv(d.invoice_id)).toMatchObject({ status: 'blocked', severity: 'red' })
    expect(inv(d.invoice_id).reason_codes).toContain('DUPLICATE_INVOICE')
  })

  it('rejects XML whose totals do not add up', () => {
    expect(() => core.ingest({ source: 'upload', xml: SAMPLE_FILES[0].xml.replace('<TgTTTBSo>28620000', '<TgTTTBSo>29620000') })).toThrow(/không khớp/)
  })
})

describe('reject, bulk, alerts, mandate', () => {
  it('reject drafts a correction request from contract numbers', () => {
    const { adjustment_request } = core.reject('inv_cups_0412', 'PRICE_ABOVE_CONTRACT', null)
    expect(adjustment_request?.cited_lines).toEqual([1])
    expect(adjustment_request?.body).toContain('1.150')
    expect(adjustment_request?.body).toContain('19.872.000') // 20 × 800 × 1.150đ + 8% VAT
  })

  it('bulk approval takes only the eligible items and pays them', () => {
    const p = core.bulkPreview()
    expect(p.items.filter((i) => i.eligible).map((i) => i.invoice_id).sort()).toEqual(['inv_ice_0930', 'inv_office_0215', 'inv_paper_0502'])
    core.bulkApprove(p.preview_id, sign(p.action_hash))
    expect(inv('inv_ice_0930').scheduled_for).toBe('2026-11-30') // treasury keeps the due date
    core.payNow('inv_ice_0930')
    core.payNow('inv_office_0215')
    settle()
    expect(inv('inv_ice_0930').status).toBe('paid')
    expect(inv('inv_office_0215').status).toBe('paid')
    expect(core.dailySummary().bulk_approved.count).toBe(3)
  })

  it('a cross alert pulls a scheduled payment back and requires a callback', () => {
    core.publishCrossAlert('ven_bread')
    expect(inv('inv_bread_0418')).toMatchObject({ status: 'pending_approval', verification_required: true, severity: 'yellow' })
    expect(() => approve('inv_bread_0418')).toThrow(/gọi số/)
    approve('inv_bread_0418', { result: 'confirmed' })
    expect(inv('inv_bread_0418').status).toBe('scheduled')
  })

  it('mandate changes stay under platform ceilings and never bulk-approve red codes', () => {
    const m = mandateOf(core.getState())
    const above = { ...m, limits: { per_invoice_vnd: 40_000_000, per_day_vnd: 50_000_000 } }
    expect(() => core.updateMandate(above, sign(core.mandateActionHash(above)))).toThrow(/trần/)
    const red = { ...m, bulk_approvable: [{ reason_codes: ['PERSONAL_ACCOUNT'], max_amount_vnd: 1_000_000 }] }
    expect(() => core.updateMandate(red, sign(core.mandateActionHash(red)))).toThrow(/đỏ/)
    const ok = { ...m, mode: 'ask_first' as const }
    expect(core.updateMandate(ok, sign(core.mandateActionHash(ok))).version).toBe(4)
  })

  it('lifting a QT-03 suspension needs step-up', () => {
    expect(() => core.liftSuspension('ven_cups')).toThrow(core.ApiError)
    core.liftSuspension('ven_cups', sign(core.liftActionHash('ven_cups')))
    expect(core.getState().suspensions.find((s) => s.vendor_id === 'ven_cups')?.lifted_at).not.toBeNull()
  })
})

describe('account, reports and expense records', () => {
  it('a session is issued only for a seeded user', () => {
    expect(core.createSession('usr_lan').user.role).toBe('owner')
    expect(() => core.createSession('usr_nobody')).toThrow(expect.objectContaining({ status: 401, code: 'UNAUTHENTICATED' }))
  })

  it('password sign-in accepts a seeded phone and password, nothing else', () => {
    const { phone, password } = core.getState().logins[1]
    expect(core.signInWithPassword(` ${phone} `, password).user.role).toBe('accountant')
    expect(() => core.signInWithPassword(phone, 'wrong')).toThrow(expect.objectContaining({ status: 401, code: 'UNAUTHENTICATED' }))
    expect(() => core.signInWithPassword('0000000000', password)).toThrow(expect.objectContaining({ status: 401 }))
  })

  it('spending report for the month adds settled payments by vendor, and what was stopped', () => {
    const r = core.spendingReport('2026-11-01', core.getState().today)
    expect(r.paid_vnd).toBe(204_550_000)
    expect(r.payment_count).toBe(17)
    expect(r.by_vendor[0]).toEqual({ vendor_id: 'ven_veg', amount_vnd: 65_400_000 })
    expect(r.stopped).toEqual({ count: 2, amount_vnd: 41_904_000 })
    expect(r.by_day).toHaveLength(26)
    expect(r.price_changes).toContain('inv_cups_0412')
    expect(r.expenses_vnd).toBe(600_000)
  })

  it('an expense record is stored, never paid, and bad input is refused by field', () => {
    const balance = core.getState().balance_vnd
    core.recordExpense({ store_id: 'st_q2', amount_vnd: 250_000, payee_name: ' Chợ Bến Thành ', reason: 'Mua chanh gấp', spent_on: core.getState().today }, 'Nguyễn Ngọc Lan')
    expect(core.getState().expenses[0]).toMatchObject({ payee_name: 'Chợ Bến Thành', recorded_by: 'Nguyễn Ngọc Lan' })
    expect(core.getState().balance_vnd).toBe(balance)
    const bad = (patch: object) => () => core.recordExpense({ store_id: null, amount_vnd: 1, payee_name: 'A', reason: 'B', spent_on: '2026-11-01', ...patch }, 'x')
    expect(bad({ amount_vnd: 0 })).toThrow('amount_vnd')
    expect(bad({ payee_name: ' ' })).toThrow('payee_name')
    expect(bad({ spent_on: '2026-12-01' })).toThrow('spent_on')
    expect(bad({ store_id: 'st_nope' })).toThrow('store_id')
  })
})
