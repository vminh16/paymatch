import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from '../lib/cn'
import { vnd } from '../lib/format'
import { scrollWithin } from '../lib/scroll'
import type { DocField, Evidence, Invoice } from '../sandbox/model'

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
const keyOf = (a: NonNullable<Anchor>) => (a.line ? `line:${a.line}` : a.field!)

// The original e-invoice laid out as the paper form reads, with every field a finding points at marked.
// Seller text and field labels stay intact; highlights never execute seller instructions.
export function DocumentView({ invoice, highlight }: { invoice: Invoice; highlight: Anchor | null }) {
  const root = useRef<HTMLDivElement>(null)
  const p = invoice.parsed
  const flagged = new Map<string, 'red' | 'yellow'>()
  for (const f of invoice.findings)
    for (const e of f.evidence)
      if (e.anchor && f.severity !== 'green') flagged.set(keyOf(e.anchor), f.severity === 'red' || flagged.get(keyOf(e.anchor)) === 'red' ? 'red' : 'yellow')
  const focus = highlight ? keyOf(highlight) : null
  const marks = { flagged, focus }

  useEffect(() => {
    if (focus) scrollWithin(root.current?.querySelector(`[data-anchor="${focus}"]`) ?? null, 'center', undefined, 'smooth')
  }, [focus])

  const issued = `${p.issued_on.slice(8, 10)}/${p.issued_on.slice(5, 7)}/${p.issued_on.slice(0, 4)}`
  const bank = p.untrusted.seller_bank_account

  return (
    <div ref={root} className="space-y-3 rounded-xl border border-line bg-paper px-4 py-4 text-[12.5px] leading-relaxed">
      {invoice.document.format === 'pdf' && (
        <p className="rounded-md bg-ground px-2 py-1 text-xs text-muted">Ảnh/PDF: số liệu do người phụ trách nhập tay. {invoice.document.content}</p>
      )}
      <div className="text-center">
        <p className="text-[13px] font-semibold tracking-wide">HÓA ĐƠN GIÁ TRỊ GIA TĂNG</p>
        <p className="text-muted">Ký hiệu {p.symbol} · Số {p.number} · Ngày {issued}</p>
      </div>
      <Mark marks={marks} id={'seller' satisfies DocField}>
        <p className="text-muted">Đơn vị bán</p>
        <p className="font-medium">{p.untrusted.seller_name}</p>
        <p>MST {p.seller_tax_id}{p.untrusted.seller_address && ` · ${p.untrusted.seller_address}`}</p>
      </Mark>
      {bank && (
        <Mark marks={marks} id={'seller_bank_account' satisfies DocField}>
          <p>Số tài khoản: <span className="font-medium tabular-nums">{bank.number}</span> tại {bank.bank_name}</p>
        </Mark>
      )}
      <Mark marks={marks} id={'buyer' satisfies DocField}>
        <p className="text-muted">Đơn vị mua</p>
        <p>MST {p.buyer_tax_id}{p.untrusted.buyer_address && ` · ${p.untrusted.buyer_address}`}</p>
      </Mark>
      <table className="w-full border-t border-line">
        <thead>
          <tr className="text-left text-muted">
            <th className="py-1.5 font-normal">Hàng hóa, dịch vụ</th>
            <th className="py-1.5 text-right font-normal">SL</th>
            <th className="py-1.5 text-right font-normal">Đơn giá</th>
            <th className="py-1.5 text-right font-normal">Thành tiền</th>
          </tr>
        </thead>
        <tbody>
          {p.lines.map((l) => {
            const id = `line:${l.position}`
            const tone = flagged.get(id)
            return (
              <tr key={l.position} data-anchor={id} className={cn('border-t border-line align-top transition-colors', tone === 'red' && 'bg-red-soft/70', tone === 'yellow' && 'bg-amber-soft/80', focus === id && 'outline-2 outline-ink/70')}>
                <td className="py-1.5 pr-2">{l.name}{l.unit && <span className="block text-muted">{l.unit} · VAT {l.vat_rate}</span>}</td>
                <td className="py-1.5 text-right tabular-nums">{l.quantity.toLocaleString('vi-VN')}</td>
                <td className="py-1.5 text-right tabular-nums">{l.unit_price.toLocaleString('vi-VN')}</td>
                <td className="py-1.5 text-right tabular-nums">{l.amount_vnd.toLocaleString('vi-VN')}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <Mark marks={marks} id={'totals' satisfies DocField} className="space-y-0.5 border-t border-line pt-2">
        <p className="flex"><span className="text-muted">Cộng tiền hàng</span><span className="ml-auto tabular-nums">{vnd(p.subtotal_vnd)}</span></p>
        <p className="flex"><span className="text-muted">Tiền thuế GTGT</span><span className="ml-auto tabular-nums">{vnd(p.vat_total_vnd)}</span></p>
        <p className="flex font-semibold"><span>Tổng thanh toán</span><span className="ml-auto tabular-nums">{vnd(p.total_vnd)}</span></p>
      </Mark>
      {p.untrusted.other_info.length > 0 && (
        <div className="space-y-1 border-t border-line pt-2">
          <p className="text-muted">Thông tin khác người bán ghi</p>
          {p.untrusted.other_info.map((o, i) => (
            <Mark key={i} marks={marks} id={`other_info:${i}`}>
              <span className="text-muted">{o.field}:</span> <span className="italic">{o.value}</span>
            </Mark>
          ))}
        </div>
      )}
      {invoice.messages.length > 0 && (
        <div className="space-y-1.5 border-t border-line pt-2">
          <p className="text-muted">Tin nhắn kèm theo</p>
          {invoice.messages.map((m, i) => (
            <p key={i} className="rounded-md bg-ground px-2 py-1.5"><span className="block text-xs text-muted">{m.channel === 'chat' ? 'Zalo' : 'Email'} · {m.from} · {new Date(m.received_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}</span><span className="italic">{m.body}</span></p>
          ))}
        </div>
      )}
      {flagged.size > 0 && <p className="text-[11.5px] text-muted">Phần tô màu là chỗ các bot chỉ ra. Chữ người bán viết được giữ nguyên, hệ thống không làm theo.</p>}
    </div>
  )
}
