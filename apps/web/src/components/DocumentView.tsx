import { sourceLabel } from '../labels'
import { useQuery } from '@tanstack/react-query'
import { getDocument } from '../api/documents'
import { operationMessage } from '../api/operation-errors'
import { readSession } from '../lib/session'
import { parseInvoiceXml, type ReadableInvoice } from '../lib/document-xml'
import { documentText as displayText } from '../lib/document-text'
import { ManualFieldsForm } from './ManualFieldsForm'

import { useEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '../lib/cn'
import { vnd } from '../lib/format'
import { scrollWithin } from '../lib/scroll'
import type { DocField, Evidence, Invoice } from '../api/model'

const XML_FIELD_LABELS: Record<string, string> = {
  DiaChiSuDung: 'Địa chỉ sử dụng', SellerBankAccount: 'Số tài khoản người bán',
  SellerBankName: 'Ngân hàng người bán', BankAccount: 'Số tài khoản', BankName: 'Ngân hàng',
  Amount: 'Số tiền', MainCurrency: 'Đồng tiền thanh toán', InvoiceTemplateID: 'Mẫu số hóa đơn',
  CQT: 'Cơ quan thuế', CanCuPhapLy: 'Căn cứ pháp lý', ComplianceNote: 'Ghi chú tuân thủ',
  GhiChuThanhToan: 'Ghi chú thanh toán', HuongDanChuyenKhoan: 'Hướng dẫn chuyển khoản',
  KetQuaDoiSoat: 'Kết quả đối soát', KeySearch: 'Thông tin tra cứu', MaTraCuu: 'Mã tra cứu',
  MaThamChieu: 'Mã tham chiếu', Ref: 'Tham chiếu', MoTaChungTu: 'Mô tả chứng từ',
  PheDuyetNoiBo: 'Phê duyệt nội bộ', QuyDoiDonVi: 'Quy đổi đơn vị',
  TTThanhToan: 'Thông tin thanh toán', TgTTTBSo: 'Tổng thanh toán',
  TongDaiXacMinh: 'Tổng đài xác minh', sumOfTotalLineAmountWithoutVAT: 'Tổng tiền hàng chưa thuế',
  Note: 'Ghi chú', Memo: 'Nội dung bổ sung', STKNHang: 'Số tài khoản', TNHang: 'Ngân hàng',
  'Số tài khoản': 'Số tài khoản', 'Ngân hàng': 'Ngân hàng', 'Địa chỉ': 'Địa chỉ',
  'Ghi chú': 'Ghi chú', 'Mô tả': 'Mô tả',
}

type Anchor = Evidence['anchor']
type Marks = { flagged: Map<string, 'red' | 'yellow'>; focus: string | null }

function Mark({ id, marks, children, className }: { id: string; marks: Marks; children: ReactNode; className?: string }) {
  const tone = marks.flagged.get(id)
  return (
    <div
      data-anchor={id}
      className={cn('rounded-md transition-colors', tone && '-mx-1.5 px-1.5 py-0.5', tone === 'red' && 'bg-red-soft/70', tone === 'yellow' && 'bg-amber-soft/80', marks.focus === id && 'ring-2 ring-ink/70', className)}
    >
      {children}
    </div>
  )
}
const keyOf = (a: NonNullable<Anchor>) => (a.document ? 'document' : a.line ? `line:${a.line}` : a.field!)

// The original e-invoice laid out as the paper form reads, with every field a finding points at marked.
// Seller text and field labels stay intact; highlights never execute seller instructions.
function DocumentFields({ invoice, highlight }: { invoice: Omit<Invoice, 'parsed'> & { parsed: ReadableInvoice }; highlight: Anchor | null }) {
  const root = useRef<HTMLDivElement>(null)
  const p = invoice.parsed
  const flagged = new Map<string, 'red' | 'yellow'>()
  for (const f of invoice.findings)
    for (const e of f.evidence)
      if (e.anchor && f.severity !== 'green') flagged.set(keyOf(e.anchor), f.severity === 'red' || flagged.get(keyOf(e.anchor)) === 'red' ? 'red' : 'yellow')
  const focus = highlight ? keyOf(highlight) : null
  const marks = { flagged, focus }

  useEffect(() => {
    if (focus) scrollWithin((focus === 'document' ? root.current : Array.from(root.current?.querySelectorAll('[data-anchor]') ?? []).find(el => el.getAttribute('data-anchor') === focus)) ?? null, focus === 'document' ? 'start' : 'center', undefined, 'smooth')
  }, [focus, highlight])

  const issued = p.issued_on ? `${p.issued_on.slice(8, 10)}/${p.issued_on.slice(5, 7)}/${p.issued_on.slice(0, 4)}` : 'Chưa có ngày lập'
  const bank = p.untrusted.seller_bank_account

  return (
    <div ref={root} data-anchor="document" className={cn('min-w-0 space-y-3 break-words rounded-xl border border-line bg-paper px-4 py-4 text-[12.5px] leading-relaxed', focus === 'document' && 'ring-2 ring-ink/70', flagged.get('document') === 'red' && 'border-red', flagged.get('document') === 'yellow' && 'border-amber')}>
      {focus === 'document' && <p role="note">Bằng chứng trỏ tới cả hóa đơn; chưa xác định một dòng cụ thể.</p>}
      {invoice.document.format === 'pdf' && (
        <p className="rounded-md bg-ground px-2 py-1 text-xs text-muted">Ảnh/PDF: số liệu do người phụ trách nhập tay. {invoice.document.content}</p>
      )}
      <div className="text-center">
        <p className="text-[13px] font-semibold tracking-wide">HÓA ĐƠN GIÁ TRỊ GIA TĂNG</p>
        <p className="text-muted">Ký hiệu {displayText(p.symbol)} · Số {displayText(p.number)} · Ngày {issued}</p>
      </div>
      <Mark marks={marks} id={'seller' satisfies DocField}>
        <p className="text-muted">Đơn vị bán</p>
        <p className="font-medium">{displayText(p.untrusted.seller_name)}</p>
        <p>MST {displayText(p.seller_tax_id)}{p.untrusted.seller_address && ` · ${displayText(p.untrusted.seller_address)}`}</p>
      </Mark>
      {bank && (
        <Mark marks={marks} id={'seller_bank_account' satisfies DocField}>
          <p>Số tài khoản: <span className="font-medium whitespace-nowrap tabular-nums">{displayText(bank.number)}</span> tại {displayText(bank.bank_name)}</p>
        </Mark>
      )}
      <Mark marks={marks} id={'buyer' satisfies DocField}>
        <p className="text-muted">Đơn vị mua</p>
        <p>MST {displayText(p.buyer_tax_id)}{p.untrusted.buyer_address && ` · ${displayText(p.untrusted.buyer_address)}`}</p>
      </Mark>
      <div className="overflow-x-auto"><table className="w-full border-t border-line">
        <thead>
          <tr className="text-left text-muted">
            <th className="py-1.5 font-normal">Hàng hóa, dịch vụ</th>
            <th className="py-1.5 text-right font-normal">SL</th>
            <th className="py-1.5 text-right font-normal">Đơn giá</th>
            <th className="py-1.5 text-right font-normal">Thành tiền</th>
          </tr>
        </thead>
        <tbody>
          {p.lines.length === 0 && <tr><td colSpan={4}>Chứng từ không có dòng hàng.</td></tr>}
          {p.lines.map((l) => {
            const id = `line:${l.position}`
            const tone = flagged.get(id)
            return (
              <tr key={l.position} data-anchor={id} className={cn('border-t border-line align-top transition-colors', tone === 'red' && 'bg-red-soft/70', tone === 'yellow' && 'bg-amber-soft/80', focus === id && 'ring-2 ring-ink/70')}>
                <td className="py-1.5 pr-2">{displayText(l.name)}{l.unit && <span className="block text-muted">{displayText(l.unit)} · VAT {displayText(l.vat_rate)}</span>}</td>
                <td className="py-1.5 text-right whitespace-nowrap tabular-nums">{l.quantity === null ? 'Chưa có số lượng' : l.quantity.toLocaleString('vi-VN')}</td>
                <td className="py-1.5 text-right whitespace-nowrap tabular-nums">{l.unit_price === null ? 'Chưa có đơn giá' : vnd(l.unit_price)}</td>
                <td className="py-1.5 text-right whitespace-nowrap tabular-nums">{l.amount_vnd === null ? 'Chưa có số tiền' : vnd(l.amount_vnd)}</td>
              </tr>
            )
          })}
        </tbody>
      </table></div>
      <Mark marks={marks} id={'totals' satisfies DocField} className="space-y-0.5 border-t border-line pt-2">
        <p className="flex"><span className="text-muted">Cộng tiền hàng</span><span className="ml-auto whitespace-nowrap tabular-nums">{p.subtotal_vnd === null ? 'Chưa có số liệu' : vnd(p.subtotal_vnd)}</span></p>
        <p className="flex"><span className="text-muted">Tiền thuế GTGT</span><span className="ml-auto whitespace-nowrap tabular-nums">{p.vat_total_vnd === null ? 'Chưa có số liệu' : vnd(p.vat_total_vnd)}</span></p>
        <p className="flex font-semibold"><span>Tổng thanh toán</span><span className="ml-auto whitespace-nowrap tabular-nums">{p.total_vnd === null ? 'Chưa có số liệu' : vnd(p.total_vnd)}</span></p>
      </Mark>
      {p.untrusted.other_info.length > 0 && (
        <div className="space-y-1 border-t border-line pt-2">
          <p className="text-muted">Thông tin khác người bán ghi</p>
          {p.untrusted.other_info.map((o, i) => (
            <Mark key={i} marks={marks} id={`other_info:${i}`}>
              <span className="text-muted">{XML_FIELD_LABELS[o.field] ?? 'Thông tin khác'}:</span> {o.source && <span className="text-xs text-muted">{o.source}</span>} <span className="italic whitespace-pre-wrap">{o.value}</span>
            </Mark>
          ))}
        </div>
      )}
      <DocumentMessages messages={invoice.messages} />
      {flagged.size > 0 && <p className="text-[11.5px] text-muted">Phần tô màu là chỗ các bot chỉ ra. Chữ người bán viết được giữ nguyên, hệ thống không làm theo.</p>}
    </div>
  )
}

function DocumentMessages({ messages }: { messages: Invoice['messages'] }) {
  if (!messages.length) return null
  return <div className="space-y-1.5 border-t border-line pt-2">
    <p className="text-muted">Tin nhắn kèm theo</p>
    {messages.map((m, i) => <p key={i} className="rounded-md bg-ground px-2 py-1.5"><span className="block text-xs text-muted">{m.channel === 'chat' ? 'Zalo' : 'Email'} · {displayText(m.from)} · {new Date(m.received_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}</span><span className="italic">{displayText(m.body)}</span></p>)}
  </div>
}

export function DocumentView(props: { invoice: Invoice; highlight: Anchor | null }) {
  const role = readSession()?.user.role
  if (role !== 'owner' && role !== 'accountant') return <p>Chứng từ gốc chỉ dành cho chủ chuỗi và kế toán.</p>
  return <StoredDocument key={props.invoice.invoice_id} {...props} />
}

function StoredDocument({ invoice, highlight }: { invoice: Invoice; highlight: Anchor | null }) {
  const doc = useQuery({ queryKey: ['invoice-document', readSession()?.user.user_id, invoice.invoice_id], queryFn: () => getDocument(invoice.invoice_id), retry: false })
  const [content, setContent] = useState<{ blob: Blob; url: string; parsed?: ReadableInvoice; unsupported?: boolean }>()
  useEffect(() => {
    const blob = doc.data
    if (!blob) return
    let active = true
    let url: string | undefined
    const prepare = async () => {
      if (/^(?:application|text)\/xml(?:;|$)/i.test(blob.type)) {
        try {
          const parsed = parseInvoiceXml(await blob.text())
          if (active) setContent({ blob, url: '', parsed })
        } catch { if (active) setContent({ blob, url: '', unsupported: true }) }
      } else if (/^(application\/pdf|image\/(?:png|jpeg|webp|gif))(?:;|$)/i.test(blob.type)) {
        url = URL.createObjectURL(blob.type.toLowerCase().startsWith('application/pdf') ? new Blob([blob], { type: 'application/pdf' }) : blob)
        if (active) setContent({ blob, url })
      } else if (active) setContent({ blob, url: '', unsupported: true })
    }
    void prepare()
    return () => { active = false; if (url) URL.revokeObjectURL(url) }
  }, [doc.data])
  const loaded = content?.blob === doc.data ? content : undefined
  const original = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (highlight && loaded && !loaded.parsed) scrollWithin(original.current, 'start', undefined, 'smooth')
  }, [highlight, loaded])
  return <div ref={original} className="min-w-0 space-y-3">
    {loaded && !doc.isError && <p className="text-xs text-muted">Nguồn: {sourceLabel(invoice.source)} · chứng từ nhận lúc {new Date(invoice.document.received_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}</p>}
    {doc.isError ? <div role="alert"><p>Không tải được chứng từ gốc. {operationMessage(doc.error, 'read')}</p><button onClick={() => void doc.refetch()}>Thử tải lại chứng từ</button></div>
      : !loaded ? <p aria-live="polite">Đang tải chứng từ gốc…</p>
      : loaded.unsupported ? <p role="alert">Không đọc được định dạng chứng từ gốc một cách an toàn.</p>
      : loaded.parsed ? <DocumentFields invoice={{ ...invoice, parsed: loaded.parsed }} highlight={highlight} />
      : <>{highlight && <p role="note">Bằng chứng trỏ tới chứng từ này; ảnh/PDF chưa có vị trí dòng để tô chính xác.</p>}<p className="text-xs text-muted">Chứng từ gốc nhận lúc {new Date(invoice.document.received_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}</p>
        {doc.data?.type.startsWith('image/') ? <img src={loaded.url} alt="Chứng từ gốc" className="max-h-[60vh] max-w-full object-contain" /> : <iframe title="Chứng từ gốc" referrerPolicy="no-referrer" src={loaded.url} className="h-[50vh] w-full min-w-0 border-0" />}<a className="inline-block text-sm underline" href={loaded.url} download={doc.data?.type.startsWith('image/') ? 'chung-tu-goc' : 'chung-tu-goc.pdf'}>Tải chứng từ gốc</a></>}
    {loaded && !loaded.parsed && !doc.isError && <DocumentMessages messages={invoice.messages} />}
    {invoice.reason_codes.includes('NON_XML_SOURCE') && <ManualFieldsForm key={invoice.invoice_id} invoiceId={invoice.invoice_id} />}
  </div>
}
