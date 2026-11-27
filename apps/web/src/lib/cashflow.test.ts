import { describe, expect, it } from 'vitest'
import type { InvoiceSummary } from '../api/types'
import { dueByDay } from './cashflow'

const inv = (id: string, due_on: string | null, total_vnd: number | null, status: InvoiceSummary['status'] = 'pending_approval'): InvoiceSummary => ({
  invoice_id: id, store_name: 'Quán 1', vendor_name: 'NCC', symbol: 'X', number: id, total_vnd, status, severity: 'green', reason_codes: [], due_on, updated_at: '',
})

describe('dueByDay', () => {
  const invoices = [
    inv('late', '2026-11-20', 1_000),
    inv('today', '2026-11-26', 2_000),
    inv('tomorrow', '2026-11-27', 5_000),
    inv('paid', '2026-11-27', 9_000, 'paid'),
    inv('far', '2026-12-10', 7_000),
    inv('no_total', '2026-11-27', null),
    inv('no_due', null, 3_000),
  ]
  const days = dueByDay(invoices, '2026-11-26', 7)

  it('returns one entry per day, crossing the month end', () => {
    expect(days.map((d) => d.date)).toEqual(['2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02'])
  })
  it('counts overdue invoices on the first day', () => expect(days[0].total_vnd).toBe(3_000))
  it('skips paid invoices and ones without amount or due date', () => expect(days[1].invoices.map((i) => i.invoice_id)).toEqual(['tomorrow']))
  it('leaves out invoices beyond the window', () => expect(days.reduce((s, d) => s + d.total_vnd, 0)).toBe(8_000))
})
