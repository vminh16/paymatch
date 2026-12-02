import type { InvoiceSummary } from '../api/types'
import { BOTS } from '../bots'
import { humanizeCodes } from '../labels'

const WORDS: Record<string, string> = {
  invoice_account_match: 'Đối chiếu tài khoản hóa đơn', not_in_registry: 'không có trong danh bạ', delta_pct: 'chênh lệch phần trăm', out_of_range: 'ngoài mức thông thường',
  VALIDATION_FAILED: 'Nội dung chưa hợp lệ', TOKEN_EXPIRED: 'Phiên xác thực hết hạn', ROLE_NOT_ALLOWED: 'Không có quyền thực hiện', TOOL_NOT_GRANTED: 'Công cụ chưa được cấp quyền', TENANT_MISMATCH: 'Không thuộc đơn vị được phép xem', TICKET_REQUIRED: 'Cần phiếu hỗ trợ', STEP_UP_REQUIRED: 'Cần xác thực', STEP_UP_INVALID: 'Xác thực chưa hợp lệ', NOT_FOUND: 'Không tìm thấy dữ liệu', INVALID_STATE: 'Trạng thái chưa cho phép', INTENT_HASH_MISMATCH: 'Dữ liệu thanh toán đã thay đổi', IDEMPOTENCY_KEY_REUSED: 'Yêu cầu đã được sử dụng', LEASE_LOST: 'Phiên xử lý đã hết hạn', MAKER_CHECKER_VIOLATION: 'Cần người kiểm tra độc lập', PRECONDITION_FAILED: 'Chưa đủ điều kiện', GATE_DENIED: 'Thanh toán chưa được chấp nhận', MANDATE_ABOVE_PLATFORM_CEILING: 'Hạn mức vượt trần nền tảng', BOT_MANIFEST_INVALID: 'Cấu hình trợ lý chưa hợp lệ', XML_UNPARSEABLE: 'Chưa đọc được hóa đơn điện tử', KILL_SWITCH_ACTIVE: 'Đang tạm dừng thanh toán', RATE_LIMITED: 'Đang giới hạn số yêu cầu', UPSTREAM_UNAVAILABLE: 'Nguồn dữ liệu chưa kết nối được', UPSTREAM_TIMEOUT: 'Nguồn dữ liệu chưa phản hồi', INVALID_INPUT: 'Nội dung chưa hợp lệ',
  OK: 'Không có vấn đề', FORBIDDEN: 'Không có quyền', UNAUTHENTICATED: 'Chưa đăng nhập',
  held: 'Đang giữ cọc', released: 'Đã giải ngân', refunded: 'Đã hoàn tiền', expired: 'Hết hạn', received: 'Đã nhận hàng', open: 'Đang mở', superseded: 'Đã thay thế', revoked: 'Đã thu hồi', goods: 'Hàng hóa', utility: 'Điện nước', software: 'Phần mềm', confirmed: 'Đã xác nhận',

  auto_pay_eligible: 'Đủ điều kiện tự chi', new: 'Chưa phân tích', investigating: 'Đang kiểm tra', pending_approval: 'Chờ duyệt', blocked: 'Bị chặn', approved: 'Đã duyệt', scheduled: 'Đã xếp lịch', paying: 'Đang chi', paid: 'Đã chi', payment_failed: 'Chi lỗi', escrow_held: 'Đang giữ cọc', no_payment_due: 'Không cần chi', rejected: 'Đã từ chối',
  green: 'Xanh', yellow: 'Vàng', red: 'Đỏ', bank_transfer: 'Chuyển khoản', virtual_card: 'Thẻ ảo', escrow: 'Cọc tạm giữ', settled: 'Đã chi', authorized: 'Đã cho phép chi', executing: 'Đang chi', failed: 'Thất bại', denied: 'Bị từ chối', cancelled: 'Đã hủy', pending: 'Đang chờ', draft: 'Bản nháp', active: 'Đang hoạt động', archived: 'Đã lưu trữ', disabled: 'Đã tắt', queued: 'Đang xếp hàng', running: 'Đang chạy', completed: 'Đã hoàn tất', verified: 'Đã xác minh', escrow_only: 'Chỉ nhận cọc', retired: 'Ngừng sử dụng', single: 'Duyệt từng hóa đơn', bulk: 'Duyệt hàng loạt', mandate: 'Ủy quyền tự chi', auto_pay: 'Tự chi', ask_first: 'Hỏi trước khi chi', review_only: 'Chỉ đối soát', gate: 'Thanh toán qua PayMatch', prior_payable: 'Công nợ đã trả trước PayMatch',
  owner: 'Chủ chuỗi', accountant: 'Kế toán', store_manager: 'Quản lý quán', ALLOW: 'Được phép chi', DENY: 'Không được chi', REQUIRE_APPROVAL: 'Cần duyệt',
  vendor_contracts: 'Tra cứu hợp đồng nhà cung cấp', price_check: 'Đối chiếu đơn giá', price_history: 'Lịch sử đơn giá', purchase_orders: 'Đơn đặt hàng', goods_receipts: 'Phiếu nhập kho', payables_ledger: 'Sổ công nợ', three_way_match: 'Đối chiếu ba chứng từ', chat_messages: 'Tin nhắn nhà cung cấp', vendor_registry: 'Danh bạ nhà cung cấp', cross_alerts: 'Cảnh báo chéo', official_fraud_list: 'Danh sách cảnh báo gian lận', einvoice_portal: 'Cổng hóa đơn điện tử', tax_id_lookup: 'Tra cứu mã số thuế', tax_risk_list: 'Danh sách rủi ro thuế', utility_bills: 'Hóa đơn điện nước', utility_baseline: 'Mức điện nước thông thường', momo_revenue: 'Doanh thu MoMo', spending_limits: 'Hạn mức chi', payment_policy_preview: 'Kiểm tra điều kiện thanh toán',
  spending_summary: 'Tổng hợp chi tiêu', payment_history: 'Lịch sử thanh toán', invoice_search: 'Tìm hóa đơn', invoice_explain: 'Giải thích hóa đơn', queue_status: 'Hàng chờ duyệt', utility_summary: 'Tổng hợp điện nước', price_trend: 'Xu hướng giá', vendor_stats: 'Thống kê nhà cung cấp', account_balance: 'Số dư ví', daily_digest: 'Tổng hợp tình hình trong ngày', open_blocked_list: 'Mở danh sách bị chặn', invoices: 'Hóa đơn', inbox: 'Thư nhận hóa đơn', supervisor: 'Kế toán trưởng', system: 'Hệ thống', ingest: 'Tiếp nhận hóa đơn',
}
const names = Object.keys(BOTS).filter((id) => id.includes('-')).sort((a, b) => b.length - a.length).join('|')
export const enumLabel = (value: string) => BOTS[value]?.name ?? WORDS[value] ?? value
const words = new RegExp(`(?<![\\w-])(${Object.keys(WORDS).filter((k) => k.includes('_') || k === 'FORBIDDEN' || k === 'UNAUTHENTICATED').join('|')})(?![\\w-])`, 'g')

// Presentation only: structural identifiers remain intact for navigation and API calls.
export function displayText(text: string, invoices: Pick<InvoiceSummary, 'invoice_id' | 'number' | 'vendor_name'>[] = [], businessNames: string[] = []) {
  const known = new Map(invoices.map((i) => [i.invoice_id, `Hóa đơn ${i.number || 'chưa có số'}${i.vendor_name ? ` · ${i.vendor_name}` : ''}`]))
  const atoms: string[] = []
  const protect = (atom: string) => { atoms.push(atom); return `\uE000${atoms.length - 1}\uE001` }
  const protectedText = text.replace(/https?:\/\/[^\s<>]+|[\w.+-]+@[\w.-]+|[\w+-]+(?:\.[\w-]+)+/gi, (atom) => { atoms.push(atom); return `\uE000${atoms.length - 1}\uE001` })
  const namesToKeep = [...businessNames, ...invoices.map((i) => i.vendor_name).filter((name): name is string => !!name)]
    .filter((name) => /\p{L}/u.test(name))
    .sort((a, b) => b.length - a.length)
  const withNames = namesToKeep.length
    ? protectedText.replace(
        new RegExp(`\uE000\\d+\uE001|(?<![\\w-])(?:${namesToKeep.map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})(?![\\w-])`, 'g'),
        (match) => (match.startsWith('\uE000') ? match : protect(match)),
      )
    : protectedText
  const referenced = withNames.replace(/\b[a-z][a-z0-9]*_[A-Za-z0-9_-]+\b/g, (token) => { const label = known.get(token); if (!label) return token; atoms.push(label); return `\uE000${atoms.length - 1}\uE001` })
  const plain = referenced.replace(/\bPayment Gate\b/g, 'cổng thanh toán PayMatch').replace(/(mức độ\s+)(green|yellow|red)\b/g, (_, prefix: string, severity: string) => prefix + ({green:'xanh',yellow:'vàng',red:'đỏ'}[severity]))
    // Model text sometimes leaves a space before a colon ("Hóa đơn hàng hóa :").
    .replace(/ +:/g, ':')
    // Cross-alert findings stored before 01/12 named the alert id; the owner never sees network ids.
    .replace(/\s*\bcxa_[0-9A-HJKMNP-TV-Z]{26}\b/gi, '')
    // Briefs stored before the agent translated the invoice type still say "(loại goods)".
    .replace(/\(loại (goods|utility|software)\)/g, (_, kind: 'goods' | 'utility' | 'software') => `(loại ${{goods:'hàng hóa',utility:'điện nước',software:'phần mềm'}[kind]})`)
    .replace(/\bIdempotency-Key\b/g, 'mã yêu cầu').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/<\/?[A-Za-z_][\w:.-]*(?:\s+[A-Za-z_:][\w:.-]*\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))*\s*\/?>|<!--[\s\S]*?-->|<\?[\s\S]*?\?>/g, ' ')
    .replace(/\bask_([a-z][a-z0-9_-]*)\b/g, (_, id: string) => `Hỏi ${BOTS[id]?.name ?? 'trợ lý'}`)
    .replace(/\b(?:inv|ven|usr|ten|job|pay|pit|apr|exp|sto|wal|cnv|cmg|cmn|tcl|bot|tool|esc|acc|man|vvf|vac|po|grn|doc|msg)_[0-9A-HJKMNP-TV-Z]{26}\b/gi, (id) => known.get(id) ?? 'Chứng từ liên quan')
    .replace(new RegExp(`\\b(${names})\\b`, 'g'), (id) => BOTS[id].name)
    .replace(words, (word) => WORDS[word])
  return humanizeCodes(plain).replace(/\uE000(\d+)\uE001/g, (_, i: string) => {
    const idx = Number(i)
    return idx >= 0 && idx < atoms.length ? atoms[idx] : ''
  })
}
