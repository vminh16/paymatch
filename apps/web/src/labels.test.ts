import { describe, expect, it } from 'vitest'
import { humanizeCodes, reasonLabel, STATUS_LABEL } from './labels'

describe('reasonLabel', () => {
  it('translates known codes', () => expect(reasonLabel('PAYEE_CHANGE_REQUEST')).toBe('Yêu cầu đổi tài khoản nhận'))
  it('never shows an unknown enum to the user', () => expect(reasonLabel('SOMETHING_NEW')).toBe('Cần xem thêm'))
})

describe('humanizeCodes', () => {
  it('replaces codes inside a sentence with plain words', () => {
    expect(humanizeCodes('Hóa đơn bị khóa với PAYEE_CHANGE_REQUEST.')).toBe('Hóa đơn bị khóa với yêu cầu đổi tài khoản nhận.')
  })
  it('preserves unknown words', () => {
    expect(humanizeCodes('Lỗi NEW_THING_X')).toBe('Lỗi NEW_THING_X')
  })
  it('keeps normal uppercase words and invoice symbols', () => {
    expect(humanizeCodes('Hóa đơn 1C25TMP của NCC, VAT 8%')).toBe('Hóa đơn 1C25TMP của NCC, VAT 8%')
  })
})

it('labels collected invoices without changing paid and owner-approval labels used by history and decisions', () => {
  expect(STATUS_LABEL.new).toBe('Chưa phân tích')
  expect(STATUS_LABEL.paid).toBe('Đã chi')
  expect(STATUS_LABEL.pending_approval).toBe('Chờ duyệt')
})

it('uses business wording and safe fallbacks for future reason codes', async () => {
  const { reasonLabel, conceptHelp } = await import('./labels')
  expect(reasonLabel('BOT_INVALID_OUTPUT')).toMatch(/kiểm tra lại/)
  expect(reasonLabel('HIDDEN_INSTRUCTION')).toMatch(/người bán/)
  expect(reasonLabel('FUTURE_REASON')).toBe('Cần xem thêm')
  expect(reasonLabel('FUTURE_REASON')).not.toContain('FUTURE_REASON')
  expect(conceptHelp('future_concept')).not.toContain('future_concept')
  expect(reasonLabel('PRICE_ABOVE_CONTRACT')).toBe('Giá cao hơn hợp đồng')
})

it('maps all source families, legacy snapshots and unknown sources without guessing channels', async () => {
  const { sourceLabel, snapshotTime } = await import('./labels')
  expect(sourceLabel('scenario')).toBe('Tiếp nhận hóa đơn')
  expect(sourceLabel('Kịch bản mô phỏng')).toBe('Tiếp nhận hóa đơn')
  expect(sourceLabel('email')).toBe('Email')
  expect(sourceLabel('upload')).toBe('Tải lên')
  expect(sourceLabel('einvoice_portal')).toBe('Cổng hóa đơn điện tử')
  expect(sourceLabel('chat')).toBe('Zalo')
  expect(sourceLabel('future_source')).toBe('Nguồn khác')
  expect(snapshotTime('2026-12-01T01:24:00Z')).toContain('08:24')
  expect(snapshotTime('')).toBe('chưa có thời điểm')
})
