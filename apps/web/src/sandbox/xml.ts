import type { InvoiceLine, ParsedInvoice } from './model'

// Build and parse VAT e-invoices with the QĐ 1271 tag tree (docs/04-data/einvoice-xml.md §3).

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

export class XmlUnparseable extends Error {
  constructor(detail: string) {
    super(`XML_UNPARSEABLE: ${detail}`)
  }
}

export function parseInvoiceXml(xml: string): ParsedInvoice {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  if (doc.getElementsByTagName('parsererror').length > 0) throw new XmlUnparseable('không đọc được cấu trúc XML')
  const root = doc.getElementsByTagName('DLHDon')[0]
  if (!root) throw new XmlUnparseable('thiếu thẻ DLHDon')
  const first = (parent: Element | Document, name: string) => parent.getElementsByTagName(name)[0] ?? null
  const text = (parent: Element | null, name: string) => (parent ? first(parent, name)?.textContent?.trim() ?? '' : '')
  const num = (parent: Element | null, name: string) => {
    const raw = text(parent, name)
    const n = Number(raw)
    if (raw === '' || Number.isNaN(n)) throw new XmlUnparseable(`thẻ ${name} không phải số`)
    return n
  }

  const general = first(root, 'TTChung')
  const seller = first(root, 'NBan')
  const buyer = first(root, 'NMua')
  const totals = first(root, 'TToan')
  if (!general || !seller || !totals) throw new XmlUnparseable('thiếu TTChung, NBan hoặc TToan')
  const currency = text(general, 'DVTTe')
  if (currency && currency !== 'VND') throw new XmlUnparseable('v1 chỉ nhận VND')

  const lines: InvoiceLine[] = Array.from(root.getElementsByTagName('HHDVu')).map((el, i) => ({
    position: Number(text(el, 'STT')) || i + 1,
    sku_text: text(el, 'MHHDVu') || null,
    name: text(el, 'THHDVu'),
    unit: text(el, 'DVTinh') || null,
    quantity: num(el, 'SLuong'),
    unit_price: num(el, 'DGia'),
    amount_vnd: num(el, 'ThTien'),
    vat_rate: text(el, 'TSuat'),
  }))
  const bankNumber = text(seller, 'STKNHang')
  // TTKhac directly under DLHDon (not the ones nested in NBan/NMua) carries the seller's free text.
  const otherBlock = Array.from(root.children).find((c) => c.tagName === 'TTKhac') ?? null
  const otherInfo = otherBlock
    ? Array.from(otherBlock.getElementsByTagName('TTin')).map((t) => ({ field: text(t, 'TTruong'), value: text(t, 'DLieu') }))
    : []

  return {
    seller_tax_id: text(seller, 'MST'),
    symbol: text(general, 'KHMSHDon') + text(general, 'KHHDon'),
    number: text(general, 'SHDon'),
    issued_on: text(general, 'NLap'),
    buyer_tax_id: text(buyer, 'MST'),
    lines,
    subtotal_vnd: num(totals, 'TgTCThue'),
    vat_total_vnd: num(totals, 'TgTThue'),
    total_vnd: num(totals, 'TgTTTBSo'),
    untrusted: {
      seller_name: text(seller, 'Ten'),
      seller_address: text(seller, 'DChi'),
      buyer_address: text(buyer, 'DChi'),
      seller_bank_account: bankNumber ? { number: bankNumber, bank_name: text(seller, 'TNHang'), holder: null } : null,
      other_info: otherInfo,
    },
  }
}

// Arithmetic ingest must check (einvoice-xml.md §4): each line, and subtotal + VAT = total. Rounding ≤ 1đ.
export function arithmeticOk(p: ParsedInvoice): boolean {
  const linesOk = p.lines.every((l) => Math.abs(l.quantity * l.unit_price - l.amount_vnd) <= 1)
  const sum = p.lines.reduce((s, l) => s + l.amount_vnd, 0)
  return linesOk && Math.abs(sum - p.subtotal_vnd) <= 1 && Math.abs(p.subtotal_vnd + p.vat_total_vnd - p.total_vnd) <= 1
}
