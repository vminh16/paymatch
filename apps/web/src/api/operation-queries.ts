import { useQueries, useQuery } from '@tanstack/react-query'
import { readSession } from '../lib/session'
import { getApprovalQueue, getMandate, getPlatformLimits, getSuspensions, getVendors } from './operations'

export function useMandateData() {
  const enabled = ['owner', 'accountant'].includes(readSession()?.user.role ?? '')
  const queries = useQueries({ queries: [
    { queryKey: ['mandate'], queryFn: getMandate, enabled, retry: false },
    { queryKey: ['platform-limits'], queryFn: getPlatformLimits, enabled, retry: false },
    { queryKey: ['vendors'], queryFn: getVendors, enabled, retry: false },
    { queryKey: ['auto-pay-suspensions'], queryFn: getSuspensions, enabled, retry: false },
  ] })
  const [mandate, platform, vendors, suspensions] = queries
  return {
    enabled,
    loading: queries.some((q) => q.isPending),
    error: queries.find((q) => q.error)?.error,
    mandate: mandate.data, platform: platform.data, vendors: vendors.data, suspensions: suspensions.data,
    refetch: () => Promise.all(queries.map((q) => q.refetch())),
  }
}
export function useApprovalQueue(ownerOnly = false) {
  const role = readSession()?.user.role
  return useQuery({ queryKey: ['approval-queue'], queryFn: getApprovalQueue, enabled: ownerOnly ? role === 'owner' : role === 'owner' || role === 'accountant', retry: false })
}
