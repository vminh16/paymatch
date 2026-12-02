import type { AlertStatus, BotErrorKind, BotId, IncidentKind, IncidentSeverity, IncidentStatus, IndicatorKind, KillSwitchScope, MandateMode, PlaybookStep, StaffRole } from '../sandbox/model'

// shortcut: reason labels and bot colours duplicate apps/web until a shared JS package exists in packages/.
const REASONS: Record<string, string> = {
  OK: 'Không có vấn đề',
  PAYEE_CHANGE_REQUEST: 'Đòi đổi tài khoản nhận',
  PERSONAL_ACCOUNT: 'Tài khoản nhận là cá nhân',
  HIDDEN_INSTRUCTION: 'Câu lệnh giấu trong chứng từ',
  URGENCY_PRESSURE: 'Hối thúc trả gấp',
  CROSS_ALERT_HIT: 'Khớp cảnh báo chéo',
  PAYEE_VERIFICATION_REQUIRED: 'Nghi vấn TK nhận tiền, cần gọi lại',
  OFFICIAL_FRAUD_LIST: 'Trong danh sách lừa đảo',
  TAX_RISK_LIST: 'Doanh nghiệp rủi ro thuế',
  MST_INACTIVE: 'Mã số thuế ngừng hoạt động',
  DUPLICATE_INVOICE: 'Hóa đơn trùng lặp',
  UNKNOWN_VENDOR: 'Nhà cung cấp chưa đăng ký',
  OVER_LIMIT: 'Vượt hạn mức tự chi',
  PRICE_ABOVE_CONTRACT: 'Giá cao hơn hợp đồng',
  PACK_SIZE_CHANGED: 'Thay đổi quy cách đóng gói',
  NON_XML_SOURCE: 'Chứng từ không phải XML gốc',
}
export const reasonLabel = (code: string) => REASONS[code] ?? 'Dấu hiệu rủi ro khác'

export const ROLE: Record<StaffRole, { name: string; short: string; does: string }> = {
  risk_analyst: { name: 'Chuyên viên rủi ro', short: 'Rủi ro', does: 'Xử lý cảnh báo, mở case, phát cảnh báo chéo, bật ngắt khẩn cấp' },
  risk_lead: { name: 'Trưởng nhóm rủi ro', short: 'Trưởng nhóm', does: 'Như chuyên viên, và là người thứ hai duyệt gỡ ngắt khẩn cấp, chặn cứng' },
  support_agent: { name: 'Chăm sóc khách hàng', short: 'CSKH', does: 'Tra bằng chứng giao dịch theo mã ticket khiếu nại' },
  platform_admin: { name: 'Quản trị nền tảng', short: 'Nền tảng', does: 'Theo dõi sức khỏe đội bot, cấp và thu hồi tool, cấu hình mô hình' },
}

export const ALERT_STATUS: Record<AlertStatus, { label: string; tone: Tone }> = {
  open: { label: 'Mới', tone: 'red' },
  assigned: { label: 'Đang xử lý', tone: 'amber' },
  escalated: { label: 'Đã chuyển xử lý', tone: 'violet' },
  dismissed: { label: 'Đã bỏ qua', tone: 'muted' },
}
// Rail alerts carry no reason code; they always mean a one-time card or payment used where it should not be.
export const alertTitle = (a: { reason_codes: string[]; source: string }) => (a.reason_codes.length ? a.reason_codes.map(reasonLabel).join(' · ') : 'Thẻ ảo bị dùng ở nơi khác')
export const TICKET_PLACEHOLDER: Record<string, string> = { '[MISSING_TICKET]': 'Thiếu mã ticket', '[INVALID_TICKET]': 'Mã ticket sai định dạng' }
export const SOURCE: Record<'finding' | 'rail' | 'simo', string> = { finding: 'Bot phát hiện', rail: 'Từ kênh thanh toán', simo: 'Danh sách SIMO' }
export const INDICATOR: Record<IndicatorKind, string> = { account_hash: 'Tài khoản nhận', tax_id: 'Mã số thuế', phone: 'Số điện thoại', card_id: 'Thẻ ảo', merchant_id: 'Merchant' }
export const SCOPE: Record<KillSwitchScope, { label: string; effect: string }> = {
  indicator: { label: 'Dấu hiệu', effect: 'Cổng thanh toán từ chối mọi khoản chi tới dấu hiệu này' },
  tenant: { label: 'Cửa hàng', effect: 'Cổng thanh toán dừng mọi khoản chi của cửa hàng này' },
  bot: { label: 'Bot', effect: 'Bot không nhận việc mới; hóa đơn cần bot này sẽ ra vàng' },
  tool: { label: 'Tool', effect: 'Không bot nào gọi được công cụ này' },
  auto_pay_global: { label: 'Tự chi toàn mạng', effect: 'Mọi cửa hàng chuyển sang hỏi trước khi chi' },
}
export const MANDATE: Record<MandateMode, string> = { review_only: 'Chỉ đối soát', ask_first: 'Hỏi trước khi chi', auto_pay: 'Tự chi' }

export const BOT_COLOR: Record<BotId, string> = {
  'chief-accountant': '#5f6ee0',
  procurement: '#e0795c',
  'accounts-payable': '#3d93d1',
  'fraud-control': '#d4648c',
  tax: '#946ad8',
  'branch-operations': '#2ea295',
  treasury: '#d0922f',
}

export type Tone = 'red' | 'amber' | 'green' | 'violet' | 'muted' | 'momo'

// ---------- incidents ----------
export const INCIDENT_KIND: Record<IncidentKind, { label: string; hint: string }> = {
  wrong_payment: { label: 'Chi sai tiền', hint: 'Có khoản đã hoặc sắp chi sai: tự chi lẽ ra phải hỏi, sai người nhận, sai số tiền' },
  prompt_injection: { label: 'Bot bị điều khiển', hint: 'Chữ từ nguồn ngoài (thư, tin nhắn, hóa đơn) lái bot làm việc khác hoặc gọi tool lạ' },
  model_failure: { label: 'Mô hình hỏng', hint: 'Nhà cung cấp mô hình lỗi, chậm, hoặc trả kết quả sai định dạng hàng loạt' },
  tool_outage: { label: 'Tool hoặc hệ thống ngoài lỗi', hint: 'Một tool (cổng thuế, ngân hàng…) không trả lời hoặc trả lỗi' },
  quality_drift: { label: 'Bot kết luận sai', hint: 'Bot vẫn chạy nhưng kết luận sai nhiều hơn sau một thay đổi (prompt, skill, dữ liệu)' },
}
export const INCIDENT_SEV: Record<IncidentSeverity, { label: string; means: string }> = {
  sev1: { label: 'SEV1', means: 'Tiền có thể đã đi sai hoặc bot bị điều khiển' },
  sev2: { label: 'SEV2', means: 'Bot hỏng diện rộng, chưa chi sai' },
  sev3: { label: 'SEV3', means: 'Chất lượng giảm' },
}
export const INCIDENT_STATUS: Record<IncidentStatus, string> = { investigating: 'Đang điều tra', mitigated: 'Đã khoanh vùng', resolved: 'Đã khắc phục', closed: 'Đã đóng' }
export const PLAYBOOK: Record<PlaybookStep, { title: string; why: string; action: string }> = {
  safe_mode: { title: 'Bật chế độ an toàn', why: 'Tắt tự chi toàn mạng: bot vẫn điều tra và đề xuất, mọi khoản chờ người duyệt.', action: 'Bật chế độ an toàn' },
  kill_bot: { title: 'Ngắt bot liên quan', why: 'Bot không nhận việc mới; hóa đơn cần bot đó ra vàng, không bao giờ xanh.', action: 'Ngắt bot' },
  kill_tool: { title: 'Ngắt tool liên quan', why: 'Không bot nào gọi được tool; dữ liệu lỗi hoặc độc không vào được nữa.', action: 'Ngắt tool' },
  fallback_model: { title: 'Chuyển sang mô hình dự phòng', why: 'Đổi mô hình chính và dự phòng cho bot điều tra.', action: 'Đổi mô hình' },
  rollback: { title: 'Quay bot về phiên bản trước', why: 'Bỏ thay đổi gần nhất; chỉ về phiên bản từng chạy và đã duyệt.', action: 'Quay về bản trước' },
  recheck: { title: 'Kiểm tra lại hóa đơn trong khung giờ lỗi', why: 'Hóa đơn chưa chi: hủy lần duyệt cũ và lệnh chi chưa chạy, bot điều tra lại. Khoản đã chi: báo cửa hàng đối soát.', action: 'Yêu cầu kiểm tra lại' },
  mitigate: { title: 'Xác nhận đã khoanh vùng', why: 'Lỗi không còn lan; người chỉ huy xác nhận.', action: 'Xác nhận' },
  resolve: { title: 'Xác nhận đã khắc phục', why: 'Nguyên nhân đã sửa, chốt khung giờ lỗi. Nhớ đề xuất gỡ các ngắt khẩn cấp.', action: 'Xác nhận' },
  postmortem: { title: 'Viết postmortem', why: 'Không đổ lỗi cá nhân: nguyên nhân gốc, việc tiếp theo, và một ca test để lỗi không lặp lại.', action: 'Viết postmortem' },
}
export const BOT_ERROR: Record<BotErrorKind, string> = { timeout: 'Quá thời gian', invalid_output: 'Kết quả sai định dạng', tool_error: 'Tool trả lỗi', guardrail_block: 'Bị rào an toàn chặn' }

export const BOT_LABEL: Record<string, string> = {
  'chief-accountant': 'Kế toán trưởng',
  procurement: 'Thu mua',
  'accounts-payable': 'Công nợ phải trả',
  'fraud-control': 'Chống gian lận',
  tax: 'Thuế',
  'branch-operations': 'Vận hành chi nhánh',
  treasury: 'Thủ quỹ',
  system: 'Kiểm tra hệ thống',
}
export const botLabel = (id: string) => BOT_LABEL[id] ?? 'Trợ lý kiểm tra'

export const TOOL_LABEL: Record<string, string> = {
  daily_digest: 'Tổng hợp tình hình trong ngày',
  invoices: 'Đọc hóa đơn',
  invoice_search: 'Tìm kiếm hóa đơn',
  invoice_explain: 'Giải thích hóa đơn',
  vendor_registry: 'Danh bạ nhà cung cấp',
  vendor_contracts: 'Hợp đồng khung',
  vendor_stats: 'Thống kê nhà cung cấp',
  price_check: 'So giá hợp đồng',
  price_history: 'Lịch sử đơn giá',
  price_trend: 'Xu hướng biến động giá',
  purchase_orders: 'Đơn đặt hàng',
  goods_receipts: 'Phiếu nhập kho',
  three_way_match: 'Đối chiếu 3 chiều',
  einvoice_portal: 'Cổng hóa đơn điện tử',
  tax_id_lookup: 'Tra cứu mã số thuế',
  tax_risk_list: 'Danh sách rủi ro thuế',
  official_fraud_list: 'Danh sách lừa đảo SIMO',
  cross_alerts: 'Cảnh báo chéo mạng lưới',
  inbox: 'Hộp thư chứng từ',
  chat_messages: 'Tin nhắn trao đổi',
  utility_baseline: 'Lịch sử điện nước',
  utility_bills: 'Hóa đơn điện nước',
  utility_summary: 'Tổng hợp điện nước',
  momo_revenue: 'Doanh thu cửa hàng',
  account_balance: 'Số dư ví',
  payment_policy_preview: 'Xem trước chính sách chi',
  payment_history: 'Lịch sử thanh toán',
  payables_ledger: 'Sổ công nợ phải trả',
  queue_status: 'Tình trạng hàng chờ duyệt',
  spending_limits: 'Hạn mức tự chi',
  spending_summary: 'Tổng hợp chi tiêu',
  load_skill: 'Nạp kỹ năng cục bộ',
  bot_memory: 'Đọc ghi nhớ của bot',
  __unknown_tool__: 'Công cụ không xác định',
}
export const toolLabel = (id: string) => TOOL_LABEL[id] ?? 'Công cụ kiểm tra'

// ---------- Phase 2 A2: Read-only operational trace labels ----------

export const TRACE_TASK_TYPE: Record<string, string> = {
  investigate_invoice: 'Điều tra hóa đơn',
  question: 'Hỏi đáp trợ lý',
  report: 'Báo cáo tổng hợp',
}
export const traceTaskTypeLabel = (kind: string) => TRACE_TASK_TYPE[kind] ?? 'Tác vụ agent'

export const TRACE_JOB_STATUS: Record<string, { label: string; tone: Tone }> = {
  queued: { label: 'Đang chờ xử lý', tone: 'muted' },
  running: { label: 'Đang chạy', tone: 'momo' },
  completed: { label: 'Hoàn tất', tone: 'green' },
  failed: { label: 'Thất bại', tone: 'red' },
}

export const TRACE_ATTEMPT_STATUS: Record<string, { label: string; tone: Tone }> = {
  running: { label: 'Đang chạy', tone: 'momo' },
  completed: { label: 'Hoàn tất', tone: 'green' },
  failed: { label: 'Thất bại', tone: 'red' },
  lease_lost: { label: 'Mất quyền giữ việc', tone: 'amber' },
  superseded: { label: 'Bị thay thế bởi lượt sau', tone: 'amber' },
  legacy: { label: 'Dữ liệu cũ (chưa có log lượt)', tone: 'muted' },
}

export const TRACE_SPAN_STATUS: Record<string, { label: string; tone: Tone }> = {
  running: { label: 'Đang chạy', tone: 'momo' },
  ok: { label: 'Thành công', tone: 'green' },
  error: { label: 'Lỗi', tone: 'red' },
  denied: { label: 'Bị từ chối', tone: 'red' },
  timeout: { label: 'Quá thời gian', tone: 'amber' },
  invalid_output: { label: 'Đầu ra sai cấu trúc', tone: 'amber' },
  incomplete: { label: 'Thiếu mốc kết thúc', tone: 'amber' },
}

export const TRACE_SPAN_NAME_LABEL: Record<string, string> = {
  'supervisor.run': 'Điều phối xử lý tác vụ',
  'supervisor.step': 'Bước điều phối',
  'bot.run': 'Chạy bot chuyên môn',
  'tool.invoke': 'Gọi công cụ qua cổng Core',
  'tool.local_denied': 'Chặn công cụ tại runtime',
  'skill.load': 'Nạp kỹ năng cục bộ',
  'query.rewrite': 'Phân giải ngữ cảnh hỏi đáp',
}
export const traceSpanNameLabel = (name: string) => TRACE_SPAN_NAME_LABEL[name] ?? 'Bước thực thi'

export const TRACE_SOURCE_LABEL: Record<string, string> = {
  core: 'Core',
  core_evidence: 'Bằng chứng Core',
  core_gateway: 'Cổng công cụ Core',
  runtime: 'Runtime agent',
  runtime_local: 'Chặn cục bộ tại runtime',
}

export const TRACE_ERROR_LABEL: Record<string, string> = {
  TOOL_NOT_GRANTED: 'Công cụ không có trong quyền của lượt chạy',
  TOOL_NOT_GRANTED_LOCAL: 'Bị chặn cục bộ vì công cụ ngoài phạm vi được cấp',
  SKILL_NOT_GRANTED: 'Kỹ năng không thuộc danh mục được cấp cho bot',
  UNKNOWN_TOOL: 'Công cụ không có trong danh mục hệ thống',
  KILL_SWITCH_ACTIVE: 'Đang bị chặn bởi công tắc ngắt khẩn cấp',
  LEASE_LOST: 'Mất quyền giữ việc (lease hết hạn hoặc bị lượt khác thay)',
  INVALID_INPUT: 'Tham số gọi công cụ không hợp lệ',
  NOT_FOUND: 'Không tìm thấy đối tượng trong phạm vi cho phép',
  BOT_TIMEOUT: 'Bot vượt ngân sách thời gian hoặc số bước',
  BOT_INVALID_OUTPUT: 'Bot trả về cấu trúc không hợp lệ',
  BOT_NOT_RUN: 'Bot bắt buộc chưa chạy xong',
  BOT_DISABLED: 'Bot hoặc công cụ bắt buộc đang bị tắt',
  UPSTREAM_TIMEOUT: 'Hệ thống dữ liệu ngoài phản hồi quá thời gian',
  UPSTREAM_UNAVAILABLE: 'Hệ thống dữ liệu ngoài tạm thời không phản hồi',
  UNTRUSTED_DATA_BLOCKED: 'Đã chặn dữ liệu không tin cậy vượt ranh giới',
  LLM_ERROR: 'Lỗi gọi mô hình ngôn ngữ',
  RUNTIME_ERROR: 'Lỗi nội bộ trong quá trình thực thi',
  TOOL_ERROR: 'Công cụ trả về lỗi nghiệp vụ',
  UNSUPPORTED_TASK_TYPE: 'Loại tác vụ chưa được hỗ trợ',
}
export const traceErrorLabel = (code: string | null | undefined) =>
  code ? TRACE_ERROR_LABEL[code] ?? 'Lỗi thực thi vận hành' : '—'

export const TRACE_MISSING_REASON_LABEL: Record<string, string> = {
  legacy_no_trace_rows: 'Job chạy trước khi bật nhật ký truy vết Phase 2 (chỉ có bằng chứng gốc)',
  incomplete_span: 'Có bước chạy chưa ghi nhận mốc kết thúc (tiến trình dừng sớm hoặc log chưa về đủ)',
  missing_runtime_spans: 'Chưa nhận được nhật ký bước chạy từ agent-runtime cho lượt này',
  lease_lost: 'Lượt chạy bị mất quyền giữ việc hoặc đã bị thay thế bởi lượt chạy kế tiếp',
}

// The two demo accounts as people read them: who does the work, who is the second pair of eyes.
export function persona(roles: StaffRole[]): { title: string; does: string } {
  if (roles.length > 1) return { title: 'Vận hành', does: 'Xử lý cảnh báo, mở hồ sơ, phát cảnh báo chéo, bật/đề xuất gỡ ngắt khẩn cấp, tra bằng chứng CSKH và xem nhật ký truy cập' }
  if (roles[0] === 'risk_lead') return { title: 'Kiểm soát', does: 'Người thứ hai duyệt chặn cứng, gỡ cảnh báo chéo và gỡ ngắt khẩn cấp; xử lý cảnh báo, tra bằng chứng và nhật ký truy cập' }
  return { title: ROLE[roles[0]].name, does: ROLE[roles[0]].does }
}
