import { http } from './http'
import type { Severity } from './types'

export type ApiJob = {
  status?: 'queued' | 'running' | 'completed' | 'failed'
  job_id: string
  bot_states: {
    bot_id: string
    state: 'pending' | 'running' | 'done' | 'failed' | 'timeout'
    severity: Severity | null
  }[]
}

export const listInvoiceJobs = (invoiceId: string) => http<ApiJob[]>(`/m/invoices/${invoiceId}/jobs`)
export const getJob = (jobId: string) => http<ApiJob>(`/m/jobs/${jobId}`)
