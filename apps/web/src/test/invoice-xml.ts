// Builds a VAT e-invoice with the QĐ 1271 tag tree (docs/04-data/einvoice-xml.md §3) for component tests.

export type InvoiceSpec = {
  symbol_form: string // KHMSHDon, "1" = GTGT
  symbol: string // KHHDon
  number: string
  issued_on: string
  seller: { name: string; tax_id: string; address: string; bank?: { number: string; bank_name: string } }
  buyer: { name: string; tax_id: string; address: string }
  payment_terms: string
  lines: { sku: string | null; name: string; unit: string; quantity: number; unit_price: number; vat_rate: string }[]
  other_info?: { field: string; value: string }[]
}

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
const vatOf = (amount: number, rate: string) => (rate.endsWith('%') ? Math.round((amount * parseFloat(rate)) / 100) : 0)

export function buildInvoiceXml(spec: InvoiceSpec): string {
  const lines = spec.lines.map((l, i) => ({ ...l, amount: l.quantity * l.unit_price, position: i + 1 }))
  const subtotal = lines.reduce((s, l) => s + l.amount, 0)
  const vat = lines.reduce((s, l) => s + vatOf(l.amount, l.vat_rate), 0)
  const tag = (name: string, value: string | number) => `<${name}>${esc(String(value))}</${name}>`
  const other = (spec.other_info ?? []).map((o) => `<TTin>${tag('TTruong', o.field)}${tag('KDLieu', 'string')}${tag('DLieu', o.value)}</TTin>`).join('')
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<HDon><DLHDon>',
    `<TTChung>${tag('PBan', '2.1.0')}${tag('THDon', 'Hóa đơn giá trị gia tăng')}${tag('KHMSHDon', spec.symbol_form)}${tag('KHHDon', spec.symbol)}${tag('SHDon', spec.number)}${tag('NLap', spec.issued_on)}${tag('DVTTe', 'VND')}${tag('HTTToan', spec.payment_terms)}${tag('MSTTCGP', '0101243150')}</TTChung>`,
    '<NDHDon>',
    `<NBan>${tag('Ten', spec.seller.name)}${tag('MST', spec.seller.tax_id)}${tag('DChi', spec.seller.address)}${spec.seller.bank ? tag('STKNHang', spec.seller.bank.number) + tag('TNHang', spec.seller.bank.bank_name) : ''}</NBan>`,
    `<NMua>${tag('Ten', spec.buyer.name)}${tag('MST', spec.buyer.tax_id)}${tag('DChi', spec.buyer.address)}</NMua>`,
    `<DSHHDVu>${lines.map((l) => `<HHDVu>${tag('TChat', 1)}${tag('STT', l.position)}${l.sku ? tag('MHHDVu', l.sku) : ''}${tag('THHDVu', l.name)}${tag('DVTinh', l.unit)}${tag('SLuong', l.quantity)}${tag('DGia', l.unit_price)}${tag('ThTien', l.amount)}${tag('TSuat', l.vat_rate)}</HHDVu>`).join('')}</DSHHDVu>`,
    `<TToan>${tag('TgTCThue', subtotal)}${tag('TgTThue', vat)}${tag('TgTTTBSo', subtotal + vat)}${tag('TgTTTBChu', 'Bằng chữ theo số tiền')}</TToan>`,
    '</NDHDon>',
    other ? `<TTKhac>${other}</TTKhac>` : '',
    '</DLHDon></HDon>',
  ].join('')
}
