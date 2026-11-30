import { describe, expect, it } from 'vitest'
import { displayText } from './display-text'

describe('displayText', () => {
  it('drops the stray space before a colon', () => {
    expect(displayText('Hóa đơn hàng hóa : tổng 8.800.000 đ')).toBe('Hóa đơn hàng hóa: tổng 8.800.000 đ')
  })

  it('drops a cross-alert id from stored findings', () => {
    expect(displayText('Hóa đơn khớp cảnh báo chéo cxa_01M8PXDV37Z5RTAF7A9SEV0AAC trên mạng lưới MoMo.')).toBe('Hóa đơn khớp cảnh báo chéo trên mạng lưới MoMo.')
  })

  it('translates the invoice type in briefs stored before the agent did', () => {
    expect(displayText('Kết quả kiểm tra hóa đơn (loại goods): đã nhận 3 báo cáo bot.')).toContain('(loại hàng hóa)')
    expect(displayText('(loại utility)')).toContain('(loại điện nước)')
  })
})
