import type { Severity } from '../api/types'

// Reason-code table (docs/03-agents/agent-runtime.md §5a): code applies the floor whatever a bot reports.
const RED = new Set([
  'DUPLICATE_INVOICE', 'PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', 'OFFICIAL_FRAUD_LIST',
  'TAX_RISK_LIST', 'MST_INACTIVE', 'INVOICE_NOT_FOUND_ON_PORTAL',
])
// QT-03: any of these pulls the invoice and its vendor out of auto-pay.
export const QT03 = new Set([
  'PAYEE_CHANGE_REQUEST', 'PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM', 'DUPLICATE_INVOICE',
  'TAX_RISK_LIST', 'HIDDEN_INSTRUCTION', 'UTILITY_OUT_OF_RANGE', 'CROSS_ALERT_HIT', 'OFFICIAL_FRAUD_LIST',
])
export const isRedCode = (code: string) => RED.has(code)

const RANK: Record<Severity, number> = { green: 0, yellow: 1, red: 2 }
export const maxSeverity = (list: Severity[]): Severity => list.reduce<Severity>((a, b) => (RANK[b] > RANK[a] ? b : a), 'green')

export function floorSeverity(reported: Severity, codes: string[]): Severity {
  const floor = codes.some((c) => RED.has(c)) ? 'red' : codes.some((c) => c !== 'OK') ? 'yellow' : 'green'
  const merged = maxSeverity([reported, floor])
  // CROSS_ALERT_HIT is capped at yellow (D6) unless another code makes it red.
  return merged === 'red' && !codes.some((c) => RED.has(c)) ? 'yellow' : merged
}
