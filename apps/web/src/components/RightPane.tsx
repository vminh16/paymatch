import { AnalysisDetail } from './AnalysisFlow'
import { AutoPayExplanation } from './AutoPayExplanation'
import { BusinessHelp } from './BusinessHelp'
import { uploadSourceLabel } from '../lib/upload-metadata'
import { displayText } from '../lib/display-text'
import { acceptsQuestions, useBotDisplay, useBots } from '../api/bots'
import { getVendor, getLatestAccountChange } from '../api/vendors'
import { http } from '../api/http'
import { operationMessage } from '../api/operation-errors'
import { ActionFeedback } from './ui/action-feedback'
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { listInvoices, toSummary } from '../api/invoices'
import { useApprovalQueue } from '../api/operation-queries'
import { MessageCircle, MessageCircleQuestion, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useState, type ReactNode } from 'react'
import type React from 'react'
import type { BotId, InvoiceSummary, Severity } from '../api/types'
import { reasonLabel, STATUS_LABEL } from '../labels'
import { cn } from '../lib/cn'
import { readSession } from '../lib/session'
import { dayLabel, orderDay, quantity, vnd } from '../lib/format'
import { receiptState, receivedQty, type ReceiptState } from '../lib/purchasing'
import type { ChatTarget } from '../lib/threads'
import { InvoiceTrace } from './InvoiceTrace'
import type { Finding, Invoice } from '../api/model'
import { getPurchaseOrder } from '../api/purchase-orders'
import { forgetReceiptKey, useConfirmGoodsReceipt } from '../api/goods-receipts'
import { listEscrows } from '../api/escrows'
import { uncertainWrite } from '../api/operation-errors'
import { BotAvatar } from './BotAvatar'
import { BotMemoryPane } from './BotMemoryPane'
import { DecisionArea } from './Decision'
import { DocumentView } from './DocumentView'
import { EvidenceList } from './Evidence'
import { MemoryReferences } from './MemoryReferences'
import { BulkEntry, OperationError, BulkView, HistoryView, MandateView, SummaryView } from './Operations'
import { ExpensesView, StatsView, CashFlowView } from './Reports'
import { TodayDigestPane } from './TodayDigest'
import { Button } from './ui/button'
import { useInvoiceSummaries, useInvoiceView } from '../api/queries'

type ReportPeriod = { from: string; to: string; openKey: string }

export type Pane =
  | { kind: 'invoice'; invoiceId: string; reinvestigate?: boolean }
  | { kind: 'vendor'; vendorId: string; accountChange?: boolean }
  | { kind: 'queue'; filter?: 'blocked' }
  | { kind: 'bulk'; invoiceIds?: string[] }
  | { kind: 'cashflow' }
  | { kind: 'purchase_order'; purchaseOrderId: string }
  | { kind: 'history'; period?: ReportPeriod }
  | { kind: 'summary' }
  | { kind: 'today' }
  | { kind: 'analysis'; conversationId: string; batchId?: string }
  | { kind: 'mandate' }
  | { kind: 'stats'; period?: ReportPeriod }
  | { kind: 'expenses' }
  | { kind: 'bot_memory'; botId: string }

const TITLE: Record<Pane['kind'], string> = {
  invoice: 'Hóa đơn',
  vendor: 'Nhà cung cấp',
  queue: 'Hàng chờ duyệt',
  bulk: 'Duyệt hàng loạt',
  cashflow: 'Dòng tiền',
  purchase_order: 'Đơn nhập hàng',
  history: 'Lịch sử chi tiền',
  summary: 'Tóm tắt trong ngày',
  today: 'Hôm nay có gì?',
  analysis: 'Kết quả kiểm hóa đơn',
  mandate: 'Quy tắc chi tiền',
  stats: 'Thống kê chi tiêu',
  expenses: 'Chi ngoài hóa đơn',
  bot_memory: 'Ghi nhớ của bot',
}
export const RECEIPT_LABEL: Record<ReceiptState, { label: string; cls: string }> = {
  waiting: { label: 'Chờ nhận hàng', cls: 'bg-ground text-muted' },
  short: { label: 'Nhận thiếu', cls: 'bg-amber-soft text-amber' },
  complete: { label: 'Đã nhận đủ', cls: 'bg-green-soft text-green' },
}

export const SEVERITY: Record<Severity, { label: string; pill: string; dot: string }> = {
  green: { label: 'Xanh', pill: 'bg-green-soft text-green', dot: 'bg-green' },
  yellow: { label: 'Vàng', pill: 'bg-amber-soft text-amber', dot: 'bg-[#e0a100]' },
  red: { label: 'Đỏ', pill: 'bg-red-soft text-red', dot: 'bg-red' },
}
export const vendorLabel = (i: InvoiceSummary) => i.vendor_name ?? 'Người bán chưa có trong danh bạ'

type Props = { pane: Pane; userName: string; onClose: () => void; onPane: (p: Pane) => void; onChat: (target: ChatTarget) => void }

export function RightPane({ pane, onClose, onPane, onChat }: Props) {
  const [paneWidth, setPaneWidth] = usePaneWidth()
  if (((pane.kind === 'vendor' || pane.kind === 'queue') && readSession()?.user.role === 'store_manager') || (['mandate', 'cashflow', 'history', 'summary', 'stats', 'expenses', 'bot_memory'].includes(pane.kind) && readSession()?.user.role === 'store_manager') || (pane.kind === 'bulk' && readSession()?.user.role !== 'owner')) return null
  const title = TITLE[pane.kind]
  return (
    <motion.aside
      aria-label={title}
      initial={{ opacity: 0, x: 24 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: 24 }}
      transition={{ duration: 0.18, ease: 'easeOut' }}
      style={{ '--pane-width': `${paneWidth}px` } as React.CSSProperties}
      className="relative flex w-[var(--pane-width)] max-w-full shrink-0 flex-col border-l border-line bg-surface max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-20 max-lg:w-[420px] max-lg:shadow-xl"
    >
      <PaneResizer width={paneWidth} onWidth={setPaneWidth} />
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
        {pane.kind === 'queue' && <QueueView onPane={onPane} filter={pane.filter} />}
        {pane.kind === 'bulk' && <BulkView key={pane.invoiceIds ? [...new Set(pane.invoiceIds)].sort().join(',') : 'queue'} onPane={onPane} invoiceIds={pane.invoiceIds} />}
        {pane.kind === 'cashflow' && <CashflowView onPane={onPane} onChat={onChat} />}
        {pane.kind === 'purchase_order' && <PurchaseOrderView key={pane.purchaseOrderId} purchaseOrderId={pane.purchaseOrderId} onPane={onPane} onChat={onChat} />}
        {pane.kind === 'history' && <HistoryView key={pane.period?.openKey ?? 'default'} period={pane.period} onPane={onPane} onChat={onChat} />}
        {pane.kind === 'summary' && <SummaryView onPane={onPane} onChat={onChat} />}
        {pane.kind === 'today' && <TodayDigestPane onPane={onPane} onChat={onChat} />}
        {pane.kind === 'analysis' && <AnalysisDetail conversationId={pane.conversationId} batchId={pane.batchId} onOpenInvoice={(invoiceId) => onPane({ kind: 'invoice', invoiceId })} />}
        {pane.kind === 'mandate' && <MandateView />}
        {pane.kind === 'stats' && <StatsView key={pane.period?.openKey ?? 'default'} period={pane.period} onPane={onPane} onChat={onChat} />}
        {pane.kind === 'expenses' && <ExpensesView />}
        {pane.kind === 'bot_memory' && <BotMemoryPane key={pane.botId} botId={pane.botId} onSelectBot={(botId) => onPane({ kind: 'bot_memory', botId })} />}
      </div>
    </motion.aside>
  )
}

// F7: when ingest could not tell which escrow-held order a delivery invoice belongs to, the owner picks it.
const LINKABLE = new Set(['investigating', 'pending_approval', 'blocked'])

function LinkPurchaseOrder({ invoiceId, vendorId, linkedId, totalVnd }: { invoiceId: string; vendorId: string; linkedId: string | null; totalVnd: number | null }) {
  const qc = useQueryClient()
  const escrows = useQuery({ queryKey: ['escrows', vendorId], queryFn: () => listEscrows(vendorId), retry: false })
  const held = (escrows.data ?? []).filter((e) => e.status === 'held')
  const orders = useQueries({ queries: held.map((e) => ({ queryKey: ['purchase-order', e.purchase_order_id], queryFn: () => getPurchaseOrder(e.purchase_order_id), retry: false })) })
  const write = useMutation({
    mutationFn: (purchase_order_id: string | null) => http(`/m/invoices/${invoiceId}:${purchase_order_id ? 'link' : 'unlink'}-purchase-order`, { body: purchase_order_id ? { purchase_order_id } : {}, headers: { 'Idempotency-Key': crypto.randomUUID() } }),
    // A new link changes the approval channel: drop the old preview so no signing step uses it.
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ['invoice', invoiceId] }), qc.invalidateQueries({ queryKey: ['approval-preview', invoiceId] })]),
  })
  if (!held.length && !linkedId) return null
  return (
    <Section title="Gắn với đơn đặt hàng">
      <p className="mb-2 text-[13px] text-muted">{linkedId ? 'Hóa đơn đang gắn với đơn đặt hàng giữ cọc. Gỡ trước khi duyệt nếu gắn nhầm.' : 'Người bán có đơn đang giữ cọc. Chọn đơn mà hóa đơn giao hàng này thuộc về để giải ngân đúng cọc.'}</p>
      <ul className="space-y-2">
        {held.map((e, i) => {
          const po = orders[i]?.data
          const diff = totalVnd === null ? null : totalVnd - e.amount_vnd
          const linked = linkedId === e.purchase_order_id
          if (linkedId && !linked) return null
          return (
            <li key={e.escrow_id} className="flex items-start gap-2 text-sm">
              <div className="min-w-0 flex-1">
                <p className="tabular-nums">Cọc {vnd(e.amount_vnd)} · {po ? `${po.store_name} · đặt ${orderDay(po.created_at)}` : orders[i]?.error ? 'Không tải được đơn đặt hàng' : 'Đang tải đơn…'}</p>
                {po && <p className="text-[12.5px] text-muted">{po.lines.map((l) => `${l.name} × ${quantity(l.quantity)}`).join(', ')}</p>}
                <p className={cn('text-[12.5px] tabular-nums', diff === 0 ? 'text-muted' : 'text-red')}>
                  {diff === null ? 'Hóa đơn chưa có tổng tiền' : diff === 0 ? 'Tổng hóa đơn bằng số tiền cọc' : `Tổng hóa đơn lệch ${diff > 0 ? '+' : '−'}${vnd(Math.abs(diff))} so với cọc; cổng thanh toán sẽ không giải ngân`}
                </p>
              </div>
              {linked
                ? <Button size="sm" variant="outline" disabled={write.isPending} onClick={() => write.mutate(null)}>Gỡ đơn này</Button>
                : <Button size="sm" variant="outline" disabled={write.isPending || diff !== 0} onClick={() => write.mutate(e.purchase_order_id)}>Gắn đơn này</Button>}
            </li>
          )
        })}
      </ul>
      {write.error && <p role="alert" className="mt-2 text-[13px] text-red">{operationMessage(write.error)}</p>}
    </Section>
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
  new: 'Chưa phân tích',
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
  const qc = useQueryClient()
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
    : <div className="p-5"><p role="alert" className="text-[13px] text-red">Không tải được hóa đơn. Vui lòng thử lại.</p><Button onClick={() => { void qc.refetchQueries({ queryKey: ['invoice', invoiceId] }); void qc.refetchQueries({ queryKey: ['findings', invoiceId] }) }}>Thử tải lại hóa đơn</Button></div>
  const sev = invoice.severity ? SEVERITY[invoice.severity] : null
  const ask = (bot: BotId, f?: Finding) => onChat(findingTarget(summary, canAsk(bot) ? bot : 'chief-accountant', f))

  return (
    <>
      <div className="px-5 pt-5 pb-4">
        <div className="flex items-center gap-2">
          {sev && <span className={cn('rounded-full px-2 py-0.5 text-xs font-semibold', sev.pill)}>{invoice.status === 'paid' ? `Kết quả điều tra: ${sev.label}` : sev.label}</span>}
          {invoice.severity && <BusinessHelp concept={invoice.severity} />}
          <span className={cn('text-xs', invoice.status === 'paid' ? 'rounded-full bg-green-soft px-2 py-0.5 font-semibold text-green' : 'text-muted')}>{STATUS_LABEL[invoice.status]}</span>
          <Button size="sm" variant="ghost" aria-label="Hỏi Kế toán trưởng về hóa đơn này" className="ml-auto text-muted" onClick={() => ask('chief-accountant')}>
            <MessageCircleQuestion size={16} aria-hidden /> Hỏi
          </Button>
        </div>
        <p className="mt-2 text-lg font-semibold">{vendorLabel(summary)}</p>
        <p className="text-sm text-muted">{[summary.symbol, summary.number, summary.store_name].filter((part) => part.trim()).join(' · ')}{invoice.due_on && ` · hạn ${dayLabel(invoice.due_on)}`}</p>
        {!summary.number.trim() && summary.original_filename && <p className="text-sm text-muted break-words">{uploadSourceLabel(summary.original_filename, summary.source)}{summary.received_at && ` · ${new Date(summary.received_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}`}</p>}
        <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{vnd(summary.total_vnd)}</p>
      </div>

      {readSession()?.user.role === 'owner' && invoice.vendor_id && (LINKABLE.has(invoice.status) || (invoice.status === 'escrow_held' && !invoice.purchase_order_id)) && !invoice.approval?.status?.startsWith('active') && (
        <LinkPurchaseOrder invoiceId={invoiceId} vendorId={invoice.vendor_id} linkedId={invoice.purchase_order_id} totalVnd={invoice.parsed.total_vnd || null} />
      )}

      {DECISION_TITLE[invoice.status] && (readSession()?.user.role !== 'store_manager' || invoice.status === 'escrow_held') && (invoice.status !== 'escrow_held' || invoice.purchase_order_id) && (
        <Section title={DECISION_TITLE[invoice.status]!}>
          {/* Remount on a new order link so an open signing step for the old channel is dropped. */}
          <DecisionArea key={invoice.purchase_order_id ?? 'no-order'} invoiceId={invoiceId} onAsk={(b) => ask(b)} />
        </Section>
      )}

      {invoice.severity === 'green' && invoice.status === 'pending_approval' && <div className="px-5"><AutoPayExplanation invoiceId={invoiceId} vendorId={invoice.vendor_id} amount={summary.total_vnd} /></div>}
      {invoice.brief.length > 0 && (
        <Section title="Tờ trình">
          {invoice.brief_outdated && <p role="note" className="mb-2 rounded-lg bg-amber-soft px-3 py-2 text-[13px] text-amber">{invoice.brief_outdated}</p>}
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
            {invoice.findings.map((f, index) => (
              <FindingRow key={f.finding_id ?? `${f.bot_id}:${index}`} finding={f} onAsk={!canAsk(f.bot_id) ? undefined : () => ask(f.bot_id as BotId, f)} onLocate={setAnchor} />
            ))}
          </ul>
        </Section>
      )}

      <Section title="Hóa đơn gốc">
        <DocumentView invoice={invoice} highlight={anchor ?? null} />
      </Section>

      <InvoiceTrace invoiceId={invoiceId} />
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
          {f.bot_id !== 'system' && <p className="mb-1 text-xs text-muted">Để làm gì <BusinessHelp concept="bot" description={display.role} /></p>}
          <EvidenceList items={f.evidence} />
          {located.length > 0 && <p className="text-xs text-muted">Xem dòng sai trên hóa đơn gốc</p>}
          {located.map((e, index) => (
            <button key={index} aria-label={index === 0 ? 'Chỉ chỗ này trên hóa đơn gốc' : `Chỉ chỗ này trên hóa đơn gốc · ${e.where}`} aria-description={e.where} onClick={() => onLocate({ ...e.anchor })} className="mt-1.5 text-xs font-medium text-ink underline decoration-line underline-offset-4 hover:decoration-ink">
              Chỉ chỗ này trên hóa đơn gốc{located.length > 1 && ` · ${e.where}`}
            </button>
          ))}
        </div>
      )}
      <div className="ml-[54px] mr-2"><MemoryReferences notes={f.memory_references} /></div>
    </li>
  )
}

function QueueView({ onPane, filter }: { onPane: (p: Pane) => void; filter?: 'blocked' }) {
  const remote = useApprovalQueue()
  const local = useQuery({ queryKey: ['invoices'], queryFn: listInvoices, retry: false })
  const localQueue = readSession()?.user.role === 'store_manager' || !readSession()
  const summaries = useInvoiceSummaries()
  const rawQueue = localQueue
    ? summaries.filter((i) => i.status === 'pending_approval' || i.status === 'blocked')
    : remote.data?.groups.flatMap((g) => g.invoices.map((i) => ({ ...toSummary(i, []), store_name: summaries.find((x) => x.invoice_id === i.invoice_id)?.store_name ?? (local.isPending ? 'Chưa tải xong quán' : local.error ? 'Không tải được quán' : i.store_id ? 'Chưa tải được tên quán' : 'Chưa gắn quán') }))) ?? []
  const queue = filter === 'blocked' ? rawQueue.filter((i) => i.status === 'blocked' || i.severity === 'red') : rawQueue
  const groups: [Severity, string][] = filter === 'blocked'
    ? [['red', 'Bị khóa: cần gỡ nguyên nhân']]
    : [['red', 'Bị khóa: cần gỡ nguyên nhân'], ['yellow', 'Cần bạn xem'], ['green', 'Sạch, chờ bạn duyệt']]
  if (localQueue ? local.error : remote.error) return <OperationError error={localQueue ? local.error : remote.error} retry={localQueue ? local.refetch : remote.refetch} />
  if ((localQueue ? local.isPending : remote.isPending)) return <p role="status" className="p-5 text-sm text-muted">Đang tải hàng chờ…</p>
  return (
    <>
      {filter === 'blocked' && (
        <div className="flex items-center justify-between gap-2 border-b border-line bg-red-soft/40 px-5 py-2.5 text-xs">
          <span className="font-medium text-red">Đang lọc: Hóa đơn bị chặn</span>
          <button type="button" className="font-medium text-ink underline" onClick={() => onPane({ kind: 'queue' })}>
            Xem toàn bộ hàng chờ
          </button>
        </div>
      )}
      {filter !== 'blocked' && <BulkEntry onOpen={() => onPane({ kind: 'bulk' })} />}
      {filter !== 'blocked' && summaries.some((i) => i.status === 'new') && <Section title="Chưa phân tích">
        <ul>{summaries.filter((i) => i.status === 'new').map((i) => <li key={i.invoice_id}>
          <button className="flex w-full justify-between gap-3 rounded-xl px-2 py-3 text-left text-sm hover:bg-hover" onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>
            <span>{vendorLabel(i)} · Chưa phân tích</span><span>{vnd(i.total_vnd)}</span>
          </button>
        </li>)}</ul>
      </Section>}
      {queue.length === 0 && <p className="p-5 text-sm text-muted">{filter === 'blocked' ? 'Không có hóa đơn bị chặn.' : 'Không còn hóa đơn nào chờ bạn.'}</p>}
      {groups.map(([sev, label]) => {
        const list = queue.filter((i) => i.severity === sev)
        if (list.length === 0) return null
        return (
          <Section key={sev} title={label}>
            <BusinessHelp concept={sev} />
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
    <div className="min-w-0 rounded-xl border border-line px-3 py-2.5 [overflow-wrap:anywhere]">
      <p className="text-xs text-muted">{label}</p>
      <p className="mt-0.5 text-[15px] font-semibold whitespace-nowrap tabular-nums">{value}</p>
      {hint && <p className="text-[11.5px] text-muted">{hint}</p>}
    </div>
  )
}

function CashflowView({ onPane, onChat }: { onPane: (p: Pane) => void; onChat: (t: ChatTarget) => void }) {
  return <CashFlowView onPane={onPane} onChat={onChat} />
}

function PurchaseOrderView({ purchaseOrderId, onPane, onChat }: { purchaseOrderId: string; onPane: (p: Pane) => void; onChat: (t: ChatTarget) => void }) {
  const canAskPayables = useBots().data?.some((b) => b.bot_id === 'accounts-payable' && acceptsQuestions(b))
  const user = readSession()?.user
  const ownerOrAccountant = user?.role === 'owner' || user?.role === 'accountant'
  const detail = useQuery({ queryKey: ['purchase-order', purchaseOrderId], queryFn: () => getPurchaseOrder(purchaseOrderId), retry: false })
  const po = detail.data
  const escrows = useQuery({ queryKey: ['escrows', po?.vendor_id], queryFn: () => listEscrows(po!.vendor_id), enabled: !!po && ownerOrAccountant, retry: false })
  const receive = useConfirmGoodsReceipt(purchaseOrderId)
  const received = !!po && po.goods_receipts.length > 0
  useEffect(() => { if (received) forgetReceiptKey(purchaseOrderId) }, [received, purchaseOrderId])
  if (detail.error && !po) return <OperationError error={detail.error} retry={detail.refetch} />
  if (!po) return <p role="status" className="p-5 text-sm text-muted">Đang tải đơn nhập…</p>
  const state = RECEIPT_LABEL[receiptState(po, po.goods_receipts)]
  const escrow = escrows.data?.find((e) => e.purchase_order_id === po.purchase_order_id)
  const canConfirm = po.status === 'open' && !received
    && (user?.role === 'owner' || (user?.role === 'store_manager' && user.store_ids.includes(po.store_id)))
  return (
    <>
      <div className="px-5 pt-5 pb-4">
        {detail.error && <p role="alert" className="mb-2 text-[13px] text-red">Không tải lại được đơn nhập; đang hiện dữ liệu lần trước. <button className="underline" disabled={detail.isFetching} onClick={() => void detail.refetch()}>Thử lại</button></p>}
        <span className={cn('rounded-full px-2 py-0.5 text-xs font-semibold', state.cls)}>{state.label}</span>
        <p className="mt-2 text-lg font-semibold">{po.vendor_name}</p>
        <p className="text-sm text-muted">{po.store_name} · đặt {orderDay(po.created_at)}</p>
        <p className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">{vnd(po.total_vnd)}</p>
        {escrow && <p className="mt-1 text-[13px] text-muted">Cọc tạm giữ {vnd(escrow.amount_vnd)}: {escrow.status === 'held' ? `đang giữ, hết hạn ${dayLabel(escrow.expires_on)}` : escrow.status === 'released' ? 'đã giải ngân' : escrow.status === 'refunded' ? 'đã hoàn về ví' : escrow.status === 'pending' ? 'đang khởi tạo' : 'không thành công'}</p>}
        {escrows.isPending && escrows.fetchStatus === 'fetching' && <p role="status" className="mt-1 text-[13px] text-muted">Đang tải cọc tạm giữ…</p>}
        {escrows.error && <p role="alert" className="mt-1 text-[13px] text-red">Không tải được cọc tạm giữ của đơn này. <button className="underline" onClick={() => void escrows.refetch()}>Thử lại</button></p>}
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
              const got = receivedQty(po, po.goods_receipts, l.sku)
              return (
                <tr key={l.sku} className="border-t border-line">
                  <td className="py-2">{l.name}<span className="block text-xs text-muted">{/* Whole đồng is enough to read a price; the exact decimal stays in the data. */}{vnd(Math.round(Number(l.unit_price)))} / đơn vị, chưa VAT</span></td>
                  <td className="py-2 text-right tabular-nums">{quantity(l.quantity)}</td>
                  <td className={cn('py-2 text-right tabular-nums', got < Number(l.quantity) && 'font-medium text-amber')}>{quantity(String(got))}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {canConfirm && <Button variant="outline" className="mt-3 w-full" disabled={receive.isPending} onClick={() => receive.mutate(po)}>
          {receive.isPending ? 'Đang ghi nhận…' : 'Xác nhận đã nhận đủ hàng'}
        </Button>}
        {receive.error && (uncertainWrite(receive.error)
          ? received
            ? <p role="status" className="mt-2 text-[13px] text-green">Lần gửi trước đã tới máy chủ: phiếu nhập hàng đã được ghi nhận.</p>
            : <p role="alert" className="mt-2 text-[13px] text-red">{operationMessage(receive.error)} Bấm xác nhận lại để kiểm tra; thao tác không bị ghi hai lần.</p>
          : <p role="alert" className="mt-2 text-[13px] text-red">{operationMessage(receive.error)}{received && ' Đơn này đã có phiếu nhập hàng.'}</p>)}
        {receive.isSuccess && <p role="status" className="mt-2 text-[13px] text-green">Đã xác nhận nhận hàng.</p>}
      </Section>
      {po.invoices.length > 0 && (
        <Section title="Hóa đơn của đơn này">
          {po.invoices.map((invoice) => (
            <button key={invoice.invoice_id} onClick={() => onPane({ kind: 'invoice', invoiceId: invoice.invoice_id })} className="-mx-2 flex w-[calc(100%+16px)] items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
              <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', invoice.severity ? SEVERITY[invoice.severity].dot : 'bg-line')} />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{[invoice.symbol, invoice.number].filter((part) => part.trim()).join(' · ') || 'Hóa đơn chưa có số'}</span>
                <span className="block text-[13px] text-muted">{STATUS_LABEL[invoice.status]}</span>
              </span>
              <span className="text-sm tabular-nums">{vnd(invoice.total_vnd)}</span>
            </button>
          ))}
        </Section>
      )}
      <div className="px-5 py-4">
        <Button variant="outline" className="w-full" disabled={!canAskPayables} onClick={() => onChat({ botId: 'accounts-payable', purchaseOrderId: po.purchase_order_id, title: `Đơn nhập ${po.vendor_name}`, fresh: true })}>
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
    {vendor.data.accounts.map((a) => <p key={a.vendor_account_id}>{a.bank_name ?? 'Chưa biết ngân hàng'} · {a.account_number_masked ?? 'Chưa có số tài khoản'} · {a.status === 'verified' ? 'Đã xác minh' : a.status === 'escrow_only' ? 'Chỉ cọc tạm giữ' : 'Đã ngừng'}</p>)}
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

// Side pane width: dragged or set with arrow keys on its left edge, remembered on this device only.
const PANE_WIDTH_KEY = 'paymatch.pane-width'
const PANE_MIN = 360
const PANE_DEFAULT = 420
const paneMax = () => Math.max(PANE_MIN, Math.round(window.innerWidth * 0.6))
const clampPane = (w: number) => Math.min(Math.max(Math.round(w), PANE_MIN), paneMax())

function usePaneWidth() {
  const [width, setWidth] = useState(() => {
    try { const saved = Number(localStorage.getItem(PANE_WIDTH_KEY)); return saved ? clampPane(saved) : PANE_DEFAULT } catch { return PANE_DEFAULT }
  })
  const update = (w: number) => {
    const next = clampPane(w)
    setWidth(next)
    try { localStorage.setItem(PANE_WIDTH_KEY, String(next)) } catch { /* width still applies for this visit */ }
  }
  return [width, update] as const
}

function PaneResizer({ width, onWidth }: { width: number; onWidth: (w: number) => void }) {
  const start = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const handle = event.currentTarget
    handle.setPointerCapture(event.pointerId)
    const x0 = event.clientX
    const move = (e: PointerEvent) => onWidth(width + (x0 - e.clientX))
    const stop = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', stop); handle.removeEventListener('pointercancel', stop) }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', stop)
    handle.addEventListener('pointercancel', stop)
  }
  return <div
    role="separator"
    aria-orientation="vertical"
    aria-label="Kéo để đổi độ rộng khung bên phải"
    aria-valuemin={PANE_MIN}
    aria-valuemax={paneMax()}
    aria-valuenow={width}
    tabIndex={0}
    onPointerDown={start}
    onDoubleClick={() => onWidth(PANE_DEFAULT)}
    onKeyDown={(e) => {
      if (e.key === 'ArrowLeft') { e.preventDefault(); onWidth(width + 40) }
      if (e.key === 'ArrowRight') { e.preventDefault(); onWidth(width - 40) }
    }}
    className="group absolute inset-y-0 -left-1.5 z-10 hidden w-3 cursor-col-resize touch-none lg:block focus-visible:outline-none"
  ><span aria-hidden className="mx-auto block h-full w-0.5 bg-transparent transition-colors group-hover:bg-accent/40 group-focus-visible:bg-accent" /></div>
}
