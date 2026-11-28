import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { readSession } from '../lib/session'
import type { JobEvent } from '../sandbox/model'
import { ApiError } from './http'
import { getFindings, getInvoice, listInvoices, listStores, toInvoiceView, toSummary } from './invoices'
import { getJob, listInvoiceJobs } from './jobs'
import { listNotifications } from './notifications'
import { streamSse } from './sse'

// A 4xx (unknown id, no access) will not change on retry.
const retry = (n: number, e: Error) => !(e instanceof ApiError && e.status < 500) && n < 3

const useStores = () => useQuery({ queryKey: ['stores'], queryFn: listStores, staleTime: Infinity })

export function useInvoiceSummaries() {
  const stores = useStores().data ?? []
  const { data = [] } = useQuery({ queryKey: ['invoices'], queryFn: listInvoices })
  return data.map((i) => toSummary(i, stores))
}

export function useNotifications() {
  const { data = [] } = useQuery({ queryKey: ['notifications'], queryFn: listNotifications })
  return data
}

// One invoice in the screen-model shape (sandbox Invoice) plus its list summary; null while loading or when not found.
export function useInvoiceView(invoiceId: string | null | undefined) {
  const canReadFindings = readSession()?.user.role !== 'store_manager'
  const stores = useStores().data ?? []
  const [inv, findings] = useQueries({
    queries: [
      { queryKey: ['invoice', invoiceId], queryFn: () => getInvoice(invoiceId!), enabled: !!invoiceId, retry },
      { queryKey: ['findings', invoiceId], queryFn: () => getFindings(invoiceId!), enabled: !!invoiceId && canReadFindings, retry },
    ],
  })
  const visibleFindings = canReadFindings ? findings.data : []
  if (!inv.data || !visibleFindings) {
    const loading = !!invoiceId && !inv.isError && (!canReadFindings || !findings.isError)
      && (inv.isPending || (canReadFindings && findings.isPending))
    return { invoice: null, summary: null, loading, error: inv.error ?? findings.error, invoiceNotFound: inv.error instanceof ApiError && inv.error.status === 404 }
  }
  return { invoice: toInvoiceView(inv.data, visibleFindings), summary: toSummary(inv.data, stores), loading: false }
}

export function useLatestJobId(invoiceId: string) {
  const { data } = useQuery({
    queryKey: ['invoice-jobs', invoiceId],
    queryFn: () => listInvoiceJobs(invoiceId),
    retry,
  })
  return data?.at(-1)?.job_id
}

const jobEvents = new Set<string>(['supervisor.step', 'bot.started', 'bot.tool_called', 'bot.finished', 'bot.failed', 'job.completed'])

export function useJobProgress(jobId: string | undefined) {
  const qc = useQueryClient()
  const { data: job } = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => getJob(jobId!),
    enabled: !!jobId,
    retry,
  })
  const [progress, setProgress] = useState<{ jobId: string; events: JobEvent[] }>()

  useEffect(() => {
    if (!jobId) return
    const ctl = new AbortController()
    streamSse(`/m/jobs/${jobId}/events`, ({ event, data }) => {
      if (ctl.signal.aborted) return
      const payload = data as Omit<JobEvent, 'event' | 'at_ms'> & { invoice_id?: string } | null
      qc.invalidateQueries({ queryKey: ['job', jobId] })
      if (jobEvents.has(event) && typeof payload?.at === 'string') {
        const { at, bot_id, tool_id, severity } = payload
        const entry: JobEvent = { event: event as JobEvent['event'], at, at_ms: Date.parse(at), bot_id, tool_id, severity }
        setProgress((prev) => ({ jobId, events: [...(prev?.jobId === jobId ? prev.events : []), entry] }))
      }
      if (event === 'job.completed') {
        const invoiceId = payload?.invoice_id
        qc.invalidateQueries({ queryKey: ['invoices'] })
        qc.invalidateQueries({ queryKey: invoiceId ? ['invoice', invoiceId] : ['invoice'] })
        qc.invalidateQueries({ queryKey: invoiceId ? ['findings', invoiceId] : ['findings'] })
        ctl.abort()
      }
    }, ctl.signal)
    return () => ctl.abort()
  }, [jobId, qc])

  return { job, events: progress && progress.jobId === jobId ? progress.events : [] }
}

// Tenant SSE (GET /m/events): any invoice or payment change refetches the list and that invoice.
export function useTenantEvents() {
  const qc = useQueryClient()
  useEffect(() => {
    const ctl = new AbortController()
    streamSse('/m/events', ({ event, data }) => {
      const id = (data as { invoice_id?: string } | null)?.invoice_id
      qc.invalidateQueries({ queryKey: ['invoices'] })
      qc.invalidateQueries({ queryKey: ['approval-queue'] })
      qc.invalidateQueries({ queryKey: ['notifications'] })
      // No invoice_id (e.g. `resync`): refresh every open invoice.
      qc.invalidateQueries({ queryKey: id ? ['invoice', id] : ['invoice'] })
      qc.invalidateQueries({ queryKey: id ? ['findings', id] : ['findings'] })
      if (event === 'invoice.status_changed' || event === 'resync') {
        qc.invalidateQueries({ queryKey: id ? ['invoice-jobs', id] : ['invoice-jobs'] })
      }
    }, ctl.signal)
    return () => ctl.abort()
  }, [qc])
}
