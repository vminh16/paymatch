import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { readSession } from '../lib/session'
import type { JobEvent } from '../api/model'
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

// One invoice in the screen-model shape (api/model Invoice) plus its list summary; null while loading or when not found.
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
  if (inv.isError || (canReadFindings && findings.isError) || !inv.data || !visibleFindings) {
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

const jobEvents = new Set<string>(['supervisor.step', 'supervisor.tool_called', 'bot.started', 'bot.tool_called', 'bot.finished', 'bot.failed', 'job.completed'])

export function useJobProgress(jobId: string | undefined, conversationId?: string, terminal = false) {
  const qc = useQueryClient()
  const { data: job } = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => getJob(jobId!),
    enabled: !!jobId,
    retry,
  })
  const [progress, setProgress] = useState<{ jobId: string; events: JobEvent[]; draft: string }>()

  const readJobs = useRef(new Set<string>())
  const finished = terminal || !!job?.status && ['completed', 'failed'].includes(job.status)
  useEffect(() => {
    if (!jobId || (finished && ((!terminal && !conversationId) || readJobs.current.has(jobId)))) return
    const ctl = new AbortController()
    const seen = new Set<string>()
    streamSse(`/m/jobs/${jobId}/events`, ({ event, data, id }) => {
      if (ctl.signal.aborted) return
      if (event === 'resync') {
        seen.clear()
        setProgress({ jobId, events: [], draft: '' })
      } else if (id && seen.has(id)) return
      if (id) seen.add(id)
      const payload = data as Omit<JobEvent, 'event' | 'at_ms'> & { invoice_id?: string } | null
      qc.invalidateQueries({ queryKey: ['job', jobId] })
      if (jobEvents.has(event) && typeof payload?.at === 'string') {
        const { at, bot_id, tool_id, severity } = payload
        const entry: JobEvent = { event: event as JobEvent['event'], at, at_ms: Date.parse(at), bot_id, tool_id, severity }
        setProgress((prev) => ({ jobId, events: [...(prev?.jobId === jobId ? prev.events : []), entry], draft: prev?.jobId === jobId ? prev.draft : '' }))
      }
      if (conversationId && (event === 'job.completed' || event === 'resync')) {
        qc.invalidateQueries({ queryKey: ['conversation', conversationId] })
        qc.invalidateQueries({ queryKey: ['conversations'] })
      }
      if (event === 'resync' && (data as { reason?: string } | null)?.reason === 'scope_changed') {
        ctl.abort()
        return
      }
      if (event === 'answer.delta' && conversationId) {
        const text = (data as { text_delta?: string } | null)?.text_delta
        if (typeof text === 'string') setProgress((prev) => ({ jobId, events: prev?.jobId === jobId ? prev.events : [], draft: (prev?.jobId === jobId ? prev.draft : '') + text }))
      }
      if (event === 'job.completed') {
        readJobs.current.add(jobId)
        const invoiceId = payload?.invoice_id
        qc.invalidateQueries({ queryKey: ['invoices'] })
        qc.invalidateQueries({ queryKey: ['digest'] })
        qc.invalidateQueries({ queryKey: ['sources'] })
        qc.invalidateQueries({ queryKey: invoiceId ? ['invoice', invoiceId] : ['invoice'] })
        qc.invalidateQueries({ queryKey: invoiceId ? ['findings', invoiceId] : ['findings'] })
        ctl.abort()
      }
    }, ctl.signal, undefined, finished)
    return () => ctl.abort()
  }, [jobId, conversationId, qc, finished, terminal])

  return { job, events: progress && progress.jobId === jobId ? progress.events : [], draft: progress && progress.jobId === jobId ? progress.draft : '' }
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
      qc.invalidateQueries({ queryKey: ['digest'] })
      qc.invalidateQueries({ queryKey: ['sources'] })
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
