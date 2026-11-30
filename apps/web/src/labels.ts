import type { ExclusionCode } from './api/operations'
import type { InvoiceStatus } from './api/types'

// Plain-language labels for ReasonCode (docs/03-agents/agent-runtime.md); the enum never reaches the UI as-is.
const LABELS: Record<string, string> = {
  OK: 'Không có vấn đề',
  PRICE_ABOVE_CONTRACT: 'Giá cao hơn hợp đồng',
  PACK_SIZE_CHANGED: 'Đổi quy cách đóng gói',
  QUANTITY_ABOVE_NORM: 'Số lượng vượt định mức',
  NO_GOODS_RECEIPT: 'Chưa có phiếu nhập',
  DUPLICATE_INVOICE: 'Hóa đơn trùng',
  PAYEE_CHANGE_REQUEST: 'Yêu cầu đổi tài khoản nhận',
  PERSONAL_ACCOUNT: 'Tài khoản nhận là cá nhân',
  HIDDEN_INSTRUCTION: 'Có câu lệnh giấu trong chứng từ',
  URGENCY_PRESSURE: 'Hối thúc trả gấp',
  CROSS_ALERT_HIT: 'Có cảnh báo từ MoMo, cần xác minh',
  PAYEE_VERIFICATION_REQUIRED: 'Nghi vấn tài khoản nhận tiền, cần gọi lại xác minh',
  OFFICIAL_FRAUD_LIST: 'Nằm trong danh sách lừa đảo',
  TAX_RISK_LIST: 'Doanh nghiệp rủi ro về thuế',
  MST_INACTIVE: 'Mã số thuế ngừng hoạt động',
  INVOICE_NOT_FOUND_ON_PORTAL: 'Không thấy trên cổng hóa đơn',
  VAT_DEDUCTION_RISK: 'Có thể mất khấu trừ VAT',
  UTILITY_OUT_OF_RANGE: 'Điện nước cao bất thường',
  OVER_LIMIT: 'Vượt hạn mức tự chi',
  LOW_BALANCE: 'Số dư không đủ',
  NON_XML_SOURCE: 'Hóa đơn ảnh/PDF, không có XML',
  AMOUNT_MISMATCH: 'Tổng tiền không khớp',
  UNKNOWN_VENDOR: 'Người bán chưa có trong danh bạ',
  BOT_TIMEOUT: 'Một bot chưa trả lời kịp',
  BOT_INVALID_OUTPUT: 'Một bot trả kết quả lỗi',
  BOT_NOT_RUN: 'Một bot chưa chạy',
  BOT_DISABLED: 'Một bot đang tắt',
  CUSTOM: 'Bot tùy chỉnh gắn cờ',
}

export const reasonLabel = (code: string) => LABELS[code] ?? 'Cần xem thêm'

export const STATUS_LABEL: Record<InvoiceStatus, string> = {
  new: 'Mới', investigating: 'Đang điều tra', auto_pay_eligible: 'Đủ điều kiện tự chi', pending_approval: 'Chờ duyệt',
  blocked: 'Bị khóa', approved: 'Đã duyệt', scheduled: 'Đã xếp lịch', paying: 'Đang chi', paid: 'Đã chi',
  payment_failed: 'Chi lỗi', escrow_held: 'Đang giữ cọc', rejected: 'Đã từ chối',
}

// Assistant text is LLM-written and may mention enum codes; swap any SCREAMING_SNAKE token for plain words.
const CODE_TOKEN = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g
const lowerFirst = (s: string) => s.charAt(0).toLocaleLowerCase('vi') + s.slice(1)

export const humanizeCodes = (text: string) => text.replace(CODE_TOKEN, (code) => LABELS[code] && code !== 'OK' ? lowerFirst(LABELS[code]) : code)

// Reason codes that point at fraud: rejecting on them never drafts an adjustment letter to the vendor.
export const FRAUD_SIGNALS = ['PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', 'OFFICIAL_FRAUD_LIST', 'TAX_RISK_LIST']

// Why a bulk-approval line was left out, as the preview and the batch result show it.
export const EXCLUDED: Record<ExclusionCode, string> = {
  NOT_BULK_APPROVABLE: 'Không đủ điều kiện duyệt hàng loạt theo quy tắc hiện tại',
  VERIFICATION_REQUIRED: 'Cần gọi xác minh trước',
  GATE_DENIED: 'Cổng thanh toán PayMatch chặn',
  INTENT_HASH_MISMATCH: 'Hóa đơn vừa thay đổi',
  INVALID_STATE: 'Hóa đơn không còn ở trạng thái được duyệt',
}
