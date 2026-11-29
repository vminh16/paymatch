import { expect, it } from 'vitest'
import { ApiError } from './http'
import { operationMessage } from './operation-errors'

// The server's own Vietnamese reason is the truthful one; generic wording is only for what it cannot explain.
it.each([
  [409, 'INVALID_STATE', 'Hóa đơn không ở trạng thái được hủy lịch.'],
  [422, 'GATE_DENIED', 'Chưa có tài khoản nhận tiền hợp lệ.'],
  [400, 'VALIDATION_FAILED', 'Nhà cung cấp chưa có số điện thoại lưu sẵn.'],
  [404, 'NOT_FOUND', 'Không tìm thấy yêu cầu xác minh.'],
])('keeps the Vietnamese reason of a %s %s', (status, code, detail) => {
  expect(operationMessage(new ApiError(status, code, detail))).toBe(detail)
})

it.each([
  [new ApiError(409, 'INVALID_STATE', 'Mandate hiện tại đang ở chế độ review_only.', [{ field: 'mandate', code: 'MANDATE_REVIEW_ONLY' }]), /Chỉ đối soát/],
  [new ApiError(409, 'IDEMPOTENCY_KEY_REUSED', 'Idempotency-Key đã được dùng.'), /trùng với một thao tác trước/],
  [new ApiError(423, 'KILL_SWITCH_ACTIVE', 'Kill switch active'), /tạm khóa/],
])('explains %o in plain words', (error, expected) => {
  const message = operationMessage(error)
  expect(message).toMatch(expected)
  expect(message).not.toMatch(/review_only|Idempotency|Kill switch|thử lại sau khi xem trước/)
})

it('does not show an English server detail or a server crash text', () => {
  expect(operationMessage(new ApiError(409, 'INVALID_STATE', 'Already decided'))).not.toContain('Already')
  expect(operationMessage(new ApiError(503, 'UPSTREAM_UNAVAILABLE', 'Không kết nối được Payment Gate: timed out'), 'read')).not.toContain('timed out')
})

it('says a failed OTP check did not verify, not that data failed to load', () => {
  expect(operationMessage(new TypeError('Failed to fetch'), 'challenge')).toMatch(/Chưa xác thực được/)
})
