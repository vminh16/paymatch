import { displayText } from '../lib/display-text'
import { ApiError } from './http'

export const uncertainWrite = (error: unknown) => !(error instanceof ApiError) || error.status >= 500

export function operationMessage(error: unknown, context: 'read' | 'write' | 'challenge' = 'write'): string {
  if (context === 'write' && uncertainWrite(error)) return 'Chưa rõ kết quả thao tác. Hãy kiểm tra kết quả từ máy chủ trước khi thử lại.'
  if (!(error instanceof ApiError)) return context === 'challenge' ? 'Mất kết nối. Chưa xác thực được; vui lòng thử lại.' : 'Mất kết nối. Không tải được dữ liệu; vui lòng thử lại.'
  const codes = [error.code, ...error.errors.map((e) => e.code)]
  if (context === 'challenge' && ['TOKEN_EXPIRED', 'NOT_FOUND', 'INVALID_STATE'].includes(error.code)) return 'Mã xác thực đã hết hạn hoặc đã dùng. Hãy xin mã mới.'
  if (codes.includes('PERSONAL_ACCOUNT_NOT_ALLOWED')) return 'Tên tài khoản phải trùng tên nhà cung cấp.'
  if (codes.includes('MANDATE_CHANGED')) return 'Quy tắc chi tiền đã thay đổi. Hãy kiểm tra quy tắc và lấy bản xem trước mới.'
  if (codes.includes('STEP_UP_INVALID') || codes.includes('STEP_UP_REQUIRED')) return 'Xác thực chưa được chấp nhận. Hãy xác thực lại.'
  if (codes.includes('FORBIDDEN') || codes.includes('ROLE_NOT_ALLOWED')) return 'Bạn không có quyền thực hiện thao tác này.'
  if (codes.includes('UNAUTHENTICATED') || codes.includes('TOKEN_EXPIRED')) return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại để xác thực MoMo.'
  if (codes.includes('MANDATE_REVIEW_ONLY')) return 'Quy tắc chi tiền đang ở chế độ Chỉ đối soát; PayMatch không phát lệnh chi.'
  if (codes.includes('IDEMPOTENCY_KEY_REUSED')) return 'Yêu cầu này trùng với một thao tác trước. Hãy tải lại dữ liệu rồi làm lại.'
  if (codes.includes('KILL_SWITCH_ACTIVE')) return 'Hệ thống đang tạm khóa thao tác này (công tắc dừng khẩn cấp). Chưa thực hiện.'
  if (error.code === 'MANDATE_ABOVE_PLATFORM_CEILING') return 'Hạn mức vượt trần MoMo. Hãy giảm hạn mức và xác thực lại.'
  // merchant-api writes its refusal reasons in Vietnamese for the user: keep the concrete one.
  if (error.status < 500 && /[À-ỹ]/.test(error.message)) return displayText(error.message)
  if (error.status === 404) return 'Không tìm thấy dữ liệu hoặc bạn không có quyền xem. Hãy tải lại.'
  if (error.status === 409) return 'Bản xem trước đã hết hạn, đã dùng hoặc dữ liệu đã thay đổi. Hãy lấy bản xem trước mới.'
  if (error.code === 'GATE_DENIED') return 'Cổng thanh toán PayMatch không chấp nhận thao tác. Hãy tải lại và kiểm tra điều kiện.'
  if (error.status === 422 || error.code === 'VALIDATION_FAILED') return 'Dữ liệu chưa được chấp nhận. Hãy kiểm tra thông tin và thử lại.'
  if (error.status === 503) return 'Dịch vụ tạm thời không kết nối được. Hãy tải lại dữ liệu.'
  return context === 'read' ? 'Không tải được dữ liệu. Vui lòng thử lại.' : 'Chưa thực hiện được thao tác. Vui lòng thử lại.'
}
