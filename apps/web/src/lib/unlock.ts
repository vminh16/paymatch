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
