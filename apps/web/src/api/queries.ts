import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { ApiError } from './http'
import { getFindings, getInvoice, listInvoices, listStores, toInvoiceView, toSummary } from './invoices'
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
  const stores = useStores().data ?? []
  const [inv, findings] = useQueries({
    queries: [
      { queryKey: ['invoice', invoiceId], queryFn: () => getInvoice(invoiceId!), enabled: !!invoiceId, retry },
      { queryKey: ['findings', invoiceId], queryFn: () => getFindings(invoiceId!), enabled: !!invoiceId, retry },
    ],
  })
  if (!inv.data || !findings.data) return { invoice: null, summary: null, loading: inv.isPending && !!invoiceId }
  return { invoice: toInvoiceView(inv.data, findings.data), summary: toSummary(inv.data, stores), loading: false }
}

// Tenant SSE (GET /m/events): any invoice or payment change refetches the list and that invoice.
export function useTenantEvents() {
  const qc = useQueryClient()
  useEffect(() => {
    const ctl = new AbortController()
    streamSse('/m/events', ({ data }) => {
      const id = (data as { invoice_id?: string } | null)?.invoice_id
      qc.invalidateQueries({ queryKey: ['invoices'] })
      qc.invalidateQueries({ queryKey: ['approval-queue'] })
      qc.invalidateQueries({ queryKey: ['notifications'] })
      // No invoice_id (e.g. `resync`): refresh every open invoice.
      qc.invalidateQueries({ queryKey: id ? ['invoice', id] : ['invoice'] })
      qc.invalidateQueries({ queryKey: id ? ['findings', id] : ['findings'] })
    }, ctl.signal)
    return () => ctl.abort()
  }, [qc])
}
