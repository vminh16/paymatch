import { expect, it } from 'vitest'
import { uploadSourceLabel } from './upload-metadata'

it('keeps real upload names and replaces internal identifiers with Vietnamese sources', () => {
  expect(uploadSourceLabel('receipt.pdf', 'upload')).toBe('receipt.pdf')
  expect(uploadSourceLabel('bill_01M88CMHND5A2ET0YSWY4D3S90.xml', 'bill_pay')).toBe('Hóa đơn MoMo')
  expect(uploadSourceLabel('inv_01M88CMHND5A2ET0YSWY4D3S90.pdf', 'scenario')).toBe('Chứng từ mô phỏng')
  expect(uploadSourceLabel('550e8400-e29b-41d4-a716-446655440000.pdf', 'scenario')).toBe('Chứng từ mô phỏng')
})

it.each(['manual-entry-6af9eda4-56af-4637-95dd-fca293e9b8e8.pdf', 'bill_01M88CMHND5A2ET0YSWY4D3S90.xml'])('preserves any user-chosen filename: %s', (filename) => {
  expect(uploadSourceLabel(filename, 'upload')).toBe(filename)
})
it('describes email and sim documents by source regardless of filename', () => {
  expect(uploadSourceLabel('receipt.pdf', 'email')).toBe('Chứng từ qua email')
  expect(uploadSourceLabel('receipt.pdf', 'scenario')).toBe('Chứng từ mô phỏng')
})
