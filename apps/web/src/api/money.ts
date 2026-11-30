import { useQuery } from '@tanstack/react-query'
import { readSession } from '../lib/session'
import { http } from './http'
import type { ApiInvoiceSummary } from './invoices'

export type MoneyCount = { count: number; total_vnd: number | null }
export type Payment = { channel?: 'bank_transfer' | 'virtual_card' | 'escrow' | null; rail_txn_id?: string | null; transfer_memo?: string | null; invoice_id: string; number: string | null; vendor_name: string; amount_vnd: number; paid_on: string; settled_at: string; source: 'gate' | 'prior_payable'; source_label: string }
export type MoneyInvoice = { due_on?: string | null; invoice_id: string; vendor_name: string; number: string; received_on: string; amount_vnd: number | null }
export type History = { payments: Payment[]; total_vnd: number; gate_total_vnd: number; prior_payables_total_vnd: number; scope_note: string }
export type Statistics = History & { pending: MoneyCount; blocked: MoneyCount; pending_invoices: MoneyInvoice[]; blocked_invoices: MoneyInvoice[]; rejected: MoneyCount; rejected_invoices: MoneyInvoice[]; by_vendor: { vendor_name: string; amount_vnd: number; share_pct: number; invoice_count: number }[]; by_day: { date: string; amount_vnd: number; height_pct: number; invoice_count: number }[] }
export type Daily = { auto_paid_payments: Payment[]; approved_invoices: (MoneyInvoice & { method_label: string; approved_at: string })[]; date: string; auto_paid: MoneyCount; bulk_approved: MoneyCount; single_approved: MoneyCount; pending: MoneyCount; blocked_count: number; failed_payments: ApiInvoiceSummary[]; payments: Payment[]; pending_invoices: MoneyInvoice[]; blocked_invoices: MoneyInvoice[] }
export type ExpenseInput = { store_id: string | null; amount_vnd: number; payee_name: string; reason: string; spent_on: string }
export type Expense = ExpenseInput & { expense_id: string; store_name: string | null; recorded_by: string; created_at: string }
export type Expenses = { items: Expense[]; month_total_vnd: number; next_cursor: null }
export const canReadMoney = () => ['owner', 'accountant'].includes(readSession()?.user.role ?? '')
export function useMoney<T>(path: string, enabled = true) {
  const user = readSession()?.user.user_id
  return useQuery({ queryKey: ['money', user, path], queryFn: () => http<T>(path), enabled: canReadMoney() && enabled, retry: false })
}
export const recordExpense = (body: ExpenseInput, key: string) => http<Expense>('/m/expense-records', { method: 'POST', body, headers: { 'Idempotency-Key': key } })
export type BusinessClock = { today: string; now: string; money_max_range_days: number }
export function useBusinessClock(enabled = true) {
  const user = readSession()?.user.user_id
  return useQuery({ queryKey: ['business-clock', user], queryFn: () => http<BusinessClock>('/m/business-clock'), enabled: !!readSession() && enabled, retry: false })
}
export const vietnamDate = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value.slice(8, 10)}/${value.slice(5, 7)}/${value.slice(0, 4)}` : new Date(value).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })

export type CashFlow = { balance_vnd: number; as_of: string; due: MoneyCount; remaining_vnd: number | null; days: { date: string; due: MoneyCount; invoices: MoneyInvoice[] }[]; blocked: MoneyCount; blocked_invoices: MoneyInvoice[]; undated: MoneyCount; undated_invoices: MoneyInvoice[]; scope_note: string }
export type Budget = { date: string; as_of: string; auto_pay_limit_vnd: number; auto_pay_used_vnd: number; auto_pay_reserved_vnd: number; auto_pay_remaining_vnd: number }
export type PriceTrends = { comparison_note: string; from: string; to: string; series: { item_name: string; vendor_name: string; base_unit: string; latest_month: string | null; previous_month: string | null; change_vs_previous_pct: string | null; latest_vs_contract_pct: string | null; contract_unit_price: string; points: { month: string; avg_unit_price: string }[] }[] }
