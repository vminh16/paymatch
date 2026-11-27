import { useState, type FormEvent, type ReactNode } from 'react'
import { cn } from '../lib/cn'
import { vnd, when } from '../lib/format'
import { reasonLabel } from '../lib/labels'
import { BotDot, Button, Card, Dialog, Empty, PageHead, Section, Table, Td, useAct } from '../lib/ui'
import { can, lookupEvidence, readTrace, staffName, TICKET_FORMAT } from '../sandbox/core'
import type { EvidenceChain, EvidenceKey } from '../sandbox/model'
import { useConsole } from '../sandbox/view'
import { useStaff } from '../Shell'

type EvidenceKeyMap = { payment_intent_id: string; rail_txn_id: string; invoice_ref: string }
const KEYS: { id: keyof EvidenceKeyMap; label: string; placeholder: string }[] = [
  { id: 'rail_txn_id', label: 'Mã giao dịch MoMo', placeholder: 'MOMO…' },
  { id: 'payment_intent_id', label: 'Mã lệnh chi', placeholder: 'pi_…' },
  { id: 'invoice_ref', label: 'Hóa đơn', placeholder: 'MST bán:ký hiệu:số' },
]
const SEV = { green: 'text-green', yellow: 'text-amber', red: 'text-red' } as const
const SEV_LABEL = { green: 'Xanh', yellow: 'Vàng', red: 'Đỏ' } as const
const field = 'mt-1 block h-9 w-full rounded-md border bg-surface px-2.5 font-mono text-[13.5px] outline-none focus:border-ink/40'

// F6: support staff look up one payment with a ticket; every attempt is logged and personal data stays masked.
export function Evidence() {
  const me = useStaff()
  const act = useAct()
  const [ticket, setTicket] = useState('')
  const [kind, setKind] = useState<keyof EvidenceKeyMap>('rail_txn_id')
  const [value, setValue] = useState('')
  const [chain, setChain] = useState<EvidenceChain | null>(null)
  const ticketOk = TICKET_FORMAT.test(ticket.trim())

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setChain(null)
    act(() => setChain(lookupEvidence(me, ticket.trim(), { [kind]: value.trim() } as EvidenceKey)))
  }

  return (
    <div>
      <PageHead title="Tra bằng chứng" sub="Khách khiếu nại một khoản chi: tra theo mã ticket để thấy cả chuỗi từ giao dịch tới người duyệt. Mọi lần tra đều được ghi nhật ký." />
      <Card className="p-4">
        <form onSubmit={submit} className="grid gap-3 md:grid-cols-[200px_180px_1fr_auto] md:items-end">
          <label className="text-[13px] font-medium">
            Mã ticket CSKH
            <input value={ticket} onChange={(e) => setTicket(e.target.value)} placeholder="CS-20261127-0001" className={cn(field, ticket && !ticketOk ? 'border-red' : 'border-line')} />
          </label>
          <label className="text-[13px] font-medium">
            Tra theo
            <select value={kind} onChange={(e) => setKind(e.target.value as keyof EvidenceKeyMap)} className={cn(field, 'border-line font-sans')}>
              {KEYS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
            </select>
          </label>
          <label className="text-[13px] font-medium">
            {KEYS.find((k) => k.id === kind)!.label}
            <input value={value} onChange={(e) => setValue(e.target.value)} placeholder={KEYS.find((k) => k.id === kind)!.placeholder} className={cn(field, 'border-line')} />
          </label>
          <Button type="submit" variant="primary" className="h-9" disabled={!value.trim()}>Tra</Button>
        </form>
        <p className="mt-2 text-[12.5px] text-muted">
          {ticket && !ticketOk && <span className="text-red">Mã ticket có dạng CS-yyyymmdd-nnnn. </span>}
          Thử: <code className="font-mono">MOMO70000412</code>, <code className="font-mono">pi_soft_1127</code>, <code className="font-mono">0312345678:1C26TSD:0000981</code>.
        </p>
      </Card>
      {chain ? <Chain chain={chain} /> : <Card className="mt-4"><Empty title="Nhập mã ticket và một mã tra cứu" hint="Số tài khoản, số điện thoại, CCCD và email luôn được che." /></Card>}
    </div>
  )
}

const Row = ({ k, children }: { k: string; children: ReactNode }) => (
  <tr><Td className="w-44 align-top text-muted">{k}</Td><Td>{children}</Td></tr>
)

function Chain({ chain }: { chain: EvidenceChain }) {
  const me = useStaff()
  const [trace, setTrace] = useState(false)
  const pi = chain.payment_intent
  return (
    <Section title={`Ticket ${chain.ticket_id} · cửa hàng ${chain.tenant_ref} · đã che thông tin cá nhân`}
      right={can(me, ['risk_lead', 'platform_admin']) && <Button onClick={() => setTrace(true)}>Xem trace {chain.trace_id}</Button>}>
      <Table head={['Bước', 'Chi tiết']}>
        <Row k="Giao dịch">
          {pi ? <><b className="tabular-nums">{vnd(pi.amount_vnd)}</b> · {pi.channel === 'virtual_card' ? 'thẻ ảo' : pi.channel === 'escrow' ? 'cọc tạm giữ' : 'lệnh chi'} tới <span className="font-mono">{pi.payee_account}</span> · {pi.status === 'settled' ? 'đã chi' : pi.status}<span className="block font-mono text-[12.5px] text-muted">{pi.payment_intent_id} · {pi.rail_txn_id}</span></> : <span className="text-muted">Chưa có lệnh chi.</span>}
        </Row>
        <Row k="Hóa đơn gốc">
          {chain.invoice.seller_name} · MST {chain.invoice.seller_tax_id} · {chain.invoice.symbol} số {chain.invoice.number} · <span className="tabular-nums">{vnd(chain.invoice.total_vnd)}</span>
          <span className="block text-[12.5px] text-muted">TK nhận trên hóa đơn <span className="font-mono">{chain.invoice.payee_account}</span> · tài liệu <span className="font-mono">{chain.invoice.document_id}</span></span>
        </Row>
        <Row k="Hợp đồng đã đối chiếu">
          {chain.contract_items_matched.map((c) => <span key={c.sku} className="block">{c.name} <span className="text-muted">· {c.sku} · {vnd(c.unit_price)}</span></span>)}
        </Row>
        <Row k="Kết luận của bot">
          {chain.findings.map((f, i) => (
            <span key={i} className="mb-1 flex items-start gap-2 last:mb-0">
              <span className="mt-1.5"><BotDot id={f.bot_id} /></span>
              <span><span className={cn('font-medium', SEV[f.severity])}>{SEV_LABEL[f.severity]}</span> <span className="text-muted">{f.reason_codes.map(reasonLabel).join(', ')}</span><span className="block">{f.summary}</span></span>
            </span>
          ))}
        </Row>
        <Row k="Tool bot đã gọi">
          {chain.tool_calls.map((t) => <span key={t.tool_call_id} className="mr-3 inline-flex items-center gap-1.5 font-mono text-[12.5px]"><BotDot id={t.bot_id} />{t.tool_id}{t.provenance === 'untrusted' && <span className="font-sans text-amber">(nguồn ngoài)</span>}</span>)}
        </Row>
        <Row k="Người duyệt">
          {chain.approval ? <>{chain.approval.approved_by_role} duyệt lúc {when(chain.approval.at)}{chain.approval.verification && <span className="block text-muted">Xác minh: {chain.approval.verification}</span>}</> : <span className="text-muted">Tự chi theo mandate, không cần duyệt tay.</span>}
        </Row>
      </Table>
      {trace && <TraceDialog jobId={chain.job_id} onClose={() => setTrace(false)} />}
    </Section>
  )
}

// Spans in call order: which bot called which tool, how long, and what failed. No data content.
export function TraceDialog({ jobId, onClose }: { jobId: string; onClose: () => void }) {
  const me = useStaff()
  const t = readTrace(me, jobId)
  return (
    <Dialog title={`Trace ${t.trace_id}`} onClose={onClose} wide>
      <Table className="mt-3" head={['Bước', 'Bot', 'Thời gian', 'Kết quả']}>
        {t.spans.map((sp, i) => (
          <tr key={i} className={cn(sp.status !== 'ok' && 'bg-red-soft/50')}>
            <Td className="font-mono text-[12.5px]">{sp.tool_id ?? sp.name}</Td>
            <Td>{sp.bot_id && <span className="inline-flex items-center gap-1.5"><BotDot id={sp.bot_id} />{sp.bot_id}</span>}</Td>
            <Td className="tabular-nums">{(sp.duration_ms / 1000).toFixed(2)} s</Td>
            <Td className={sp.status === 'ok' ? 'text-muted' : 'font-medium text-red'}>{sp.status === 'ok' ? 'ok' : sp.status === 'timeout' ? 'quá thời gian' : sp.status}</Td>
          </tr>
        ))}
      </Table>
    </Dialog>
  )
}

export function AccessLog() {
  const s = useConsole()
  const [q, setQ] = useState('')
  const rows = s.access_log.filter((x) => !q || `${x.ticket_id} ${staffName(x.staff_id)} ${x.resource}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <div>
      <PageHead title="Nhật ký truy cập" sub="Ai xem bằng chứng nào, theo ticket nào, lúc nào. Ghi cả lần bị từ chối."
        right={<input aria-label="Tìm trong nhật ký" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm ticket, người, mã…" className="h-8 w-60 rounded-md border border-line bg-surface px-2.5 text-[13.5px] outline-none focus:border-ink/40" />} />
      <Table head={['Lúc', 'Người xem', 'Ticket', 'Tài nguyên', 'Kết quả']}>
        {rows.map((x, i) => (
          <tr key={i}>
            <Td className="whitespace-nowrap text-muted">{when(x.at)}</Td>
            <Td>{staffName(x.staff_id)}</Td>
            <Td className="font-mono text-[12.5px]">{x.ticket_id || <span className="text-red">thiếu</span>}</Td>
            <Td className="max-w-[320px] truncate font-mono text-[12.5px] text-muted">{x.resource}</Td>
            <Td className={x.outcome === 'ok' ? 'text-green' : x.outcome === 'not_found' ? 'text-muted' : 'text-red'}>{x.outcome === 'ok' ? 'Đã xem' : x.outcome === 'not_found' ? 'Không thấy' : 'Bị từ chối'}</Td>
          </tr>
        ))}
      </Table>
      {!rows.length && <Empty title="Không có dòng nào" />}
    </div>
  )
}
