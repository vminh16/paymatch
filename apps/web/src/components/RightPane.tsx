import { displayText } from '../lib/display-text'
import { acceptsQuestions, useBotDisplay, useBots } from '../api/bots'
import { getVendor, getLatestAccountChange } from '../api/vendors'
import { http } from '../api/http'
import { operationMessage } from '../api/operation-errors'
import { ActionFeedback } from './ui/action-feedback'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listInvoices, toSummary } from '../api/invoices'
import { useApprovalQueue } from '../api/operation-queries'
import { ChevronDown, MessageCircle, MessageCircleQuestion, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useState, type ReactNode } from 'react'
import type { BotId, InvoiceSummary, Severity } from '../api/types'
import { reasonLabel, STATUS_LABEL } from '../labels'
import { dueByDay } from '../lib/cashflow'
import { cn } from '../lib/cn'
import { readSession } from '../lib/session'
import { dayLabel, millions, vnd } from '../lib/format'
import { receiptState, receivedQty, type ReceiptState } from '../lib/purchasing'
import type { ChatTarget } from '../lib/threads'
import * as core from '../sandbox/core'
import type { Finding, Invoice } from '../sandbox/model'
import { purchaseOrderViews, summaries, summaryOf, useSandbox } from '../sandbox/view'
import { BotAvatar } from './BotAvatar'
import { DecisionArea } from './Decision'
import { DocumentView } from './DocumentView'
import { EvidenceList } from './Evidence'
import { BulkEntry, OperationError, BulkView, HistoryView, MandateView, SummaryView } from './Operations'
import { ExpensesView, StatsView } from './Reports'
import { Button } from './ui/button'
import { useInvoiceSummaries, useInvoiceView } from '../api/queries'

export type Pane =
  | { kind: 'invoice'; invoiceId: string; reinvestigate?: boolean }
  | { kind: 'vendor'; vendorId: string; accountChange?: boolean }
  | { kind: 'queue' }
  | { kind: 'bulk' }
  | { kind: 'cashflow' }
  | { kind: 'purchase_order'; purchaseOrderId: string }
  | { kind: 'history' }
  | { kind: 'summary' }
  | { kind: 'mandate' }
  | { kind: 'stats' }
  | { kind: 'expenses' }

const TITLE: Record<Pane['kind'], string> = {
  invoice: 'Hóa đơn',
  vendor: 'Nhà cung cấp',
  queue: 'Hàng chờ duyệt',
  bulk: 'Duyệt hàng loạt',
  cashflow: 'Dòng tiền 7 ngày tới',
  purchase_order: 'Đơn nhập hàng',
  history: 'Lịch sử chi tiền',
  summary: 'Tóm tắt trong ngày',
  mandate: 'Quy tắc chi tiền',
  stats: 'Thống kê chi tiêu',
  expenses: 'Chi ngoài hóa đơn',
}
export const RECEIPT_LABEL: Record<ReceiptState, { label: string; cls: string }> = {
  waiting: { label: 'Chờ nhận hàng', cls: 'bg-ground text-muted' },
  short: { label: 'Nhận thiếu', cls: 'bg-amber-soft text-amber' },
  complete: { label: 'Đã nhận đủ', cls: 'bg-green-soft text-green' },
}
const CASH_DAYS = 7

export const SEVERITY: Record<Severity, { label: string; pill: string; dot: string }> = {
  green: { label: 'Xanh', pill: 'bg-green-soft text-green', dot: 'bg-green' },
  yellow: { label: 'Vàng', pill: 'bg-amber-soft text-amber', dot: 'bg-[#e0a100]' },
  red: { label: 'Đỏ', pill: 'bg-red-soft text-red', dot: 'bg-red' },
}
export const vendorLabel = (i: InvoiceSummary) => i.vendor_name ?? 'Người bán chưa có trong danh bạ'

type Props = { pane: Pane; userName: string; onClose: () => void; onPane: (p: Pane) => void; onChat: (target: ChatTarget) => void }

export function RightPane({ pane, userName, onClose, onPane, onChat }: Props) {
  if (((pane.kind === 'vendor' || pane.kind === 'queue') && readSession()?.user.role === 'store_manager') || (pane.kind === 'mandate' && readSession()?.user.role === 'store_manager') || (pane.kind === 'bulk' && readSession()?.user.role !== 'owner')) return null
  const title = TITLE[pane.kind]
  return (
    <motion.aside
      aria-label={title}
      initial={{ opacity: 0, x: 24 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: 24 }}
      transition={{ duration: 0.18, ease: 'easeOut' }}
      className="flex w-[420px] max-w-full shrink-0 flex-col border-l border-line bg-surface max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-20 max-lg:shadow-xl"
    >
      <header className="flex h-16 shrink-0 items-center gap-2 border-b border-line px-5">
        {(pane.kind === 'invoice' || pane.kind === 'bulk') && (
          <button onClick={() => onPane({ kind: 'queue' })} className="text-sm text-muted hover:text-ink">
            Hàng chờ /
          </button>
        )}
        <h2 className="text-[15px] font-semibold">{title}</h2>
        <Button size="icon" aria-label="Đóng" onClick={onClose} className="ml-auto size-9 text-muted">
          <X size={18} aria-hidden />
        </Button>
      </header>
      <div className="flex-1 overflow-y-auto">
        {pane.kind === 'vendor' && <VendorView vendorId={pane.vendorId} accountChange={pane.accountChange} onPane={onPane} />}
        {pane.kind === 'invoice' && <>{pane.reinvestigate && <Reinvestigate key={pane.invoiceId} invoiceId={pane.invoiceId} />}<InvoiceView key={pane.invoiceId} invoiceId={pane.invoiceId} onChat={onChat} /></>}
        {pane.kind === 'queue' && <QueueView onPane={onPane} />}
        {pane.kind === 'bulk' && <BulkView onPane={onPane} />}
        {pane.kind === 'cashflow' && <CashflowView onPane={onPane} onChat={onChat} />}
        {pane.kind === 'purchase_order' && <PurchaseOrderView purchaseOrderId={pane.purchaseOrderId} onPane={onPane} onChat={onChat} />}
        {pane.kind === 'history' && <HistoryView onPane={onPane} />}
        {pane.kind === 'summary' && <SummaryView onPane={onPane} />}
        {pane.kind === 'mandate' && <MandateView />}
        {pane.kind === 'stats' && <StatsView onPane={onPane} />}
        {pane.kind === 'expenses' && <ExpensesView userName={userName} />}
      </div>
    </motion.aside>
  )
}

export const Section = ({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) => (
  <section className="border-b border-line px-5 py-4 last:border-b-0">
    <div className="mb-2.5 flex items-center">
      <h3 className="text-xs font-medium text-muted">{title}</h3>
      {action && <span className="ml-auto">{action}</span>}
    </div>
    {children}
  </section>
)

export const invoiceTitle = (i: InvoiceSummary) => `Hóa đơn ${i.symbol} · ${i.number}`

const DECISION_TITLE: Partial<Record<Invoice['status'], string>> = {
  new: 'Đang điều tra',
  investigating: 'Đang điều tra',
  pending_approval: 'Cần bạn quyết định',
  blocked: 'Bị khóa: cách gỡ',
  approved: 'Đường đi của khoản chi',
  scheduled: 'Đường đi của khoản chi',
  paying: 'Đang chi',
  auto_pay_eligible: 'Đường đi của khoản chi',
  escrow_held: 'Cọc tạm giữ',
  paid: 'Biên nhận',
  rejected: 'Đã từ chối',
}

function InvoiceView({ invoiceId, onChat }: { invoiceId: string; onChat: (t: ChatTarget) => void }) {
  const invoices = useInvoiceSummaries()
  const bots = useBots()
  const canAsk = (id: string) => id === 'chief-accountant' || !!bots.data?.some((b) => b.bot_id === id && acceptsQuestions(b))
  const [anchor, setAnchor] = useState<Finding['evidence'][number]['anchor'] | null>(null)
  const { invoice, summary, loading, invoiceNotFound } = useInvoiceView(invoiceId)
  if (loading) return (
    <div role="status" className="space-y-3 p-5 motion-safe:animate-pulse">
      <span className="sr-only">Đang tải hóa đơn</span>
      <div aria-hidden className="h-5 w-2/3 rounded bg-ground" />
      <div aria-hidden className="h-4 w-1/2 rounded bg-ground" />
      <div aria-hidden className="h-28 rounded-xl bg-ground" />
    </div>
  )
  if (!invoice || !summary) return invoiceNotFound
    ? <p className="p-5 text-sm text-muted">Không tìm thấy hóa đơn.</p>
    : <p role="alert" className="p-5 text-[13px] text-red">Không tải được hóa đơn. Vui lòng thử lại.</p>
  const sev = invoice.severity ? SEVERITY[invoice.severity] : null
  const ask = (bot: BotId, f?: Finding) => onChat(findingTarget(summary, canAsk(bot) ? bot : 'chief-accountant', f))

  return (
    <>
      <div className="px-5 pt-5 pb-4">
        <div className="flex items-center gap-2">
          {sev && <span className={cn('rounded-full px-2 py-0.5 text-xs font-semibold', sev.pill)}>{sev.label}</span>}
          <span className="text-xs text-muted">{STATUS_LABEL[invoice.status]}</span>
          <Button size="sm" variant="ghost" aria-label="Hỏi Kế toán trưởng về hóa đơn này" className="ml-auto text-muted" onClick={() => ask('chief-accountant')}>
            <MessageCircleQuestion size={16} aria-hidden /> Hỏi
          </Button>
        </div>
        <p className="mt-2 text-lg font-semibold">{vendorLabel(summary)}</p>
        <p className="text-sm text-muted">{summary.symbol} · {summary.number} · {summary.store_name}{invoice.due_on && ` · hạn ${dayLabel(invoice.due_on)}`}</p>
        <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{vnd(invoice.parsed.total_vnd)}</p>
      </div>

      {DECISION_TITLE[invoice.status] && (readSession()?.user.role !== 'store_manager' || invoice.status === 'escrow_held') && (invoice.status !== 'escrow_held' || invoice.purchase_order_id) && (
        <Section title={DECISION_TITLE[invoice.status]!}>
          <DecisionArea invoiceId={invoiceId} remoteOnly onAsk={(b) => ask(b)} />
        </Section>
      )}

      {invoice.brief.length > 0 && (
        <Section title="Tờ trình">
          <ol className="space-y-1.5 text-sm leading-relaxed">
            {invoice.brief.map((line, i) => (
              <li key={i} className="flex gap-2.5">
                <span className="w-4 shrink-0 text-right text-muted tabular-nums">{i + 1}.</span>
                <span className="min-w-0 [overflow-wrap:anywhere]">{displayText(line, [summary, ...invoices])}</span>
              </li>
            ))}
          </ol>
        </Section>
      )}

      {invoice.findings.length > 0 && (
        <Section title={invoice.status === 'investigating' ? 'Kết luận lần trước' : 'Kết luận của từng bot · bấm để hỏi'}>
          <ul className="-mx-2 space-y-1">
            {invoice.findings.map((f) => (
              <FindingRow key={f.bot_id} finding={f} onAsk={!canAsk(f.bot_id) ? undefined : () => ask(f.bot_id as BotId, f)} onLocate={setAnchor} />
            ))}
          </ul>
        </Section>
      )}

      <Section title="Hóa đơn gốc">
        <DocumentView invoice={invoice} highlight={anchor ?? null} />
      </Section>

      <TraceSection invoiceId={invoiceId} />
    </>
  )
}

// Chat with the bot that made this finding, scoped to this invoice (Conversation.context).
const findingTarget = (invoice: InvoiceSummary, botId: BotId, finding?: Finding): ChatTarget => ({
  botId,
  invoiceId: invoice.invoice_id,
  title: finding && finding.severity !== 'green' ? `${finding.reason_codes.map(reasonLabel).join(', ')} · ${invoice.number}` : invoiceTitle(invoice),
})

function FindingRow({ finding: f, onAsk, onLocate }: { finding: Finding; onAsk?: () => void; onLocate: (a: Finding['evidence'][number]['anchor']) => void }) {
  const display = useBotDisplay(f.bot_id)
  const name = f.bot_id === 'system' ? 'Kiểm tra tự động' : display.name
  const located = f.evidence.filter((e) => e.anchor)
  const body = (
    <>
      {f.bot_id === 'system' ? <span aria-hidden className="grid size-[34px] shrink-0 place-items-center rounded-full bg-ground text-[11px] font-semibold text-muted">HT</span> : <BotAvatar id={f.bot_id} size={34} />}
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{name}</span>
        <span className={cn('block text-[13px]', f.severity === 'red' ? 'text-red' : f.severity === 'yellow' ? 'text-amber' : 'text-muted')}>{f.reason_codes.map(reasonLabel).join(' · ')}</span>
      </span>
      {onAsk && <MessageCircle size={16} aria-hidden className="text-muted opacity-0 transition-opacity group-hover:opacity-100" />}
      <span aria-label={SEVERITY[f.severity].label} className={cn('size-2.5 rounded-full', SEVERITY[f.severity].dot)} />
    </>
  )
  return (
    <li>
      {onAsk ? (
        <button onClick={onAsk} aria-label={`Hỏi ${name} về kết luận này`} className="group flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left hover:bg-hover">{body}</button>
      ) : (
        <div className="flex items-center gap-3 px-2 py-1.5">{body}</div>
      )}
      {f.evidence.length > 0 && (
        <div className="mt-1 mb-2 ml-[54px] mr-2">
          <EvidenceList items={f.evidence} />
          {located.length > 0 && (
            <button onClick={() => onLocate(located[0].anchor)} className="mt-1.5 text-xs font-medium text-ink underline decoration-line underline-offset-4 hover:decoration-ink">
              Chỉ chỗ này trên hóa đơn gốc
            </button>
          )}
        </div>
      )}
    </li>
  )
}

const ACTOR: Record<string, string> = { owner: 'Bạn', store_manager: 'Quản lý quán', core: 'PayMatch', gate: 'Payment Gate', rail: 'MoMo', bot: 'Đội bot', momo: 'MoMo' }

// Full trace of who did what to this invoice: ingest, bots, approvals, Gate, rail (audit trail).
function TraceSection({ invoiceId }: { invoiceId: string }) {
  const s = useSandbox()
  const [open, setOpen] = useState(false)
  // shortcut: the trace still comes from the sandbox, which only knows its own invoices; read GET /m/invoices/{id}/jobs at wiring step 4.
  if (!s.invoices.some((i) => i.invoice_id === invoiceId)) return null
  const rows = core.traceOf(invoiceId)
  return (
    <section className="px-5 py-4">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center text-xs font-medium text-muted hover:text-ink">
        Truy vết ({rows.length} bước)
        <ChevronDown size={15} aria-hidden className={cn('ml-auto transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <ol className="mt-3 space-y-2">
          {rows.map((r) => (
            <li key={r.seq} className="flex gap-3 text-[13px]">
              <span className="w-11 shrink-0 text-xs text-muted tabular-nums">{r.at.slice(11, 16)}</span>
              <span className="min-w-0">
                <span className="font-medium">{ACTOR[r.actor]}</span> <span className="text-muted">·</span> {r.detail}
                {r.to && <span className="block text-xs text-muted">{r.from ? `${STATUS_LABEL[r.from]} → ` : ''}{STATUS_LABEL[r.to]}</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function QueueView({ onPane }: { onPane: (p: Pane) => void }) {
  const remote = useApprovalQueue()
  const local = useQuery({ queryKey: ['invoices'], queryFn: listInvoices, retry: false })
  const localQueue = readSession()?.user.role === 'store_manager' || !readSession()
  const summaries = useInvoiceSummaries()
  const queue = localQueue
    ? summaries.filter((i) => i.status === 'pending_approval' || i.status === 'blocked')
    : remote.data?.groups.flatMap((g) => g.invoices.map((i) => ({ ...toSummary(i, []), store_name: summaries.find((x) => x.invoice_id === i.invoice_id)?.store_name ?? (local.isPending ? 'Chưa tải xong quán' : local.error ? 'Không tải được quán' : i.store_id ? 'Chưa tải được tên quán' : 'Chưa gắn quán') }))) ?? []
  const groups: [Severity, string][] = [['red', 'Bị khóa: cần gỡ nguyên nhân'], ['yellow', 'Cần bạn xem'], ['green', 'Sạch, chờ bạn duyệt']]
  if (localQueue ? local.error : remote.error) return <OperationError error={localQueue ? local.error : remote.error} retry={localQueue ? local.refetch : remote.refetch} />
  if ((localQueue ? local.isPending : remote.isPending)) return <p role="status" className="p-5 text-sm text-muted">Đang tải hàng chờ…</p>
  return (
    <>
      <BulkEntry onOpen={() => onPane({ kind: 'bulk' })} />
      {queue.length === 0 && <p className="p-5 text-sm text-muted">Không còn hóa đơn nào chờ bạn.</p>}
      {groups.map(([sev, label]) => {
        const list = queue.filter((i) => i.severity === sev)
        if (list.length === 0) return null
        return (
          <Section key={sev} title={label}>
            <ul className="-mx-2">
              {list.map((i) => (
                <li key={i.invoice_id}>
                  <button onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })} className="flex w-full items-start gap-3 rounded-xl px-2 py-2.5 text-left hover:bg-hover">
                    <span aria-hidden className={cn('mt-1.5 size-2.5 shrink-0 rounded-full', SEVERITY[sev].dot)} />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-baseline gap-2">
                        <span className="truncate text-sm font-medium">{vendorLabel(i)}</span>
                        <span className="ml-auto text-sm tabular-nums">{vnd(i.total_vnd)}</span>
                      </span>
                      <span className="block text-[13px] text-muted">{i.store_name}</span>
                      <span className={cn('block text-[13px]', sev === 'red' ? 'text-red' : sev === 'yellow' ? 'text-amber' : 'text-muted')}>{i.reason_codes.map(reasonLabel).join(' · ')}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </Section>
        )
      })}
    </>
  )
}

export function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-line px-3 py-2.5">
      <p className="text-xs text-muted">{label}</p>
      <p className="mt-0.5 text-[15px] font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-[11.5px] text-muted">{hint}</p>}
    </div>
  )
}

function CashflowView({ onPane, onChat }: { onPane: (p: Pane) => void; onChat: (t: ChatTarget) => void }) {
  const canAskTreasury = useBots().data?.some((b) => b.bot_id === 'treasury' && acceptsQuestions(b))
  const s = useSandbox()
  const days = dueByDay(summaries(s), s.today, CASH_DAYS)
  const due = days.reduce((sum, d) => sum + d.total_vnd, 0)
  const locked = days.flatMap((d) => d.invoices).filter((i) => i.status === 'blocked').reduce((sum, i) => sum + i.total_vnd!, 0)
  return (
    <>
      <div className="grid grid-cols-3 gap-2 px-5 pt-5 pb-4">
        <Stat label="Số dư ví" value={millions(s.balance_vnd)} hint={`lúc ${core.nowIso().slice(11, 16)}`} />
        <Stat label="Phải trả" value={millions(due)} hint={`${CASH_DAYS} ngày tới`} />
        <Stat label="Còn lại" value={millions(s.balance_vnd - due)} hint="nếu trả hết" />
      </div>
      <Section title="Tiền ra theo ngày đến hạn">
        <DueChart days={days} />
        {locked > 0 && <p className="mt-3 text-[13px] text-muted">Trong đó {vnd(locked)} đang bị khóa, chỉ trả khi gỡ được nguyên nhân.</p>}
      </Section>
      <Section title="Lịch trả">
        <ul className="-mx-2">
          {days.filter((d) => d.invoices.length > 0).map((d) => (
            <li key={d.date} className="mb-2 last:mb-0">
              <p className="flex px-2 pb-1 text-xs font-medium text-muted">
                <span>{dayLabel(d.date)}</span>
                <span className="ml-auto tabular-nums">{vnd(d.total_vnd)}</span>
              </p>
              {d.invoices.map((i) => (
                <button key={i.invoice_id} onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })} className="flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
                  <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', i.severity ? SEVERITY[i.severity].dot : 'bg-line')} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{vendorLabel(i)}</span>
                    <span className="block text-[13px] text-muted">{i.store_name} · {STATUS_LABEL[i.status]}</span>
                  </span>
                  <span className="text-sm tabular-nums">{vnd(i.total_vnd)}</span>
                </button>
              ))}
            </li>
          ))}
        </ul>
      </Section>
      <div className="space-y-2 px-5 py-4">
        <p className="mb-1 text-xs text-muted">Chỉ tính tiền ra cho nhà cung cấp; chưa tính tiền bán hàng sẽ vào ví.</p>
        <Button variant="outline" className="w-full" onClick={() => onPane({ kind: 'history' })}>Lịch sử chi tiền</Button>
        <Button variant="outline" className="w-full" disabled={!canAskTreasury} onClick={() => onChat({ botId: 'treasury', title: 'Dòng tiền 7 ngày tới', fresh: true })}>
          <BotAvatar id="treasury" size={22} animated={false} /> Hỏi Thủ quỹ về dòng tiền
        </Button>
      </div>
    </>
  )
}

const CHART_H = 120

// One series, so no legend: bar height = money due that day; hover shows the exact amount.
function DueChart({ days }: { days: ReturnType<typeof dueByDay> }) {
  const [hover, setHover] = useState<number | null>(null)
  const max = Math.max(...days.map((d) => d.total_vnd), 1)
  const peak = days.findIndex((d) => d.total_vnd === max)
  return (
    <figure aria-label="Tiền phải trả theo ngày" className="relative">
      <div className="flex items-end gap-[2px] border-b border-line" style={{ height: CHART_H }}>
        {days.map((d, i) => (
          <button
            key={d.date}
            aria-label={`${dayLabel(d.date)}: ${vnd(d.total_vnd)}`}
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(i)}
            onBlur={() => setHover(null)}
            className="relative flex h-full flex-1 flex-col items-center justify-end"
          >
            {i === peak && hover === null && <span className="mb-1 text-[11px] font-medium text-ink tabular-nums">{millions(d.total_vnd)}</span>}
            <span
              className={cn('w-full max-w-9 rounded-t-[4px] transition-colors', d.total_vnd === 0 ? 'bg-transparent' : hover === i ? 'bg-[#2f4fb8]' : 'bg-[#5f7fe0]')}
              style={{ height: `${(d.total_vnd / max) * (CHART_H - 20)}px` }}
            />
          </button>
        ))}
      </div>
      <div className="mt-1.5 flex gap-[2px]">
        {days.map((d) => (
          <span key={d.date} className="flex-1 text-center text-[11px] text-muted">{dayLabel(d.date).split(' ')[0]}<br />{d.date.slice(8, 10)}</span>
        ))}
      </div>
      {hover !== null && (
        <div
          role="tooltip"
          className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-lg bg-ink px-2.5 py-1.5 text-xs whitespace-nowrap text-surface shadow-lg"
          style={{ left: `${((hover + 0.5) / days.length) * 100}%` }}
        >
          <span className="block font-medium">{dayLabel(days[hover].date)}</span>
          <span className="tabular-nums">{vnd(days[hover].total_vnd)}</span> · {days[hover].invoices.length} hóa đơn
        </div>
      )}
    </figure>
  )
}

function PurchaseOrderView({ purchaseOrderId, onPane, onChat }: { purchaseOrderId: string; onPane: (p: Pane) => void; onChat: (t: ChatTarget) => void }) {
  const canAskPayables = useBots().data?.some((b) => b.bot_id === 'accounts-payable' && acceptsQuestions(b))
  const s = useSandbox()
  const po = purchaseOrderViews(s).find((p) => p.purchase_order_id === purchaseOrderId)
  if (!po) return <p className="p-5 text-sm text-muted">Không tìm thấy đơn nhập.</p>
  const state = RECEIPT_LABEL[receiptState(po, s.receipts)]
  const inv = s.invoices.find((i) => i.invoice_id === po.invoice_id)
  const invoice = inv && summaryOf(s, inv)
  const escrow = s.escrows.find((e) => e.purchase_order_id === po.purchase_order_id)
  return (
    <>
      <div className="px-5 pt-5 pb-4">
        <span className={cn('rounded-full px-2 py-0.5 text-xs font-semibold', state.cls)}>{state.label}</span>
        <p className="mt-2 text-lg font-semibold">{po.vendor_name}</p>
        <p className="text-sm text-muted">{po.store_name} · giao {dayLabel(po.expected_on)}</p>
        <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{vnd(po.total_vnd)}</p>
        {escrow && <p className="mt-1 text-[13px] text-muted">Cọc tạm giữ {vnd(escrow.amount_vnd)}: {escrow.status === 'held' ? `đang giữ, hết hạn ${dayLabel(escrow.expires_on)}` : escrow.status === 'released' ? 'đã giải ngân' : 'đã hoàn về ví'}</p>}
      </div>
      <Section title="Đặt và nhận">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted">
              <th className="pb-1.5 font-medium">Hàng</th>
              <th className="pb-1.5 text-right font-medium">Đặt</th>
              <th className="pb-1.5 text-right font-medium">Đã nhận</th>
            </tr>
          </thead>
          <tbody>
            {po.lines.map((l) => {
              const got = receivedQty(po, s.receipts, l.sku)
              return (
                <tr key={l.sku} className="border-t border-line">
                  <td className="py-2">{l.name}<span className="block text-xs text-muted">{vnd(l.unit_price)} / đơn vị, gồm VAT</span></td>
                  <td className="py-2 text-right tabular-nums">{l.quantity.toLocaleString('vi-VN')}</td>
                  <td className={cn('py-2 text-right tabular-nums', got < l.quantity && 'font-medium text-amber')}>{got.toLocaleString('vi-VN')}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Section>
      {invoice && (
        <Section title="Hóa đơn của đơn này">
          <button onClick={() => onPane({ kind: 'invoice', invoiceId: invoice.invoice_id })} className="-mx-2 flex w-[calc(100%+16px)] items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
            <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', invoice.severity ? SEVERITY[invoice.severity].dot : 'bg-line')} />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium">{invoice.symbol} · {invoice.number}</span>
              <span className="block text-[13px] text-muted">{STATUS_LABEL[invoice.status]}</span>
            </span>
            <span className="text-sm tabular-nums">{vnd(invoice.total_vnd)}</span>
          </button>
        </Section>
      )}
      <div className="px-5 py-4">
        <Button variant="outline" className="w-full" disabled={!canAskPayables} onClick={() => onChat({ botId: 'accounts-payable', title: `Đơn nhập ${po.vendor_name}`, fresh: true })}>
          <BotAvatar id="accounts-payable" size={22} animated={false} /> Hỏi Công nợ phải trả về đơn này
        </Button>
      </div>
    </>
  )
}


function VendorView({ vendorId, accountChange, onPane }: { vendorId: string; accountChange?: boolean; onPane: (pane: Pane) => void }) {
  const vendor = useQuery({ queryKey: ['vendor', vendorId], queryFn: () => getVendor(vendorId), retry: false })
  const invoices = useQuery({ queryKey: ['invoices'], queryFn: listInvoices, enabled: !!accountChange, retry: false })
  const verification = useQuery({ queryKey: ['vendor-verifications', vendorId], queryFn: () => getLatestAccountChange(vendorId), enabled: !!accountChange, retry: false })
  const error = vendor.error ?? invoices.error ?? verification.error
  if (error) return <OperationError error={error} retry={() => { void vendor.refetch(); if (accountChange) { void invoices.refetch(); void verification.refetch() } }} />
  if (!vendor.data) return <p role="status" className="p-5">Đang tải nhà cung cấp…</p>
  const matching = invoices.data?.filter((i) => i.vendor_id === vendorId && i.reason_codes.includes('PAYEE_CHANGE_REQUEST')) ?? []
  return <Section title={vendor.data.name}>
    <p>Số điện thoại lưu sẵn: {vendor.data.phone_on_file_masked}</p>
    {vendor.data.accounts.map((a) => <p key={a.vendor_account_id}>{a.bank_name} · {a.account_number_masked} · {a.status === 'verified' ? 'Đã xác minh' : a.status === 'escrow_only' ? 'Chỉ cọc tạm giữ' : 'Đã ngừng'}</p>)}
    {accountChange && <><h3 className="mt-4 font-medium">Yêu cầu đổi tài khoản</h3><p>{verification.data ? 'Có yêu cầu: mở hóa đơn liên quan để kiểm tra, gọi lại và xác thực theo quy trình.' : 'Chọn hóa đơn có yêu cầu đổi tài khoản để mở quy trình xác minh.'}</p>{invoices.isPending ? <p role="status">Đang tải hóa đơn liên quan…</p> : !matching.length ? <p>Chưa có hóa đơn liên quan trong dữ liệu đã tải.</p> : matching.map((i) => <Button key={i.invoice_id} onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>Mở hóa đơn {i.symbol} · {i.number}</Button>)}</>}
  </Section>
}

function Reinvestigate({ invoiceId }: { invoiceId: string }) {
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const role = readSession()?.user.role
  const write = useMutation({
    mutationFn: () => http(`/m/invoices/${encodeURIComponent(invoiceId)}:reinvestigate`, { body: {}, headers: { 'Idempotency-Key': crypto.randomUUID() } }),
    onSuccess: async () => { setConfirm(false); await Promise.all([['invoice', invoiceId], ['invoices'], ['findings', invoiceId], ['invoice-jobs', invoiceId], ['approval-queue']].map((key) => qc.invalidateQueries({ queryKey: key }))) },
  })
  if (role !== 'owner' && role !== 'accountant') return null
  return <Section title="Điều tra lại hóa đơn">
    {write.isSuccess ? <p role="status">Đã tiếp nhận yêu cầu điều tra lại.</p> : confirm ? <><p>Điều tra lại sẽ thay thế kết quả cũ và cần duyệt lại. Bạn xác nhận?</p><Button disabled={write.isPending} onClick={() => write.mutate()}>Xác nhận điều tra lại</Button><Button disabled={write.isPending} onClick={() => setConfirm(false)}>Hủy</Button></> : <Button onClick={() => setConfirm(true)}>Điều tra lại hóa đơn</Button>}
    {write.error && <ActionFeedback message={operationMessage(write.error)} />}
  </Section>
}
