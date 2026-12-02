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
  HIDDEN_INSTRUCTION: 'Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn',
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
  BOT_INVALID_OUTPUT: 'Chưa xác nhận được kết quả kiểm tra; cần kiểm tra lại trước khi chi',
  BOT_NOT_RUN: 'Một bot chưa chạy',
  BOT_DISABLED: 'Một bot đang tắt',
  CUSTOM: 'Bot tùy chỉnh gắn cờ',
}

export const reasonLabel = (code: string) => LABELS[code] ?? 'Cần xem thêm'

export const STATUS_LABEL: Record<InvoiceStatus, string> = {
  new: 'Chưa phân tích', investigating: 'Đang điều tra', auto_pay_eligible: 'Đủ điều kiện tự chi', pending_approval: 'Chờ duyệt',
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

// Why Payment Gate refuses a payment, in the owner's words (never the code or any id from its detail).
export const GATE_REASON: Record<string, string> = {
  BLOCKED_INVOICE: 'Hóa đơn đang bị khóa hoặc chưa đủ dữ liệu để chi.',
  PAYEE_VERIFICATION_REQUIRED: 'Cần gọi lại số điện thoại lưu sẵn của người bán để xác minh trước khi duyệt.',
  PAYEE_NOT_VERIFIED: 'Tài khoản nhận chưa được xác minh trong danh bạ người bán.',
  ABOVE_PER_INVOICE_LIMIT: 'Số tiền vượt hạn mức cho một hóa đơn.',
  ABOVE_DAILY_LIMIT: 'Tổng chi trong ngày sẽ vượt hạn mức ngày.',
  CROSS_ALERT_UNVERIFIED: 'Người nhận khớp cảnh báo chéo của MoMo và chưa được gọi lại xác minh.',
  OFFICIAL_FRAUD_LIST: 'Người nhận nằm trong danh sách gian lận chính thức.',
  KILL_SWITCH: 'MoMo đang tạm dừng thanh toán cho chuỗi này (công tắc dừng khẩn cấp). Chờ MoMo gỡ rồi thử lại.',
  POLICY_UNAVAILABLE: 'Cổng thanh toán chưa đọc được cấu hình an toàn; thử lại sau ít phút.',
  CHANNEL_NOT_ALLOWED: 'Kênh thanh toán này không được phép cho hóa đơn.',
  ALREADY_PAID: 'Hóa đơn này đã được chi.',
  OUTSIDE_TIME_WINDOW: 'Ngoài khung giờ được phép chi.',
  MANDATE_NOT_AUTO_PAY: 'Quy tắc chi tiền hiện không cho tự chi.',
  VENDOR_NOT_IN_AUTO_PAY: 'Người bán không nằm trong danh sách tự chi.',
  VENDOR_SUSPENDED: 'Tự chi cho người bán này đang tạm dừng.',
  APPROVAL_MISSING: 'Chưa có phê duyệt hợp lệ cho khoản chi này.',
  APPROVAL_STALE: 'Phê duyệt cũ không còn khớp lần kiểm tra mới nhất; duyệt lại.',
  ESCROW_MISMATCH: 'Thông tin cọc tạm giữ không khớp hóa đơn, đơn đặt hàng hoặc phiếu nhập.',
  NON_POSITIVE_AMOUNT: 'Hóa đơn không có số tiền phải trả.',
}
export const gateReasonLabel = (code: string) => GATE_REASON[code] ?? 'Cổng thanh toán PayMatch chưa cho chi khoản này.'

// Explanations describe the workflow; amounts, risk verdicts and permissions always come from the API.
export const CONCEPT_HELP: Record<string, string> = {
  green: 'Chưa phát hiện vấn đề. Chỉ tự chi khi quy tắc đã ký cho phép và cổng thanh toán kiểm tra đạt; phần còn lại chờ chủ chuỗi duyệt.',
  yellow: 'Có điểm cần xem hoặc cần xác minh. Chủ chuỗi xem bằng chứng rồi duyệt đúng số tiền hóa đơn hoặc từ chối.',
  red: 'Khoản chi bị khóa. Cần gỡ đúng nguyên nhân rồi kiểm tra lại; không thể duyệt đè. Một số rủi ro chỉ có thể từ chối.',
  bank_transfer: 'Chuyển đúng tiền hóa đơn vào tài khoản công ty đã xác minh trong danh bạ, sau khi cổng thanh toán kiểm tra.',
  wallet: 'Ví MoMo Doanh Nghiệp là nguồn tiền của chuỗi để cổng thanh toán thực hiện khoản chi được phép.',
  virtual_card: 'Thẻ ảo dùng một lần, gắn với đúng khoản chi và người nhận được phép để hạn chế dùng sai.',
  escrow: 'Ký quỹ: giữ cọc cho đơn đặt hàng vào tài khoản công ty chỉ nhận cọc; giải ngân khi phiếu nhập và hóa đơn khớp, theo luồng duyệt.',
  auto_pay: 'Chỉ hóa đơn xanh thỏa quy tắc chủ chuỗi đã ký mới được tự chi: người bán được chọn, hạn mức, khung giờ và không bị tạm dừng. Cổng thanh toán kiểm lại lúc chi.',
  callback: 'Gọi số lưu sẵn trong danh bạ hoặc hợp đồng để kiểm tra người nhận. Không dùng số người bán vừa gửi trong email, Zalo hay hóa đơn.',
  gate: 'Chỉ cổng thanh toán được chuyển tiền. Bot chỉ điều tra và đề xuất; duyệt chưa có nghĩa là đã chi, cổng còn kiểm lại trước khi trả.',
}
export const conceptHelp = (concept: string) => CONCEPT_HELP[concept] ?? 'Xem dữ liệu và bằng chứng liên quan trước khi quyết định.'
export type TourTarget = 'queue' | 'chat' | 'bots' | 'approval' | 'gate'
export const TOUR_STEPS: { target: TourTarget; anchor: string; title: string; text: string }[] = [
  { target: 'queue', anchor: 'queue', title: 'Bắt đầu ở hàng chờ', text: 'Mở Hàng chờ duyệt: xanh là chưa thấy vấn đề, vàng cần xem, đỏ bị khóa cần gỡ nguyên nhân. Chọn hóa đơn để xem tờ trình và bằng chứng.' },
  { target: 'chat', anchor: 'chat', title: 'Hỏi Kế toán trưởng, rồi phân tích', text: 'Trong Trò chuyện, hỏi “Hôm nay có gì?”. Khi có hóa đơn mới, bấm nút Phân tích trên đề xuất để cả đội bắt đầu kiểm tra. Hỏi đáp chỉ đọc dữ liệu.' },
  { target: 'bots', anchor: 'bots', title: 'Mỗi bot có một việc', text: 'Mở Đội bot để xem từng chuyên viên làm gì. Họ đối chiếu giá, nhận hàng, người nhận, thuế và dòng tiền; Kế toán trưởng tổng hợp tờ trình.' },
  { target: 'approval', anchor: 'queue', title: 'Xem bằng chứng trước khi duyệt', text: 'Trong hàng chờ, chọn hóa đơn và đọc tờ trình. Chỉ chủ chuỗi được duyệt, kèm xác thực; hóa đơn đỏ phải gỡ đúng nguyên nhân trước. Duyệt chưa có nghĩa là tiền đã chi.' },
  { target: 'gate', anchor: 'mandate', title: 'Cổng thanh toán giữ quyền chi', text: 'Mở Quy tắc chi tiền để xem điều kiện tự chi đã ký. Bot chỉ đề xuất; chỉ cổng thanh toán kiểm tra lại người nhận, số tiền, kênh rồi mới chi. Xem biên nhận để biết đã chi thành công.' },
]

const SOURCE_LABELS: Record<string, string> = {
  email: 'Email', Email: 'Email', upload: 'Tải lên', 'Tải lên': 'Tải lên',
  bill_pay: 'Hóa đơn điện nước', utility_bill: 'Hóa đơn điện nước', 'Hóa đơn điện nước': 'Hóa đơn điện nước',
  chat: 'Zalo', zalo: 'Zalo', Zalo: 'Zalo', 'Tin nhắn Zalo': 'Zalo',
  einvoice_portal: 'Cổng hóa đơn điện tử', 'Cổng hóa đơn điện tử': 'Cổng hóa đơn điện tử',
  scenario: 'Tiếp nhận hóa đơn', 'Kịch bản mô phỏng': 'Tiếp nhận hóa đơn', 'Tiếp nhận hóa đơn': 'Tiếp nhận hóa đơn',
  gate: 'Thanh toán qua PayMatch', 'Thanh toán qua PayMatch': 'Thanh toán qua PayMatch',
  prior_payable: 'Công nợ đã trả trước PayMatch', 'Công nợ đã trả trước PayMatch': 'Công nợ đã trả trước PayMatch',
}
export const sourceLabel = (source: string) => SOURCE_LABELS[source] ?? 'Nguồn khác'
export function snapshotTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'chưa có thời điểm' : `lúc ${date.toLocaleTimeString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit' })} · ${date.toLocaleDateString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit' }).replaceAll('-', '/')} (giờ Việt Nam)`
}
export const botPurpose = (description: string) => description.replace(/\bmandate\b/gi, 'quy tắc chi đã ký').replace(/\bPO\b/g, 'đơn đặt hàng')
