import { describe, expect, it } from 'vitest'
import { humanizeCodes, reasonLabel } from './labels'

describe('reasonLabel', () => {
  it('translates known codes', () => expect(reasonLabel('PAYEE_CHANGE_REQUEST')).toBe('Yêu cầu đổi tài khoản nhận'))
  it('never shows an unknown enum to the user', () => expect(reasonLabel('SOMETHING_NEW')).toBe('Cần xem thêm'))
})

describe('humanizeCodes', () => {
  it('replaces codes inside a sentence with plain words', () => {
    expect(humanizeCodes('Hóa đơn bị khóa với PAYEE_CHANGE_REQUEST.')).toBe('Hóa đơn bị khóa với yêu cầu đổi tài khoản nhận.')
  })
  it('hides unknown codes too', () => {
    expect(humanizeCodes('Lỗi NEW_THING_X')).toBe('Lỗi cần xem thêm')
  })
  it('keeps normal uppercase words and invoice symbols', () => {
    expect(humanizeCodes('Hóa đơn 1C25TMP của NCC, VAT 8%')).toBe('Hóa đơn 1C25TMP của NCC, VAT 8%')
  })
})
