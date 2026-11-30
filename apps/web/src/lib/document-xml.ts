import type { InvoiceLine, ParsedInvoice } from '../sandbox/model'

type ReadableLine = Omit<InvoiceLine, 'quantity' | 'unit_price' | 'amount_vnd'> & { quantity: number | null; unit_price: number | null; amount_vnd: number | null }
export type ReadableInvoice = Omit<ParsedInvoice, 'untrusted' | 'lines' | 'subtotal_vnd' | 'vat_total_vnd' | 'total_vnd'> & { untrusted: Omit<ParsedInvoice['untrusted'], 'other_info'> & { other_info: { field: string; value: string; source?: string }[] }; lines: ReadableLine[]; subtotal_vnd: number | null; vat_total_vnd: number | null; total_vnd: number | null }

export class XmlUnparseable extends Error {
  constructor(detail: string) {
    super(`XML_UNPARSEABLE: ${detail}`)
  }
}

export function parseInvoiceXml(xml: string): ReadableInvoice {
  if (/<!DOCTYPE|<!ENTITY/i.test(xml)) throw new XmlUnparseable('chứng từ không hỗ trợ khai báo ngoài')
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  if (doc.getElementsByTagName('parsererror').length > 0) throw new XmlUnparseable('không đọc được cấu trúc XML')
  const root = doc.getElementsByTagName('DLHDon')[0]
  if (!root) throw new XmlUnparseable('thiếu thẻ DLHDon')
  const first = (parent: Element | Document, name: string) => parent.getElementsByTagName(name)[0] ?? null
  const text = (parent: Element | null, name: string) => (parent ? first(parent, name)?.textContent?.trim() ?? '' : '')
  const num = (parent: Element | null, name: string) => {
    const raw = text(parent, name)
    if (raw === '') return null
    const n = Number(raw)
    if (!Number.isFinite(n)) throw new XmlUnparseable(`thẻ ${name} không phải số`)
    return n
  }

  const general = first(root, 'TTChung')
  const seller = first(root, 'NBan')
  const buyer = first(root, 'NMua')
  const totals = first(root, 'TToan')
  if (!general || !seller || !totals) throw new XmlUnparseable('thiếu TTChung, NBan hoặc TToan')
  const currency = text(general, 'DVTTe')
  if (currency && currency !== 'VND') throw new XmlUnparseable('v1 chỉ nhận VND')

  const lines: ReadableLine[] = Array.from(root.getElementsByTagName('HHDVu')).map((el, i) => ({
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
  const otherInfo = Array.from(root.getElementsByTagName('TTin')).map((t) => {
    const origin = t.closest('HHDVu, NBan, NMua')
    const source = origin?.tagName === 'HHDVu' ? `Dòng ${text(origin, 'STT')}` : origin?.tagName === 'NBan' ? 'Người bán' : origin?.tagName === 'NMua' ? 'Người mua' : 'Hóa đơn'
    return { field: text(t, 'TTruong'), value: first(t, 'DLieu')?.textContent ?? '', source }
  })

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

