import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { saveSession } from '../lib/session'
import { buildInvoiceXml } from '../sandbox/xml'
import { beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import * as core from '../sandbox/core'
import { seedState } from '../sandbox/seed'
import type { Invoice } from '../sandbox/model'
import { DocumentView } from './DocumentView'

beforeEach(() => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'self',name:'Lan',role:'owner',store_ids:[]}})
})
afterEach(() => vi.unstubAllGlobals())
function stored(invoice: Invoice) {
  const p=invoice.parsed
  const xml=buildInvoiceXml({symbol_form:'',symbol:p.symbol,number:p.number,issued_on:p.issued_on,seller:{name:p.untrusted.seller_name,tax_id:p.seller_tax_id,address:p.untrusted.seller_address,bank:p.untrusted.seller_bank_account ?? undefined},buyer:{name:'Người mua',tax_id:p.buyer_tax_id,address:p.untrusted.buyer_address},payment_terms:'',lines:p.lines.map(l=>({sku:l.sku_text,name:l.name,unit:l.unit??'',quantity:l.quantity,unit_price:l.unit_price,vat_rate:l.vat_rate})),other_info:p.untrusted.other_info})
  vi.stubGlobal('fetch',vi.fn(()=>Promise.resolve(new Response(xml,{headers:{'Content-Type':'application/xml'}}))))
  return new QueryClient({defaultOptions:{queries:{retry:false}}})
}

it('T10c6 centers evidence within the document viewport without moving the hidden frame', async () => {
  core.initSandbox(seedState)
  const invoice = core.getState().invoices[0]!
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
  core.initSandbox(seedState)
  const original = core.getState().invoices[0]!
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
  core.initSandbox(seedState)
  const invoice=core.getState().invoices[0]!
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
  core.initSandbox(seedState)
  const original=core.getState().invoices[0]!
  const invoice={...original,parsed:{...original.parsed,untrusted:{...original.parsed.untrusted,seller_name:'<script>blocked</script>'}}}
  const client=stored(invoice)
  const r=render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('Bị chặn')).toBeVisible()
  expect(r.container.querySelector('script')).toBeNull()
  expect(r.container.textContent).not.toMatch(/<script>|blocked/)
})

it('shows every nested TTin with its origin and exact bank account text', async () => {
  core.initSandbox(seedState)
  const invoice = core.getState().invoices[0]!
  const client = stored(invoice)
  const info = (field: string, value: string) => `<TTKhac><TTin><TTruong>${field}</TTruong><DLieu>${value}</DLieu></TTin></TTKhac>`
  const xml = `<HDon><DLHDon><TTChung/><NDHDon><NBan>${info('SellerBankAccount', '  001234  \n')}</NBan><NMua>${info('DiaChiSuDung', 'Quận 1')}</NMua><DSHHDVu><HHDVu><STT>1</STT>${info('Note', 'Dòng gốc')}</HHDVu></DSHHDVu><TToan/></NDHDon>${info('Memo', 'Cuối hóa đơn')}</DLHDon></HDon>`
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(xml, {headers:{'Content-Type':'application/xml'}}))))
  render(<QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider>)
  expect(await screen.findByText('SellerBankAccount:')).toBeVisible()
  expect(screen.getByText('001234').textContent).toBe('  001234  \n')
  for (const origin of ['Người bán', 'Người mua', 'Dòng 1', 'Hóa đơn']) expect(screen.getByText(origin)).toBeVisible()
  for (const field of ['DiaChiSuDung:', 'Note:', 'Memo:']) expect(screen.getByText(field)).toBeVisible()
})
