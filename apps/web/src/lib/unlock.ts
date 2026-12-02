// The one way to clear each red reason (problem-definition.md §6b).
export type Unlock = 'account_change' | 'escrow' | 'reject_only' | 'check_failure'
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
  check_failure: 'Chưa kiểm tra đủ để chi tiền. Điều tra lại hóa đơn hoặc từ chối',
}

// Most restrictive unlock wins when an invoice has several red reasons.
export function unlockOf(codes: string[]): Unlock {
  const ways = codes.filter((code) => Object.hasOwn(UNLOCK, code)).map((code) => UNLOCK[code])
  if (ways.includes('reject_only')) return 'reject_only'
  return ways.includes('escrow') ? 'escrow' : ways.includes('account_change') ? 'account_change' : 'check_failure'
}

export const UNLOCK_WHY: Record<string, string> = {
  PAYEE_CHANGE_REQUEST: 'Tài khoản người bán yêu cầu khác tài khoản đã xác minh trong danh bạ.',
  PERSONAL_ACCOUNT: 'Tài khoản cá nhân không được nhận tiền của hóa đơn này.',
  HIDDEN_INSTRUCTION: 'Chứng từ có lời yêu cầu can thiệp vào việc kiểm tra; hệ thống không làm theo.',
  TAX_RISK_LIST: 'Người bán có rủi ro về thuế; đặt cọc vẫn có thể mất quyền khấu trừ VAT.',
  MST_INACTIVE: 'Mã số thuế người bán đã ngừng hoạt động; đặt cọc vẫn có thể mất quyền khấu trừ VAT.',
  OFFICIAL_FRAUD_LIST: 'Người bán nằm trong danh sách lừa đảo chính thức nên không được nhận tiền.',
  DUPLICATE_INVOICE: 'Hóa đơn đã xuất hiện trước đó; trả lần nữa có thể chi trùng.',
  INVOICE_NOT_FOUND_ON_PORTAL: 'Chưa xác minh được hóa đơn trên cổng hóa đơn nên không được chi.',
}
export const unlockWhy = (codes: string[]) => [...new Set((codes.length ? codes : ['']).map((code) => Object.hasOwn(UNLOCK_WHY, code) ? UNLOCK_WHY[code] : 'Một bước kiểm tra chưa đạt. Cần kiểm tra lại dữ liệu trước khi chi tiền.'))]
