import { useQuery } from '@tanstack/react-query'
import { readSession } from '../lib/session'
import { http } from './http'
import type { InvoiceStatus, ProposedAction, Severity } from './types'

export type SourceType = 'email' | 'utility_bill' | 'chat' | 'upload'

export type UntrustedText = {
  text: string
  provenance: 'untrusted'
  source: string
}

export type SourceCounts = {
  all: number
  email: number
  utility_bill: number
  chat: number
  upload: number
}

export type SourceItem = {
  source_id: string
  source_type: SourceType
  source_label: string
  received_at: string | null
  period_label?: string | null
  sender: UntrustedText | null
  title: UntrustedText
  content: UntrustedText | null
  untrusted_notice: string
  invoice_id: string | null
  invoice_number: string | null
  invoice_symbol: string | null
  invoice_status: InvoiceStatus | null
  invoice_severity: Severity | null
  store_id: string | null
  store_name: string | null
  vendor_name: string | null
}

export type MerchantSourcesResponse = {
  items: SourceItem[]
  next_cursor: string | null
  counts: SourceCounts
  truncated?: boolean
  truncation_notice?: string | null
}

export type DigestMoneyCount = {
  count: number
  total_vnd: number | null
}

export type DigestSourceBucket = {
  source: 'email' | 'bill_pay' | 'upload' | 'scenario'
  source_label: string
  count: number
  total_vnd: number | null
}

export type DigestSeverityBucket = {
  severity: 'green' | 'yellow' | 'red' | 'pending'
  label: string
  count: number
  total_vnd: number | null
  share_pct: number
}

export type DigestUpcomingPayment = {
  invoice_id: string
  vendor_name: string
  number: string
  amount_vnd: number | null
  scheduled_for: string | null
  by_mandate: boolean
  store_name: string | null
  severity?: 'green' | 'yellow' | 'red' | null
}

export type DigestPayment = {
  invoice_id: string
  vendor_name: string
  number: string
  amount_vnd: number
  settled_at: string
  source_label: string
}

export type DigestBlockedInvoice = {
  invoice_id: string
  vendor_name: string
  symbol: string
  number: string
  amount_vnd: number | null
  received_on: string
  due_on: string | null
  store_name: string | null
  reason_labels: string[]
}

export type DigestApprovalInvoice = {
  invoice_id: string
  vendor_name: string
  symbol: string
  number: string
  amount_vnd: number | null
  severity: Severity | null
  received_on: string
  due_on: string | null
  store_name: string | null
  reason_labels: string[]
  bulk_eligible: boolean
}

export type DigestDueDay = {
  date: string
  count: number
  total_vnd: number | null
  height_pct: number
}

export type DigestDueVsBalance = {
  window_days: number
  from: string
  to: string
  due: DigestMoneyCount
  undated: DigestMoneyCount
  wallet_balance_vnd: number | null
  wallet_as_of: string | null
  remaining_vnd: number | null
  sufficient: boolean | null
  days: DigestDueDay[]
}

export type DigestMissingAmountCounts = {
  new_today: number
  awaiting_approval: number
  blocked: number
  due_window: number
}

export type DigestSummaryRow = {
  group: string
  label: string
  invoice_count: number | null
  total_vnd: number | null
  total_vnd_label: string
  missing_amount_count: number
}

export type DailyDigest = {
  date: string
  as_of: string
  new_today: DigestMoneyCount
  new_by_source: DigestSourceBucket[]
  by_severity: DigestSeverityBucket[]
  auto_paid_today: DigestMoneyCount
  auto_paid_payments: DigestPayment[]
  upcoming?: DigestMoneyCount
  upcoming_payments?: DigestUpcomingPayment[]
  blocked: DigestMoneyCount
  blocked_invoices: DigestBlockedInvoice[]
  awaiting_approval: DigestMoneyCount
  awaiting_approval_invoices: DigestApprovalInvoice[]
  bulk_eligible: DigestMoneyCount
  bulk_eligible_invoice_ids: string[]
  approval_guidance: string
  can_approve: boolean
  can_bulk_approve: boolean
  due_vs_balance: DigestDueVsBalance
  summary_lines: string[]
  scope_note: string
  suggested_actions: ProposedAction[]
  missing_amount_counts?: DigestMissingAmountCounts | null
  summary_table_rows?: DigestSummaryRow[]
}

export function listSources(params?: { type?: SourceType; limit?: number; cursor?: string }) {
  const qs = new URLSearchParams()
  if (params?.type) qs.set('type', params.type)
  if (params?.limit) qs.set('limit', String(params.limit))
  if (params?.cursor) qs.set('cursor', params.cursor)
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return http<MerchantSourcesResponse>(`/m/sources${suffix}`)
}

export function getDailyDigest(params?: { date?: string; due_days?: number }) {
  const qs = new URLSearchParams()
  if (params?.date) qs.set('date', params.date)
  if (params?.due_days) qs.set('due_days', String(params.due_days))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return http<DailyDigest>(`/m/digest${suffix}`)
}

export function useDailyDigest(date?: string, enabled = true) {
  const user = readSession()?.user.user_id
  return useQuery({
    queryKey: ['digest', user, date ?? 'today'],
    queryFn: () => getDailyDigest(date ? { date } : undefined),
    enabled: !!user && enabled,
    retry: false,
  })
}
