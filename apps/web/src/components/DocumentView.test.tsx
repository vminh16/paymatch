import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { saveSession } from '../lib/session'
import { buildInvoiceXml } from '../test/invoice-xml'
import { beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import type { Invoice } from '../api/model'
import { toInvoiceView } from '../api/invoices'
import { INVOICES } from '../test/api-fixtures'
import { DocumentView } from './DocumentView'

beforeEach(() => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'self',name:'Lan',role:'owner',store_ids:[]}})
})
afterEach(() => vi.unstubAllGlobals())
const firstInvoice = (): Invoice => toInvoiceView(INVOICES.inv_cups_0412.invoice, INVOICES.inv_cups_0412.findings)
function stored(invoice: Invoice) {
  const p=invoice.parsed
  const xml=buildInvoiceXml({symbol_form:'',symbol:p.symbol,number:p.number,issued_on:p.issued_on,seller:{name:p.untrusted.seller_name,tax_id:p.seller_tax_id,address:p.untrusted.seller_address,bank:p.untrusted.seller_bank_account ?? undefined},buyer:{name:'Người mua',tax_id:p.buyer_tax_id,address:p.untrusted.buyer_address},payment_terms:'',lines:p.lines.map(l=>({sku:l.sku_text,name:l.name,unit:l.unit??'',quantity:l.quantity,unit_price:l.unit_price,vat_rate:l.vat_rate})),other_info:p.untrusted.other_info})
  vi.stubGlobal('fetch',vi.fn(()=>Promise.resolve(new Response(xml,{headers:{'Content-Type':'application/xml'}}))))
  return new QueryClient({defaultOptions:{queries:{retry:false}}})
}

it('T10c6 centers evidence within the document viewport without moving the hidden frame', async () => {
  const invoice = firstInvoice()
  const client = stored(invoice)
  const intoView = vi.spyOn(Element.prototype, 'scrollIntoView')
  const view = (highlight: { field: 'seller' } | null) => <QueryClientProvider client={client}><div style={{ overflowY: 'hidden' }}><div data-testid="document-viewport" style={{ overflowY: 'auto' }}><DocumentView invoice={invoice} highlight={highlight} /></div></div></QueryClientProvider>
  const r = render(view(null))
  await screen.findByText('HÓA ĐƠN GIÁ TRỊ GIA TĂNG')
  const viewport = screen.getByTestId('document-viewport')
  const scroll = vi.fn()
  viewport.scrollTo = scroll
  vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 20, bottom: 120 } as DOMRect)
  Object.defineProperty(viewport, 'clientHeight', { value: 100 })
  vi.spyOn(viewport.querySelector('[data-anchor="seller"]')!, 'getBoundingClientRect').mockReturnValue({ top: 200, bottom: 240 } as DOMRect)
  r.rerender(view({ field: 'seller' }))
  expect(scroll).toHaveBeenCalledWith({ top: 150, behavior: 'smooth' })
  expect(viewport.parentElement!.scrollTop).toBe(0)
  expect(intoView).not.toHaveBeenCalled()
  intoView.mockRestore()
})

it('preserves seller field labels and describes highlights truthfully', async () => {
  const original = firstInvoice()
  const invoice: Invoice = {...original, findings:[{bot_id:'system',severity:'yellow',reason_codes:['CUSTOM'],evidence:[{kind:'invoice_document',where:'Thông tin người bán',text:'Nội dung gốc',anchor:{field:'seller'}}]}], parsed: {...original.parsed, untrusted: {...original.parsed.untrusted, other_info: [
    {field:'Số tài khoản',value:'0123456789'}, {field:'Ngân hàng',value:'ACB'}, {field:'Địa chỉ',value:'Quận 1'},
  ]}}}
  const client = stored(invoice)
  render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null} /></QueryClientProvider>)
  await screen.findByText('HÓA ĐƠN GIÁ TRỊ GIA TĂNG')
  expect(screen.getByText('Số tài khoản:')).toBeInTheDocument()
  expect(screen.getByText('Ngân hàng:')).toBeInTheDocument()
  expect(screen.getByText('Địa chỉ:')).toBeInTheDocument()
  expect(screen.getByText(/Chữ người bán viết được giữ nguyên/)).toBeInTheDocument()
  expect(screen.queryByText(/Mã nội bộ chuyển/)).toBeNull()
})

it('renders a note line with missing amounts without inventing zeros', async () => {
  const invoice=firstInvoice()
  const client=stored(invoice)
  const xml='<HDon><DLHDon><TTChung><KHHDon>C26</KHHDon><SHDon>12</SHDon><NLap>2026-11-30</NLap></TTChung><NDHDon><NBan><Ten>Người bán</Ten></NBan><DSHHDVu><HHDVu><STT>1</STT><THHDVu>Ghi chú giao hàng</THHDVu></HHDVu></DSHHDVu><TToan><TgTTTBSo>110000</TgTTTBSo></TToan></NDHDon></DLHDon></HDon>'
  vi.stubGlobal('fetch',vi.fn(()=>Promise.resolve(new Response(xml,{headers:{'Content-Type':'application/xml'}}))))
  render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Ghi chú giao hàng')).toBeVisible()
  expect(screen.getByText('Chưa có số lượng')).toBeVisible()
  expect(screen.getByText('Chưa có đơn giá')).toBeVisible()
  expect(screen.queryByText('0đ')).toBeNull()
})

it('renders seller markup and status words from the stored XML as safe Vietnamese text', async () => {
  const original=firstInvoice()
  const invoice={...original,parsed:{...original.parsed,untrusted:{...original.parsed.untrusted,seller_name:'<script>blocked</script>'}}}
  const client=stored(invoice)
  const r=render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Bị chặn')).toBeVisible()
  expect(r.container.querySelector('script')).toBeNull()
  expect(r.container.textContent).not.toMatch(/<script>|blocked/)
})

it('shows every nested TTin with its origin and exact bank account text', async () => {
  const invoice = firstInvoice()
  const client = stored(invoice)
  const info = (field: string, value: string) => `<TTKhac><TTin><TTruong>${field}</TTruong><DLieu>${value}</DLieu></TTin></TTKhac>`
  const xml = `<HDon><DLHDon><TTChung/><NDHDon><NBan>${info('SellerBankAccount', '  001234  \n')}</NBan><NMua>${info('DiaChiSuDung', 'Quận 1')}</NMua><DSHHDVu><HHDVu><STT>1</STT>${info('Note', 'Dòng gốc')}</HHDVu></DSHHDVu><TToan/></NDHDon>${info('Memo', 'Cuối hóa đơn')}</DLHDon></HDon>`
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(xml, {headers:{'Content-Type':'application/xml'}}))))
  render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Số tài khoản người bán:')).toBeVisible()
  expect(screen.getByText('001234').textContent).toBe('  001234  \n')
  for (const origin of ['Người bán', 'Người mua', 'Dòng 1', 'Hóa đơn']) expect(screen.getByText(origin)).toBeVisible()
  for (const field of ['Địa chỉ sử dụng:', 'Ghi chú:', 'Nội dung bổ sung:']) expect(screen.getByText(field)).toBeVisible()
  for (const value of ['Quận 1', 'Dòng gốc', 'Cuối hóa đơn']) expect(screen.getByText(value)).toBeVisible()
  expect(screen.queryByText(/SellerBankAccount|DiaChiSuDung|Note:|Memo:/)).toBeNull()
})

it('T13 translates XML field names and retains unknown values verbatim', async () => {
  const invoice = firstInvoice()
  invoice.parsed.untrusted.other_info = [
    {field:'DiaChiSuDung', value:'  Quận 1  '},
    {field:'UnknownInternalTag', value:'Ly nhựa PP 500ml đáy bằng'},
  ]
  const client = stored(invoice)
  const view = render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Địa chỉ sử dụng:')).toBeVisible()
  expect(screen.getByText('Quận 1').textContent).toBe('  Quận 1  ')
  expect(screen.getByText('Ly nhựa PP 500ml đáy bằng')).toBeVisible()
  expect(view.container.textContent).not.toMatch(/DiaChiSuDung|UnknownInternalTag/)
})

it('T13b labels common demo TT78 fields and unknown fields without changing their values', async () => {
  const invoice = firstInvoice()
  invoice.parsed.untrusted.other_info = [
    {field:'SellerBankName', value:'Ngân hàng Mẫu Thành Công'},
    {field:'Amount', value:'1100.000046'},
    {field:'MainCurrency', value:'VND'},
    {field:'InvoiceTemplateID', value:'01GTKT0/001'},
    {field:'UnknownTag', value:'  Nguyên văn tax F12  '},
  ]
  const client = stored(invoice)
  const view = render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Ngân hàng người bán:')).toBeVisible()
  for (const label of ['Số tiền:', 'Đồng tiền thanh toán:', 'Mẫu số hóa đơn:', 'Thông tin khác:']) {
    expect(screen.getByText(label)).toBeVisible()
  }
  for (const value of ['Ngân hàng Mẫu Thành Công', '1100.000046', 'VND', '01GTKT0/001']) {
    expect(screen.getByText(value)).toBeVisible()
  }
  expect(screen.getByText('Nguyên văn tax F12').textContent).toBe('  Nguyên văn tax F12  ')
  expect(view.container.textContent).not.toMatch(/SellerBankName|MainCurrency|InvoiceTemplateID|UnknownTag|Amount/)
})

it('T20 highlights and scrolls to a line resolved from evidence, and marks a document ref without guessing a field', async () => {
  const raw = INVOICES.inv_cups_0412.invoice
  const invoice = toInvoiceView(raw, [{ ...INVOICES.inv_cups_0412.findings[0], evidence: [
    { kind: 'invoice_line', ref_id: raw.lines[0].line_id, tool_call_id: 'call' },
    { kind: 'invoice_document', ref_id: raw.document.document_id, tool_call_id: 'call' },
  ] }])
  const line = invoice.findings[0].evidence.find(e => e.kind === 'invoice_line')!.anchor!
  const doc = invoice.findings[0].evidence.find(e => e.kind === 'invoice_document')!.anchor!
  const client = stored(invoice)
  const view = (highlight: typeof line | null) => <QueryClientProvider client={client}><div data-testid="line-viewport" style={{ overflowY: 'auto' }}><DocumentView invoice={invoice} highlight={highlight} /></div></QueryClientProvider>
  const r = render(view(null))
  await screen.findByText('HÓA ĐƠN GIÁ TRỊ GIA TĂNG')
  const viewport = screen.getByTestId('line-viewport')
  const scroll = vi.fn()
  viewport.scrollTo = scroll
  Object.defineProperty(viewport, 'clientHeight', { value: 100 })
  vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 20, bottom: 120 } as DOMRect)
  const row = viewport.querySelector(`[data-anchor="line:${line.line}"]`)!
  vi.spyOn(row, 'getBoundingClientRect').mockReturnValue({ top: 200, bottom: 240 } as DOMRect)
  r.rerender(view(line))
  expect(row).toHaveClass('ring-2')
  expect(scroll).toHaveBeenCalledWith({ top: 150, behavior: 'smooth' })
  r.rerender(view(doc))
  expect(viewport.querySelector('[data-anchor="document"]')).toHaveClass('ring-2')
  expect(screen.getByRole('note')).toHaveTextContent('chưa xác định một dòng cụ thể')
  expect(viewport.querySelector('[data-anchor="seller_bank_account"]')).not.toHaveClass('ring-2')
})
