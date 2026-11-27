import type { InvoiceStatus, InvoiceSummary } from '../api/types'

// Money for these has already left (or is held aside), so they are not upcoming outflow.
const SETTLED = new Set<InvoiceStatus>(['paid', 'rejected', 'escrow_held'])

export type DayDue = { date: string; total_vnd: number; invoices: InvoiceSummary[] }

const addDays = (date: string, n: number) => new Date(Date.parse(`${date}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10)

// Unpaid invoices grouped by due date for the next `days` days; anything overdue counts on day one.
export function dueByDay(invoices: InvoiceSummary[], today: string, days: number): DayDue[] {
  const open = invoices.filter((i) => i.due_on && i.total_vnd !== null && !SETTLED.has(i.status))
  return Array.from({ length: days }, (_, n) => {
    const date = addDays(today, n)
    const due = open.filter((i) => (n === 0 ? i.due_on! <= date : i.due_on === date))
    return { date, total_vnd: due.reduce((sum, i) => sum + i.total_vnd!, 0), invoices: due }
  })
}
