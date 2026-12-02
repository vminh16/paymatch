import { render, cleanup } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { displayText, enumLabel } from './display-text'
import { EvidenceList } from '../components/Evidence'
import { operationMessage } from '../api/operation-errors'
import { ApiError } from '../api/http'

afterEach(cleanup)
const tokens = 'PRICE_ABOVE_CONTRACT inv_01M88D3C06B97Y4G0S9W8BVKNG ven_01M88D3C06B97Y4G0S9W8BVKNG pending_approval bank_transfer chief-accountant spending_summary <TTKhac>tax</TTKhac>'
it('removes internal identifiers, tags, enums, tools and bot names from rendered answers and table cells', () => {
  const view = render(<table><caption>{displayText(tokens, [])}</caption><tbody><tr><td>{displayText(tokens, [])}</td></tr></tbody></table>)
  expect(view.container.textContent).not.toMatch(/PRICE_ABOVE_CONTRACT|\b(?:inv|ven|tool|bot)_\w+|pending_approval|bank_transfer|chief-accountant|spending_summary|TTKhac/)
})
it('evidence locations, quotes and write errors cannot expose internal tokens', () => {
  const view = render(<><EvidenceList items={[{ kind: 'tool_call', where: tokens, text: "Nội dung người bán", quote: true }]} /><p>{operationMessage(new ApiError(400, 'VALIDATION_FAILED', `Không hợp lệ: ${tokens}`))}</p></>)
  expect(view.container.textContent).not.toMatch(/inv_secret|ven_secret|pending_approval|spending_summary|TTKhac/)
})

it('keeps numerical comparisons and labels assistant tools including unknown bots', () => {
  expect(displayText('Số lượng <10 hộp, tổng >5.000.000đ')).toBe('Số lượng <10 hộp, tổng >5.000.000đ')
  expect(displayText('ask_accounts-payable ask_unknown-bot')).toBe('Hỏi Công nợ phải trả Hỏi trợ lý')
})

it.each([
  'Công ty Gate software new goods',
  'Quán Open Kitchen, bia Held OK',
  'Gửi qua e-mail: ke_toan@cong_ty.vn',
  'Tệp hoa_don_11.pdf',
  'Sữa new zealand, bulk goods, single origin',
  'Cô Ba mở quán active',
  'https://example.vn/unknown_code.pdf unknown_code inv_word tool_word',
])('preserves ordinary prose and opaque business atoms: %s', (text) => {
  expect(displayText(text)).toBe(text)
})
it('keeps unprefixed numbers and protects known business names inside generated prose', () => {
  expect(displayText('Tài khoản 00000000000000000000000000')).toBe('Tài khoản 00000000000000000000000000')
  expect(displayText('NCC tax pending_approval', [], ['tax'])).toBe('NCC tax Chờ duyệt')
})
it('protecting a short business name never splits a known internal token', () => {
  expect(displayText('A: PRICE_ABOVE_CONTRACT', [], ['A'])).toBe('A: giá cao hơn hợp đồng')
})
it('keeps URLs and email atoms intact when they contain a protected business name', () => {
  const text='https://tax.vn/pending_approval.pdf tax@pending_approval.vn'
  expect(displayText(text, [], ['tax'])).toBe(text)
})

it('keeps ordinary bot words in prose and maps whole bot fields', () => {
  expect(displayText('tax procurement treasury')).toBe('tax procurement treasury')
  expect(enumLabel('tax')).toBe('Thuế')
  expect(enumLabel('treasury')).toBe('Thủ quỹ')
})

it('labels known diagnostics in streamed sentences without changing ordinary bot words', () => {
  expect(displayText('invoice_account_match: not_in_registry; delta_pct; out_of_range; mức độ green; Payment Gate; tax procurement treasury')).toBe('Đối chiếu tài khoản hóa đơn: không có trong danh bạ; chênh lệch phần trăm; ngoài mức thông thường; mức độ xanh; cổng thanh toán PayMatch; tax procurement treasury')
  expect(displayText('daily_digest open_blocked_list')).toBe('Tổng hợp tình hình trong ngày Mở danh sách bị chặn')
  expect(displayText('Công ty Gate Foods · daily@example.com')).toBe('Công ty Gate Foods · daily@example.com')
})

it('keeps normal quoted evidence readable while hiding document tags and internal codes in chat and invoice evidence', () => {
  const view=render(<EvidenceList items={[{kind:'invoice_document',where:'Hóa đơn gốc',text:'Giao 12 thùng ngày 30/11/2026',quote:true},{kind:'invoice_document',where:'Hóa đơn gốc',text:'<script>NON_XML_SOURCE</script>',quote:true}]} />)
  expect(view.container).toHaveTextContent('Giao 12 thùng ngày 30/11/2026')
  expect(view.container.textContent).not.toMatch(/<script>|NON_XML_SOURCE/)
  expect(view.container.querySelector('script')).toBeNull()
})

it('preserves dotted VND amounts even with numeric businessNames and never renders undefined (Blocking 1)', () => {
  expect(displayText('4.214.333đ', [], ['0', '1', '14'])).toBe('4.214.333đ')
  expect(displayText('Xanh 2 hóa đơn, 38.500.000đ; ví 276.085.667đ', [], ['0', '1', '14'])).toBe(
    'Xanh 2 hóa đơn, 38.500.000đ; ví 276.085.667đ',
  )
  // Even if a stray U+E000 placeholder arrives, displayText never produces literal 'undefined'
  expect(displayText('\uE0000\uE001')).not.toContain('undefined')
})

it('labels a new invoice as unanalysed in status cells while preserving ordinary business prose', () => {
  expect(enumLabel('new')).toBe('Chưa phân tích')
  expect(enumLabel('paid')).toBe('Đã chi')
  expect(displayText('Sữa new zealand, new goods')).toBe('Sữa new zealand, new goods')
})
