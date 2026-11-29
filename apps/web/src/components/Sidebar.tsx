import { listStores, listInvoices, toSummary } from '../api/invoices'
import { AnimatePresence, motion } from 'motion/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BarChart3, Bell, Bot, Building2, Inbox, MessageSquare, PackageCheck, PanelLeft, ReceiptText, Search, SlidersHorizontal, Wallet, type LucideIcon } from 'lucide-react'
import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from 'react'
import type { BotId, Conversation, InvoiceSummary, Severity } from '../api/types'
import { BOTS } from '../bots'
import { acceptsQuestions, activeManifest, useBots } from '../api/bots'
import { GRADIENT } from '../landing/motion'
import { cn } from '../lib/cn'
import { dueByDay } from '../lib/cashflow'
import { dayLabel, millions, shortTime, vnd } from '../lib/format'
import { receiptState, type ReceiptState } from '../lib/purchasing'
import { botOf, type ChatTarget } from '../lib/threads'
import { reasonLabel, STATUS_LABEL } from '../labels'
import { BotAvatar } from './BotAvatar'
import * as core from '../sandbox/core'
import { readSession } from '../lib/session'
import { useApprovalQueue, useMandateData } from '../api/operation-queries'
import { BulkEntry, MandateDetails, OperationError } from './Operations'
import { purchaseOrderViews, summaries, useSandbox } from '../sandbox/view'
import { invoiceTitle, RECEIPT_LABEL, type Pane } from './RightPane'
import { markNotificationRead } from '../api/notifications'
import { useInvoiceSummaries, useNotifications } from '../api/queries'

type Section = 'chat' | 'queue' | 'cashflow' | 'purchasing' | 'invoices' | 'reports' | 'vendors' | 'bots' | 'mandate' | 'notifications'

const CLOSE_DELAY_MS = 220
const CHIEF: BotId = 'chief-accountant'
const inQueue = (i: InvoiceSummary) => i.status === 'pending_approval' || i.status === 'blocked'

const SECTIONS: { id: Section; label: string; icon: LucideIcon; bottom?: boolean }[] = [
  { id: 'chat', label: 'Trò chuyện', icon: MessageSquare },
  { id: 'queue', label: 'Hàng chờ duyệt', icon: Inbox },
  { id: 'cashflow', label: 'Dòng tiền', icon: Wallet },
  { id: 'purchasing', label: 'Nhập hàng', icon: PackageCheck },
  { id: 'invoices', label: 'Hóa đơn', icon: ReceiptText },
  { id: 'reports', label: 'Báo cáo', icon: BarChart3 },
  { id: 'vendors', label: 'Nhà cung cấp', icon: Building2 },
  { id: 'bots', label: 'Đội bot', icon: Bot },
  { id: 'mandate', label: 'Quy tắc chi tiền', icon: SlidersHorizontal },
  { id: 'notifications', label: 'Thông báo', icon: Bell, bottom: true },
]

const SEVERITY_DOT: Record<Severity, string> = { red: 'bg-red', yellow: 'bg-[#e0a100]', green: 'bg-green' }
const ACCOUNT_LABEL = { verified: 'TK đã xác minh', escrow_only: 'Chỉ cọc tạm giữ', retired: 'TK đã ngừng' }

type Props = { conversations: Conversation[]; activeId: string | null; activeBot: BotId; onOpen: (target: ChatTarget) => void; onPane: (pane: Pane) => void; footer?: ReactNode; conversationsLoading?: boolean; conversationsError?: unknown; onRefresh?: () => unknown }

export function Sidebar({ conversations, activeId, activeBot, onOpen, onPane, footer, conversationsLoading, conversationsError, onRefresh }: Props) {
  const [hovered, setHovered] = useState<Section | null>(null)
  const [pinned, setPinned] = useState<Section | null>(null)
  const closeTimer = useRef<number | undefined>(undefined)
  const shown = hovered ?? pinned
  const badge: Partial<Record<Section, number>> = { queue: useInvoiceSummaries().filter(inQueue).length, notifications: useNotifications().filter((n) => n.read_at === null).length }

  const hover = (id: Section) => {
    window.clearTimeout(closeTimer.current)
    setHovered(id)
  }
  const scheduleClose = () => {
    window.clearTimeout(closeTimer.current)
    closeTimer.current = window.setTimeout(() => setHovered(null), CLOSE_DELAY_MS)
  }
  useEffect(() => () => window.clearTimeout(closeTimer.current), [])

  const open = (target: ChatTarget) => {
    onOpen(target)
    setHovered(null)
  }
  const showPane = (pane: Pane) => {
    onPane(pane)
    setHovered(null)
  }
  const togglePin = (id: Section) => setPinned((p) => (p === id ? null : id))

  return (
    <div
      className="relative z-30 flex h-full shrink-0"
      onMouseEnter={() => window.clearTimeout(closeTimer.current)}
      onMouseLeave={scheduleClose}
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && scheduleClose()}
      onKeyDown={(e) => e.key === 'Escape' && setHovered(null)}
    >
      <nav aria-label="Điều hướng chính" className="flex h-full w-[60px] flex-col items-center gap-1 py-3">
        <span aria-label="PayMatch" className="mb-3 grid size-9 place-items-center rounded-xl text-[13px] font-bold tracking-tight text-white" style={{ background: GRADIENT }}>PM</span>
        {SECTIONS.filter((s) => s.id !== 'mandate' || ['owner', 'accountant'].includes(readSession()?.user.role ?? '')).map(({ id, label, icon: Icon, bottom }) => (
          <button
            key={id}
            aria-label={label}
            aria-expanded={shown === id}
            aria-pressed={pinned === id}
            title={label}
            onMouseEnter={() => hover(id)}
            onFocus={() => hover(id)}
            onClick={() => togglePin(id)}
            className={cn(
              'relative grid size-10 place-items-center rounded-xl text-muted hover:text-ink',
              bottom && 'mt-auto',
              shown === id ? 'bg-surface text-ink shadow-sm' : 'hover:bg-hover',
              id === 'mandate' && 'mt-3',
            )}
          >
            <Icon size={19} strokeWidth={1.8} aria-hidden />
            {badge[id] ? <span className="absolute top-1 right-1 grid min-w-4 place-items-center rounded-full bg-red px-1 text-[10px] leading-4 font-semibold text-surface">{badge[id]}</span> : null}
            {pinned === id && <span aria-hidden className="absolute -left-[7px] h-5 w-[3px] rounded-full bg-ink" />}
          </button>
        ))}
        {footer}
      </nav>

      <AnimatePresence initial={false}>
        {shown && (
          <motion.aside
            key="panel"
            aria-label={SECTIONS.find((s) => s.id === shown)!.label}
            initial={{ opacity: 0, x: -10 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -10 }}
            transition={{ duration: 0.15, ease: 'easeOut' }}
            className={cn(
              'flex h-[calc(100%-16px)] w-[300px] flex-col self-center overflow-hidden rounded-2xl border border-line bg-surface',
              // Below lg a pinned panel floats too, so the chat keeps its width on narrow screens.
              pinned ? 'relative mr-2 max-lg:absolute max-lg:top-2 max-lg:left-[60px] max-lg:mr-0 max-lg:shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]' : 'absolute top-2 left-[60px] shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]',
            )}
          >
            <PanelHeader title={SECTIONS.find((s) => s.id === shown)!.label} pinned={pinned === shown} onPin={() => togglePin(shown)} />
            <div className="flex-1 overflow-y-auto px-2 pb-3">
              {(shown === 'chat' || shown === 'bots') && conversationsLoading && <p role="status" className="p-3 text-sm">Đang tải hội thoại…</p>}
              {(shown === 'chat' || shown === 'bots') && !!conversationsError && <OperationError error={conversationsError} retry={onRefresh ?? (() => {})} />}
              {(shown === 'chat' || shown === 'bots') && <ChatPanel emptyConfirmed={!conversationsLoading && !conversationsError} conversations={conversations} activeId={activeId} activeBot={activeBot} onOpen={open} />}
              {shown === 'queue' && <QueuePanel onOpen={open} onPane={showPane} />}
              {shown === 'cashflow' && <CashflowPanel onPane={showPane} onOpen={open} />}
              {shown === 'purchasing' && <PurchasingPanel onPane={showPane} />}
              {shown === 'invoices' && <InvoicesPanel onOpen={open} />}
              {shown === 'reports' && <ReportsPanel onPane={showPane} />}
              {shown === 'vendors' && <VendorsPanel onOpen={open} />}
              {shown === 'mandate' && <MandatePanel onOpen={open} onPane={showPane} />}
              {shown === 'notifications' && <NotificationsPanel onOpen={open} onPane={showPane} />}
            </div>
          </motion.aside>
        )}
      </AnimatePresence>
    </div>
  )
}

function PanelHeader({ title, pinned, onPin }: { title: string; pinned: boolean; onPin: () => void }) {
  return (
    <div className="flex items-center gap-1 px-4 pt-3.5 pb-2">
      <h2 className="text-[17px] font-semibold tracking-tight">{title}</h2>
      <button
        aria-label={pinned ? 'Bỏ ghim thanh bên' : 'Ghim thanh bên'}
        aria-pressed={pinned}
        title={pinned ? 'Bỏ ghim' : 'Ghim'}
        onClick={onPin}
        className={cn('ml-auto grid size-9 place-items-center rounded-lg text-muted hover:bg-hover hover:text-ink', pinned && 'bg-hover text-ink')}
      >
        <PanelLeft size={17} aria-hidden />
      </button>
    </div>
  )
}

function Row({ onClick, active, leading, title, meta, sub, children }: { onClick: () => void; active?: boolean; leading?: ReactNode; title: ReactNode; meta?: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <li>
      <button onClick={onClick} aria-current={active ? 'page' : undefined} className={cn('flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left hover:bg-hover', active && 'bg-hover')}>
        {leading}
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span className="truncate text-sm font-medium">{title}</span>
            {meta && <span className="ml-auto shrink-0 text-xs text-muted tabular-nums">{meta}</span>}
          </span>
          {sub && <span className="block truncate text-[13px] text-muted">{sub}</span>}
          {children}
        </span>
      </button>
    </li>
  )
}

const Label = ({ children }: { children: ReactNode }) => <h3 className="px-2.5 pt-4 pb-1 text-xs font-medium text-muted">{children}</h3>

function ChatPanel({ conversations, activeId, activeBot, onOpen, emptyConfirmed }: { emptyConfirmed: boolean; conversations: Conversation[]; activeId: string | null; activeBot: BotId; onOpen: (t: ChatTarget) => void }) {
  const [query, setQuery] = useState('')
  const q = query.trim().toLowerCase()
  const catalog = useBots()
  const available = [ { id: CHIEF, name: BOTS[CHIEF].name, role: BOTS[CHIEF].role }, ...(catalog.data ?? []).filter(acceptsQuestions).map((b) => ({ id: b.bot_id, name: activeManifest(b)!.name, role: activeManifest(b)!.description })) ]
  const bots = available.filter((b) => b.name.toLowerCase().includes(q))
  const threads = conversations.filter((c) => (c.title ?? 'Cuộc trò chuyện').toLowerCase().includes(q))

  return (
    <>
      <label className="mx-1 mb-1 flex h-9 items-center gap-2 rounded-lg bg-ground px-2.5 text-muted focus-within:ring-2 focus-within:ring-ink/15">
        <Search size={15} aria-hidden />
        <span className="sr-only">Tìm bot hoặc cuộc trò chuyện</span>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Tìm bot, cuộc trò chuyện" className="w-full bg-transparent text-sm text-ink outline-none placeholder:text-muted" />
      </label>
      {catalog.isPending && <p role="status" className="p-3 text-sm">Đang tải bot…</p>}
      {catalog.error && <OperationError error={catalog.error} retry={catalog.refetch} />}
      <Label>Đội kế toán</Label>
      <ul>
        {bots.map(({ id, name, role }) => {
          const latest = conversations.find((c) => botOf(c) === id)
          return (
            <Row
              key={id}
              active={activeBot === id}
              onClick={() => onOpen({ botId: id, conversationId: latest?.conversation_id })}
              leading={<BotAvatar id={id} size={44} />}
              title={name}
              meta={latest && shortTime(latest.updated_at)}
              sub={latest?.title || role}
            />
          )
        })}
      </ul>
      {emptyConfirmed && !conversations.length && <p className="px-3 py-2 text-sm text-muted">Chưa có cuộc trò chuyện nào.</p>}
      {threads.length > 0 && <Label>Cuộc trò chuyện gần đây</Label>}
      <ul>
        {threads.map((c) => (
          <Row key={c.conversation_id} active={c.conversation_id === activeId} onClick={() => onOpen({ botId: botOf(c), conversationId: c.conversation_id })} leading={<BotAvatar id={botOf(c)} size={24} animated={false} />} title={<span className="font-normal">{c.title || 'Cuộc trò chuyện'}</span>} />
        ))}
      </ul>
    </>
  )
}

const invoiceTarget = (i: InvoiceSummary): ChatTarget => ({ botId: CHIEF, invoiceId: i.invoice_id, title: invoiceTitle(i) })
const vendorName = (i: InvoiceSummary) => i.vendor_name ?? 'Người bán chưa có trong danh bạ'

function SeverityDot({ severity }: { severity: Severity | null }) {
  return <span aria-hidden className={cn('size-2.5 shrink-0 rounded-full', severity ? SEVERITY_DOT[severity] : 'bg-line')} />
}

function QueuePanel({ onOpen, onPane }: { onOpen: (t: ChatTarget) => void; onPane: (p: Pane) => void }) {
  const remote = useApprovalQueue()
  const stores = useQuery({ queryKey: ['stores'], queryFn: listStores, retry: false }).data ?? []
  const local = useQuery({ queryKey: ['invoices'], queryFn: listInvoices, retry: false })
  const localQueue = readSession()?.user.role === 'store_manager' || !readSession()
  const summaries = useInvoiceSummaries()
  const queue = localQueue ? summaries.filter(inQueue) : remote.data?.groups.flatMap((g) => g.invoices.map((i) => toSummary(i, stores))) ?? []
  if (localQueue ? local.error : remote.error) return <OperationError error={localQueue ? local.error : remote.error} retry={localQueue ? local.refetch : remote.refetch} />
  const groups: [Severity, string][] = [['red', 'Bị khóa: cần gỡ nguyên nhân'], ['yellow', 'Cần bạn xem'], ['green', 'Sạch, chờ bạn duyệt']]
  return (
    <>
      <button onClick={() => onPane({ kind: 'queue' })} className="mx-1 mt-1 flex h-10 w-[calc(100%-8px)] items-center justify-center rounded-xl bg-accent text-sm font-medium text-on-accent hover:bg-accent/85">
        Mở hàng chờ duyệt
      </button>
      {(localQueue ? local.isPending : remote.isPending) && <p role="status" className="p-3 text-sm text-muted">Đang tải hàng chờ…</p>}
      {!(localQueue ? local.isPending : remote.isPending) && !queue.length && <p className="p-3 text-sm text-muted">Không còn hóa đơn nào chờ bạn.</p>}
      <BulkEntry onOpen={() => onPane({ kind: 'bulk' })} />
      {groups.filter(([sev]) => queue.some((i) => i.severity === sev)).map(([sev, label]) => (
        <section key={sev}>
          <Label>{label}</Label>
          <ul>
            {queue.filter((i) => i.severity === sev).map((i) => (
              <Row key={i.invoice_id} onClick={() => onOpen(invoiceTarget(i))} leading={<SeverityDot severity={i.severity} />} title={vendorName(i)} meta={vnd(i.total_vnd)} sub={i.store_name}>
                <span className={cn('mt-0.5 block text-[13px] leading-snug', sev === 'red' ? 'text-red' : sev === 'yellow' ? 'text-amber' : 'text-muted')}>
                  {i.reason_codes.map(reasonLabel).join(' · ')}
                </span>
              </Row>
            ))}
          </ul>
        </section>
      ))}
      <p className="px-2.5 pt-4 text-xs text-muted">Chọn một hóa đơn để xem chi tiết và hỏi Kế toán trưởng. Duyệt vẫn cần xác thực.</p>
    </>
  )
}

function InvoicesPanel({ onOpen }: { onOpen: (t: ChatTarget) => void }) {
  return (
    <ul className="pt-1">
      {useInvoiceSummaries().map((i) => (
        <Row key={i.invoice_id} onClick={() => onOpen(invoiceTarget(i))} leading={<SeverityDot severity={i.severity} />} title={vendorName(i)} meta={vnd(i.total_vnd)} sub={`${i.symbol} · ${i.number} · ${STATUS_LABEL[i.status]}`} />
      ))}
    </ul>
  )
}

function VendorsPanel({ onOpen }: { onOpen: (t: ChatTarget) => void }) {
  const s = useSandbox()
  const status = (id: string) => (['verified', 'escrow_only'] as const).find((st) => s.accounts.some((a) => a.vendor_id === id && a.status === st)) ?? null
  return (
    <ul className="pt-1">
      {s.vendors.map((v) => ({ ...v, account_status: status(v.vendor_id) })).map((v) => (
        <Row
          key={v.vendor_id}
          onClick={() => onOpen({ botId: CHIEF, title: `NCC ${v.name}`, fresh: true })}
          leading={<span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-ground text-xs font-semibold text-muted">{v.name.split(' ').slice(0, 2).map((w) => w[0]).join('').toUpperCase()}</span>}
          title={v.name}
          sub={`MST ${v.tax_id} · ${v.account_status ? ACCOUNT_LABEL[v.account_status] : 'Chưa có TK'}`}
        />
      ))}
    </ul>
  )
}

function MandatePanel({ onOpen, onPane }: { onOpen: (t: ChatTarget) => void; onPane: (p: Pane) => void }) {
  const canAskTreasury = useBots().data?.some((b) => b.bot_id === 'treasury' && acceptsQuestions(b))
  const data = useMandateData()
  if (!data.enabled) return null
  if (data.error) return <OperationError error={data.error} retry={data.refetch} />
  if (data.loading) return <p role="status" className="p-3 text-sm text-muted">Đang tải quy tắc chi tiền…</p>
  return (
    <>
      <MandateDetails mandate={data.mandate!} platform={data.platform!} vendors={data.vendors!} suspensions={data.suspensions!} />
      <button onClick={() => onPane({ kind: 'mandate' })} className="mx-1 mt-3 flex h-10 w-[calc(100%-8px)] items-center justify-center rounded-xl bg-accent text-sm font-medium text-on-accent hover:bg-accent/85">
        {readSession()?.user.role === 'owner' ? 'Sửa quy tắc, mở lại tự chi' : 'Xem quy tắc chi tiền'}
      </button>
      <button disabled={!canAskTreasury} onClick={() => onOpen({ botId: 'treasury', title: 'Hạn mức chi', fresh: true })} className="mx-1 mt-2 flex h-10 w-[calc(100%-8px)] items-center justify-center gap-2 rounded-xl border border-line text-sm font-medium hover:bg-hover">
        <BotAvatar id="treasury" size={22} animated={false} /> Hỏi Thủ quỹ về hạn mức
      </button>
    </>
  )
}

function NotificationsPanel({ onOpen, onPane }: { onOpen: (t: ChatTarget) => void; onPane: (p: Pane) => void }) {
  const notifications = useNotifications()
  const qc = useQueryClient()
  const mounted = useRef(false)
  const markUnread = useEffectEvent(() => {
    const unread = notifications.filter((n) => n.read_at === null)
    if (unread.length === 0) return
    void Promise.allSettled(unread.map((n) => markNotificationRead(n.notification_id)))
      .then(() => qc.invalidateQueries({ queryKey: ['notifications'] }))
  })
  // Opening the list marks everything in it as read, like a mail client.
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      // Strict Mode can replay the effect while the panel is still open.
      queueMicrotask(() => {
        if (!mounted.current) markUnread()
      })
    }
  }, [])
  if (notifications.length === 0) return <p className="px-2.5 pt-2 text-sm text-muted">Chưa có thông báo.</p>
  return (
    <ul className="pt-1">
      {notifications.map((n) => (
        <Row
          key={n.notification_id}
          onClick={() => (n.kind === 'daily_summary' ? onPane({ kind: 'summary' }) : n.invoice_ids[0] ? onOpen({ botId: CHIEF, invoiceId: n.invoice_ids[0], title: n.title }) : onOpen({ botId: CHIEF, title: n.title, fresh: true }))}
          leading={<span aria-hidden className={cn('size-2 shrink-0 rounded-full', n.read_at ? 'bg-transparent' : 'bg-[#1c7ed6]')} />}
          title={n.title}
          meta={shortTime(n.created_at)}
          sub={n.body}
        />
      ))}
    </ul>
  )
}

function CashflowPanel({ onPane, onOpen }: { onPane: (p: Pane) => void; onOpen: (t: ChatTarget) => void }) {
  const canAskTreasury = useBots().data?.some((b) => b.bot_id === 'treasury' && acceptsQuestions(b))
  const s = useSandbox()
  const WALLET = { balance_vnd: s.balance_vnd, as_of: core.nowIso() }
  const days = dueByDay(summaries(s), s.today, 7)
  const due = days.reduce((sum, d) => sum + d.total_vnd, 0)
  const next = days.filter((d) => d.invoices.length > 0).slice(0, 4)
  return (
    <>
      <div className="mx-1 mt-1 rounded-xl border border-line px-3 py-3">
        <p className="text-xs text-muted">Số dư ví lúc {shortTime(WALLET.as_of)}</p>
        <p className="text-2xl font-semibold tracking-tight tabular-nums">{vnd(WALLET.balance_vnd)}</p>
        <div className="mt-2 flex gap-4 text-[13px]">
          <span><span className="block text-xs text-muted">Phải trả 7 ngày</span><span className="font-medium tabular-nums">{millions(due)}</span></span>
          <span><span className="block text-xs text-muted">Còn lại</span><span className="font-medium tabular-nums">{millions(WALLET.balance_vnd - due)}</span></span>
        </div>
      </div>
      <Label>Sắp đến hạn</Label>
      <ul>
        {next.map((d) => (
          <Row key={d.date} onClick={() => onPane({ kind: 'cashflow' })} title={dayLabel(d.date)} meta={vnd(d.total_vnd)} sub={d.invoices.map(vendorName).join(', ')} />
        ))}
      </ul>
      <button onClick={() => onPane({ kind: 'cashflow' })} className="mx-1 mt-3 flex h-10 w-[calc(100%-8px)] items-center justify-center rounded-xl bg-accent text-sm font-medium text-on-accent hover:bg-accent/85">
        Xem dòng tiền 7 ngày
      </button>
      <div className="mx-1 mt-2 grid grid-cols-2 gap-2">
        <button onClick={() => onPane({ kind: 'summary' })} className="h-10 rounded-xl border border-line text-sm font-medium hover:bg-hover">Tóm tắt ngày</button>
        <button onClick={() => onPane({ kind: 'history' })} className="h-10 rounded-xl border border-line text-sm font-medium hover:bg-hover">Lịch sử chi</button>
      </div>
      <button disabled={!canAskTreasury} onClick={() => onOpen({ botId: 'treasury', title: 'Dòng tiền 7 ngày tới', fresh: true })} className="mx-1 mt-2 flex h-10 w-[calc(100%-8px)] items-center justify-center gap-2 rounded-xl border border-line text-sm font-medium hover:bg-hover">
        <BotAvatar id="treasury" size={22} animated={false} /> Hỏi Thủ quỹ
      </button>
    </>
  )
}

const RECEIPT_ORDER: ReceiptState[] = ['short', 'waiting', 'complete']

function PurchasingPanel({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const orders = purchaseOrderViews(s).filter((p) => p.status !== 'cancelled').map((po) => ({ po, state: receiptState(po, s.receipts) }))
  return (
    <>
      {RECEIPT_ORDER.map((state) => {
        const group = orders.filter((o) => o.state === state)
        if (group.length === 0) return null
        return (
          <section key={state}>
            <Label>{RECEIPT_LABEL[state].label}</Label>
            <ul>
              {group.map(({ po }) => (
                <Row
                  key={po.purchase_order_id}
                  onClick={() => onPane({ kind: 'purchase_order', purchaseOrderId: po.purchase_order_id })}
                  leading={<span aria-hidden className={cn('grid size-9 shrink-0 place-items-center rounded-lg', RECEIPT_LABEL[state].cls)}><PackageCheck size={17} /></span>}
                  title={po.vendor_name}
                  meta={vnd(po.total_vnd)}
                  sub={`${po.store_name} · giao ${dayLabel(po.expected_on)}`}
                />
              ))}
            </ul>
          </section>
        )
      })}
      <p className="px-2.5 pt-4 text-xs text-muted">Quán xác nhận nhận hàng thì hóa đơn mới được đối chiếu đủ ba bên.</p>
    </>
  )
}

// sim-world controls: stand-ins for the scenario endpoints (sim-world-api.md), clearly separate from the owner's tools.

function ReportsPanel({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const month = core.spendingReport(`${s.today.slice(0, 8)}01`, s.today)
  const expenses = s.expenses.filter((e) => e.spent_on.startsWith(s.today.slice(0, 7)))
  return (
    <ul className="pt-1">
      <Row onClick={() => onPane({ kind: 'stats' })} title="Thống kê chi tiêu" meta={millions(month.paid_vnd)} sub="Tháng này, theo ngày và nhà cung cấp" />
      <Row onClick={() => onPane({ kind: 'history' })} title="Lịch sử chi tiền" sub="Sổ chi đầy đủ, tải về CSV" />
      <Row onClick={() => onPane({ kind: 'summary' })} title="Tóm tắt trong ngày" sub="Tự chi, đã duyệt, chờ duyệt, bị khóa" />
      <Row onClick={() => onPane({ kind: 'expenses' })} title="Chi ngoài hóa đơn" meta={millions(month.expenses_vnd)} sub={`${expenses.length} khoản tháng này, lập bảng kê`} />
    </ul>
  )
}
