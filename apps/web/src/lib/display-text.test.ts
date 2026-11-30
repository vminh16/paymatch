import { describe, expect, it } from 'vitest'
import { displayText } from './display-text'

describe('displayText', () => {
  it('translates the invoice type in briefs stored before the agent did', () => {
    expect(displayText('Kết quả kiểm tra hóa đơn (loại goods): đã nhận 3 báo cáo bot.')).toContain('(loại hàng hóa)')
    expect(displayText('(loại utility)')).toContain('(loại điện nước)')
  })
})
