import { http } from './http'
import type { InvoiceStatus, Severity } from './types'
import type { ApiJob } from './jobs'

export type AnalysisRow = {
  invoice_id: string; job_id: string; vendor_name: string; total_vnd: number | null
  source_label: string; status: InvoiceStatus; severity: Severity | null
  job_status: string; bot_states: ApiJob['bot_states']; reason: string; reason_labels?: string[]
  auto_paid_vnd: number | null; primary_action: string
}
export type AnalysisBatch = { batch_id: string; created_at: string; total_count: number; completed_count: number; bulk_candidate_invoice_ids: string[]; rows: AnalysisRow[] }
export type ConversationAnalysis = {
  proposal: { invoice_ids: string[]; count: number; total_vnd: number; unknown_amount_count: number; source_labels: string[]; summary: string; label: string } | null
  batches: AnalysisBatch[]
}
export const analysisPath = (id: string) => `/m/conversations/${encodeURIComponent(id)}/analysis`
export const getAnalysis = (id: string) => http<ConversationAnalysis>(analysisPath(id))
export const startAnalysis = (id: string, key: string) => http<AnalysisBatch>(analysisPath(id), { body: {}, headers: { 'Idempotency-Key': key } })
