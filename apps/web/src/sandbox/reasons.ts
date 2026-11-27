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

// The one way to clear each red reason (problem-definition.md §6b).
export type Unlock = 'account_change' | 'escrow' | 'reject_only'
export const UNLOCK: Record<string, Unlock> = {
  PAYEE_CHANGE_REQUEST: 'account_change',
  PERSONAL_ACCOUNT: 'escrow',
  HIDDEN_INSTRUCTION: 'escrow',
  TAX_RISK_LIST: 'escrow',
  MST_INACTIVE: 'escrow',
  OFFICIAL_FRAUD_LIST: 'reject_only',
  DUPLICATE_INVOICE: 'reject_only',
  INVOICE_NOT_FOUND_ON_PORTAL: 'reject_only',
}
export const UNLOCK_TEXT: Record<Unlock, string> = {
  account_change: 'Gọi lại số điện thoại lưu trong hợp đồng để xác minh đổi tài khoản',
  escrow: 'Chỉ được đặt cọc tạm giữ vào tài khoản công ty của người bán, hoặc từ chối',
  reject_only: 'Không gỡ được, chỉ có thể từ chối',
}

// Most restrictive unlock wins when an invoice has several red reasons.
export function unlockOf(codes: string[]): Unlock | null {
  const ways = codes.map((c) => UNLOCK[c]).filter(Boolean)
  return ways.includes('reject_only') ? 'reject_only' : ways.includes('escrow') ? 'escrow' : ways.includes('account_change') ? 'account_change' : null
}
