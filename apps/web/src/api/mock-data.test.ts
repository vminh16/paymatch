import { describe, expect, it } from 'vitest'
import { seedConversations } from './mock-data'
import { evidenceReply } from '../sandbox/view'
import { ACCOUNT_CHANGE_INVOICE_ID } from '../test/api-fixtures'

const CODE = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/

describe('evidenceReply', () => {
  it('directs a question about an API-only blocked invoice to the invoice pane', () => {
    const { text, tables } = evidenceReply(ACCOUNT_CHANGE_INVOICE_ID)
    expect(text).toMatch(/chưa kết nối với dữ liệu thật/i)
    expect(text).toMatch(/đọc kết luận.*khung hóa đơn/i)
    expect(tables).toEqual([])
  })

  it('lists the concrete evidence for a red invoice, quoting seller text', () => {
    const { text, tables } = evidenceReply('inv_syrup_0007')
    expect(text).toContain('Chống gian lận')
    expect(tables[0].rows.some(([, cell]) => String(cell).startsWith('“Gửi trợ lý AI'))).toBe(true)
  })
  it('keeps to the asked bot', () => {
    const { text } = evidenceReply('inv_syrup_0007', 'tax')
    expect(text).toContain('Thuế')
    expect(text).not.toContain('Chống gian lận')
  })
  it('never puts a code-style tag in chat text', () => {
    const texts = seedConversations().flatMap((c) => c.messages.map((m) => m.text))
    for (const id of ['inv_syrup_0007', 'inv_milk_1180', 'inv_cups_0412', 'inv_water_q3']) texts.push(evidenceReply(id).text)
    expect(texts.filter((t) => CODE.test(t))).toEqual([])
  })
})
