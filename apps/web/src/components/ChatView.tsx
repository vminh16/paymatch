import { AnswerBody, CitationValue } from './AnswerBody'
import { BusinessHelp } from './BusinessHelp'
import { AnalysisFlow } from './AnalysisFlow'
import { PurchaseOrderContextCard } from './PurchaseOrderContextCard'
import { useBotDisplay } from '../api/bots'
import { operationMessage } from '../api/operation-errors'
import { ActionFeedback } from './ui/action-feedback'
import { ArrowUp, FileCode2, Paperclip, PanelRightOpen, SquarePen, Upload } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from 'react'
import type { BotId, ConversationDetail, InvoiceSummary, Message, ProposedAction } from '../api/types'
import { readSession } from '../lib/session'
import { reasonLabel, sourceLabel, snapshotTime } from '../labels'
import { cn } from '../lib/cn'
import { vnd } from '../lib/format'
import { scrollWithin } from '../lib/scroll'
import { STATUS_LABEL } from '../labels'
import { BOTS } from '../bots'
import { SAMPLE_FILES } from '../demo/samples'
import { BotAvatar } from './BotAvatar'
import { DecisionArea } from './Decision'
import { EvidenceList } from './Evidence'
import { MemoryReferences } from './MemoryReferences'
import { ThinkingTimeline } from './ThinkingTimeline'
import { TodayDigestCard } from './TodayDigest'
import { Button } from './ui/button'
import { displayText, enumLabel } from '../lib/display-text'
import { useInvoiceSummaries, useInvoiceView } from '../api/queries'

const SEVERITY_STYLE = {
  green: { label: 'Xanh', cls: 'bg-green-soft text-green' },
  yellow: { label: 'Vàng', cls: 'bg-amber-soft text-amber' },
  red: { label: 'Đỏ', cls: 'bg-red-soft text-red' },
}

type Props = {
  conversation: ConversationDetail | null
  bot: BotId
  invoiceId?: string
  purchaseOrderId?: string
  onOpenPurchaseOrder?: (id: string) => void
  draftTitle?: string
  draftText?: string
  onDraftChange?: (text: string) => void
  sending: boolean
  sendingText?: string
  blocked?: string | null
  error?: string | null
  onRefresh?: () => void
  onArchive?: () => void
  localNotice?: string
  onSend: (text: string) => void | Promise<boolean>
  onNew: (bot: BotId) => void
  onAction: (action: ProposedAction) => void
  onUpload: (file: File | Blob, name: string) => Promise<string | null>
  onOpenInvoice: (invoiceId: string) => void
  onOpenSource?: (source: NonNullable<import('../api/types').CitationSource['open']>) => void
  onOpenToday?: () => void
  onOpenAnalysis?: (conversationId: string, batchId: string) => void
  onAskDigest?: (title: string, prompt: string) => void
  paneInvoiceId?: string | null
}

export function ChatView({ conversation, bot, invoiceId, purchaseOrderId, onOpenPurchaseOrder, draftTitle, sending, sendingText, onSend, onNew, onAction, onUpload, onOpenInvoice, onOpenSource, onOpenToday, onOpenAnalysis, onAskDigest, paneInvoiceId, blocked, error, onRefresh, onArchive, localNotice, draftText, onDraftChange }: Props) {
  const orderId = conversation?.context?.purchase_order_id ?? purchaseOrderId
  const orderCard = orderId && <PurchaseOrderContextCard purchaseOrderId={orderId} onOpen={() => onOpenPurchaseOrder?.(orderId)} />
  const display = useBotDisplay(bot)
  const messages = conversation?.messages ?? []
  const pending = messages.some((m) => m.status === 'pending')
  const invoiceView = useInvoiceView(conversation?.context?.invoice_id ?? invoiceId)
  const inputBlocked = blocked ?? (conversation?.status === 'archived' ? 'Cuộc trò chuyện đã lưu trữ. Hãy mở cuộc trò chuyện mới.' : pending ? 'Đang chờ câu trả lời. Bạn có thể làm mới tiến trình.' : invoiceView.loading ? 'Đang tải bối cảnh hóa đơn…' : invoiceView.error ? 'Chưa tải được hóa đơn trong bối cảnh. Hãy làm mới.' : null)
  const invoice = invoiceView.summary ?? undefined
  const scrollRef = useRef<HTMLDivElement>(null)
  const questions = messages.filter((m) => m.role === 'user')
  const hasAnalysisTurn = questions.some((q) => isAnalysisQuestion(q.text))
  const [analysisProposalFor, setAnalysisProposalFor] = useState<string | null>(null)
  const hasMessages = messages.length > 0
  const lastMessageStatus = messages.at(-1)?.status
  // Shown from the click until the server echoes the question, so a send is never silent.
  const pendingText = sending && sendingText && messages.findLast((m) => m.role === 'user')?.text !== sendingText ? sendingText : null
  const latestQuestionId = pendingText ? 'q-pending' : (() => { const q = messages.findLast((m) => m.role === 'user'); return q ? `q-${q.message_id}` : null })()
  const anchored = useRef(false)
  const seenQuestion = useRef(latestQuestionId)
  // Open a chat at its end; only this viewport moves, never the page.
  useEffect(() => {
    anchored.current = false
    seenQuestion.current = latestQuestionId
    const viewport = scrollRef.current
    if (viewport) viewport.scrollTop = viewport.scrollHeight
  }, [conversation?.conversation_id])
  // A new question goes to the top of the viewport with its answer below it; cards after the chat must not push it away.
  useEffect(() => {
    const viewport = scrollRef.current
    if (!viewport || !latestQuestionId) return
    if (seenQuestion.current !== latestQuestionId) { seenQuestion.current = latestQuestionId; anchored.current = true }
    if (anchored.current) scrollWithin(document.getElementById(latestQuestionId), 'start', viewport)
    else viewport.scrollTop = viewport.scrollHeight
  }, [latestQuestionId, messages.length, lastMessageStatus])

  useEffect(() => {
    const viewport = scrollRef.current
    const content = viewport?.firstElementChild
    if (!viewport || !content || typeof ResizeObserver === 'undefined') return
    let following = true
    const track = () => { following = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 8 }
    const observer = new ResizeObserver(() => { if (following && !anchored.current) viewport.scrollTop = viewport.scrollHeight })
    observer.observe(content)
    viewport.addEventListener('scroll', track, { passive: true })
    return () => { observer.disconnect(); viewport.removeEventListener('scroll', track) }
  }, [conversation?.conversation_id, hasMessages])

  return (
    <main className="@container flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="flex h-16 shrink-0 items-center gap-3 border-b border-line px-5">
        <BotAvatar id={bot} size={40} /><BusinessHelp concept="bot" description={display.role} />
        <div className="min-w-0">
          <h1 className="truncate text-[15px] leading-tight font-semibold">{display.name}</h1>
          <p className="truncate text-xs text-muted">{conversation?.title ?? (draftTitle || display.role)}</p>
        </div>
        {onArchive && conversation?.status === 'open' && <Button size="sm" className="shrink-0 whitespace-nowrap" onClick={onArchive} disabled={sending}>Lưu trữ</Button>}
        {invoice && <InvoiceChip invoice={invoice} />}
        <div className="ml-auto flex shrink-0 items-center gap-1.5">
          {onOpenToday && (
            <Button size="sm" variant="outline" className="shrink-0 whitespace-nowrap" onClick={onOpenToday}>
              Hôm nay
            </Button>
          )}
          <Button size="icon" aria-label={`Cuộc trò chuyện mới với ${display.name}`} title="Cuộc trò chuyện mới" onClick={() => onNew(bot)} className="size-9 shrink-0 text-muted">
            <SquarePen size={18} aria-hidden />
          </Button>
        </div>
      </header>

      {localNotice && <p role="status" className="px-6 py-2 text-sm">{displayText(localNotice)} · Chỉ hiển thị trên thiết bị này, chưa lưu vào hội thoại.</p>}
      {invoiceView.error && <div className="px-6 py-2"><ActionFeedback message={operationMessage(invoiceView.error, 'read')} /></div>}
      {error && <div className="px-6 py-2"><ActionFeedback message={error} /></div>}
      {/* While an answer is being written its own progress block says so; a second bar at the top only looks stuck. */}
      {inputBlocked && !(pending && !blocked) && <div role="status" className="px-6 py-2 text-sm">{displayText(inputBlocked)}</div>}
      {onRefresh && <Button size="sm" onClick={onRefresh}>Làm mới hội thoại</Button>}
      {messages.length === 0 ? (
        <div className="flex min-h-0 flex-1 flex-col items-center overflow-y-auto px-6 pb-[10vh]">
          <div className="my-auto w-full max-w-[680px] shrink-0">
            {orderCard}
            <div className="mb-6 flex flex-col items-center text-center">
              <BotAvatar id={bot} size={88} />
              <h2 className="mt-3 text-2xl font-semibold tracking-tight">Nhắn {display.name}</h2>
              <p className="text-sm text-muted">
                {bot === 'chief-accountant' ? 'Kế toán trưởng sẽ hỏi cả đội và trả lời kèm nguồn số liệu.' : `${display.role.trim().replace(/[.!?]+$/, '')}. Câu trả lời đi qua Kế toán trưởng và có nguồn số liệu.`}
              </p>
            </div>
            {invoice && <ContextCard invoice={invoice} bot={bot} />}
            {!invoice && bot === 'chief-accountant' && onOpenToday && (
              <TodayDigestCard
                onAskAssistant={(title, prompt) => {
                  if (onAskDigest) onAskDigest(title, prompt)
                  else if (onDraftChange) onDraftChange(prompt)
                  else void onSend(prompt)
                }}
                onOpenDetail={onOpenToday}
                onAction={onAction}
              />
            )}
            {pendingText && <PendingQuestion text={pendingText} />}
            <Composer draftText={draftText} onDraftChange={onDraftChange} bot={bot} sending={sending || !!inputBlocked} onSend={onSend} onUpload={onUpload} autoFocus />
            <div className="mt-4 grid gap-2 sm:grid-cols-2">
              {suggestionsFor(bot, invoice).map((s) => (
                <button key={s} disabled={sending || !!inputBlocked} onClick={() => onSend(s)} className="rounded-xl border border-line bg-surface px-4 py-3 text-left text-sm hover:bg-hover">
                  {s}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="relative min-h-0 flex-1">
            {questions.length > 1 && <QuestionNav questions={questions} scrollRef={scrollRef} />}
            <div ref={scrollRef} className="h-full overflow-y-auto">
              <ol className="mx-auto flex max-w-[76ch] flex-col gap-9 px-5 pt-8 pb-10 @min-[640px]:px-8">
                {orderCard && <li>{orderCard}</li>}
                {messages.map((m) => (
                  <li key={m.message_id} id={m.role === 'user' ? `q-${m.message_id}` : undefined} className="scroll-mt-6">{m.role === 'user' ? <UserMessage text={m.text} /> : <AssistantMessage message={m} suppressActions={m === messages.at(-1) && analysisProposalFor === questions.at(-1)?.message_id && isAnalysisQuestion(questions.at(-1)?.text ?? '')} bot={bot} onOpenSource={onOpenSource} onAction={onAction} onRetry={() => { const index = messages.indexOf(m); const question = messages.slice(0, index).findLast((p) => p.role === 'user'); if (question) void onSend(question.text) }} />}</li>
                ))}
                {pendingText && <li id="q-pending" className="scroll-mt-6"><PendingQuestion text={pendingText} /></li>}
                {conversation && hasAnalysisTurn && bot === 'chief-accountant' && !invoiceId && !conversation.context?.invoice_id && !orderId && ['owner', 'accountant'].includes(readSession()?.user.role ?? '') && (
                  <li><AnalysisFlow key={`${conversation.conversation_id}-${questions.at(-1)?.message_id}`} conversationId={conversation.conversation_id} onOpenInvoice={onOpenInvoice} onOpenDetail={onOpenAnalysis && ((batchId) => onOpenAnalysis(conversation.conversation_id, batchId))} onAction={onAction} onProposal={(available) => setAnalysisProposalFor(available ? questions.at(-1)?.message_id ?? null : null)} /></li>
                )}
                {invoice && (
                  <li>
                    <InvoiceCard invoiceId={invoice.invoice_id} bot={bot} compact={paneInvoiceId === invoice.invoice_id} onOpen={() => onOpenInvoice(invoice.invoice_id)} />
                  </li>
                )}
              </ol>
            </div>
          </div>
          <div className="mx-auto w-full max-w-[76ch] shrink-0 px-6 pb-5">
            <Composer draftText={draftText} onDraftChange={onDraftChange} bot={bot} sending={sending || !!inputBlocked} onSend={onSend} onUpload={onUpload} autoFocus />
          </div>
        </>
      )}
    </main>
  )
}

function isAnalysisQuestion(value: string): boolean {
  const text = value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
  return ['hom nay', 'sang nay', 'chieu nay', 'trong ngay', 'phan tich', 'bat dau', 'hoa don moi', 'co gi moi', 'today', 'analy'].some((term) => text.includes(term))
}

function suggestionsFor(bot: BotId, invoice?: InvoiceSummary): string[] {
  if (bot !== 'chief-accountant') return invoice ? ['Bot đã phát hiện gì trên hóa đơn này?'] : []
  const questions = ['Mặt hàng nào tăng giá?']
  if (readSession()?.user.role !== 'store_manager') questions.unshift('Tuần này cần chi những khoản nào?', 'Tháng này chi bao nhiêu cho từng nhà cung cấp?', 'Số dư có đủ trả các khoản đang chờ không?')
  if (invoice) questions.unshift('Vì sao hóa đơn này bị cảnh báo?')
  else questions.unshift('Hôm nay có gì?')
  return questions
}

// What this chat is about: the invoice plus the findings (and evidence) of the bot being asked.
function ContextCard({ invoice, bot }: { invoice: InvoiceSummary; bot: BotId }) {
  const findings = (useInvoiceView(invoice.invoice_id).invoice?.findings ?? []).filter((f) => (f.bot_id === 'system' || bot === 'chief-accountant' ? f.severity !== 'green' : f.bot_id === bot))
  return (
    <section aria-label="Bối cảnh câu hỏi" className="mb-3 rounded-2xl border border-line bg-surface px-4 py-3">
      <p className="text-xs text-muted">Đang hỏi về</p>
      <p className="text-sm font-medium">{invoice.vendor_name ?? 'Người bán chưa có trong danh bạ'} · {invoice.symbol} · {invoice.number} · <span className="tabular-nums">{vnd(invoice.total_vnd)}</span></p>
      {findings.map((f, index) => (
        <div key={f.finding_id ?? `${f.bot_id}:${index}`} className="mt-3 border-t border-line pt-3">
          <p className="flex items-center gap-2 text-[13px]">
            {f.bot_id === 'system' ? <span aria-hidden className="grid size-[22px] place-items-center rounded-full bg-ground text-[9px] font-semibold text-muted">HT</span> : <BotAvatar id={f.bot_id} size={22} animated={false} />}
            <span className="font-medium">{(f.bot_id === 'system' ? 'Kiểm tra tự động' : BOTS[f.bot_id]?.name ?? 'Trợ lý')}</span>
            <span className={f.severity === 'red' ? 'text-red' : f.severity === 'yellow' ? 'text-amber' : 'text-muted'}>{f.reason_codes.map(reasonLabel).join(' · ')}</span>
          </p>
          {f.evidence.length > 0 && <div className="mt-2"><EvidenceList items={f.evidence} /></div>}
        </div>
      ))}
    </section>
  )
}

// Left-gutter index of the user's questions; highlights the one in view and jumps on click.
function QuestionNav({ questions, scrollRef }: { questions: Message[]; scrollRef: RefObject<HTMLDivElement | null> }) {
  const [active, setActive] = useState(questions.at(-1)?.message_id)
  const ids = questions.map((q) => q.message_id).join()
  useEffect(() => {
    const root = scrollRef.current
    if (!root) return
    const onScroll = () => {
      const line = root.getBoundingClientRect().top + 120
      const atBottom = root.scrollTop + root.clientHeight >= root.scrollHeight - 4
      const passed = questions.filter((q) => (document.getElementById(`q-${q.message_id}`)?.getBoundingClientRect().top ?? Infinity) <= line)
      setActive((atBottom ? questions.at(-1) : (passed.at(-1) ?? questions[0]))?.message_id)
    }
    onScroll()
    root.addEventListener('scroll', onScroll, { passive: true })
    return () => root.removeEventListener('scroll', onScroll)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids, scrollRef])

  return (
    <nav aria-label="Các câu hỏi trong cuộc trò chuyện" className="absolute top-6 left-5 z-10 hidden w-[190px] @min-[1180px]:block">
      <p className="mb-2 pl-3 text-xs font-medium text-muted">Câu hỏi trong cuộc này</p>
      <ol className="border-l border-line">
        {questions.map((q) => (
          <li key={q.message_id}>
            <button
              onClick={() => scrollWithin(document.getElementById(`q-${q.message_id}`), 'start', scrollRef.current, 'smooth')}
              aria-current={active === q.message_id ? 'true' : undefined}
              className={cn(
                '-ml-px line-clamp-2 w-full border-l-2 py-1.5 pr-2 pl-3 text-left text-[13px] leading-snug transition-colors',
                active === q.message_id ? 'border-ink font-medium text-ink' : 'border-transparent text-muted hover:text-ink',
              )}
            >
              {q.text}
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

function InvoiceChip({ invoice }: { invoice: InvoiceSummary }) {
  const sev = invoice.severity ? SEVERITY_STYLE[invoice.severity] : null
  return (
    <span className="ml-2 hidden min-w-0 max-w-[50%] items-center gap-2 rounded-full border border-line bg-surface py-1 pr-3 pl-1 text-xs whitespace-nowrap @min-[640px]:inline-flex">
      {sev && <span className={cn('shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 font-semibold', sev.cls)}>{sev.label}</span>}
      <span className="min-w-0 truncate font-medium">{invoice.vendor_name ?? 'Người bán chưa có trong danh bạ'}</span>
      <span className="hidden shrink-0 text-muted @min-[960px]:inline">{invoice.symbol} · {invoice.number}</span>
      <span className="shrink-0 whitespace-nowrap font-medium tabular-nums">{vnd(invoice.total_vnd)}</span>
      {/* Colour is the risk verdict and stays; the status says what happened since. */}
      <span className="hidden shrink-0 text-muted @min-[1180px]:inline">· {STATUS_LABEL[invoice.status]}</span>
    </span>
  )
}

function PendingQuestion({ text }: { text: string }) {
  return (
    <div className="mb-4">
      <UserMessage text={text} />
      <p role="status" className="mt-2 text-right text-xs text-muted">Đang gửi câu hỏi…</p>
    </div>
  )
}

function UserMessage({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p className="[overflow-wrap:anywhere] max-w-[80%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-[16px] leading-[1.6] whitespace-pre-line text-on-accent">{text}</p>
    </div>
  )
}

function AssistantMessage({ message, bot, onOpenSource, onAction, onRetry, suppressActions = false }: { onOpenSource?: Props['onOpenSource']; suppressActions?: boolean; message: Message; bot: BotId; onAction: (a: ProposedAction) => void; onRetry: () => void }) {
  const display = useBotDisplay(bot)
  const invoices = useInvoiceSummaries()
  const businessNames = message.tables.flatMap((table) => table.rows.flatMap((row) => row.filter((cell, index): cell is string => typeof cell === 'string' && /^(?:ncc|tên ncc|nhà cung cấp|tên nhà cung cấp|mặt hàng|tên mặt hàng|sản phẩm|quán|tên quán|người nhận)$/i.test(table.columns[index] ?? ''))))
  const humanize = (text: string) => displayText(text, invoices, businessNames)
  const cited = message.citations.flatMap((c) => c.values)
  const pending = message.status === 'pending'
  // Reveal progressively only for an answer that arrived while this view was open, never for history.
  const [sawPending, setSawPending] = useState(pending)
  if (pending && !sawPending) setSawPending(true)
  const role = readSession()?.user.role
  const actions = suppressActions ? [] : message.proposed_actions.filter((a) => a.kind === 'open_invoice' || (a.kind === 'preview_bulk_approval' ? role === 'owner' : role === 'owner' || role === 'accountant'))
  const maskPattern = /“[^”\n]*”|\[\?\]/g
  const hiddenCount = message.unverified_values.length
    ? ([message.text, ...message.tables.flatMap((t) => [t.title ?? '', ...t.columns, ...t.rows.flat()])].join('\n').match(maskPattern) ?? []).filter((part) => part === '[?]').length
    : 0
  const answerText = (text: string) => humanize(hiddenCount ? text.replace(maskPattern, (part) => part === '[?]' ? 'chưa xác minh' : part) : text)
  const failed = message.status === 'failed'
  return (
    <article aria-live="polite" aria-atomic="false" className="flex gap-3 @min-[640px]:gap-4">
      <BotAvatar id={bot} size={40} className="-mt-1" mood={pending ? 'thinking' : 'idle'} />
      <div className="min-w-0 flex-1">
        <span className="text-sm font-semibold">{display.name}</span>
        {message.job_id && !failed && <ThinkingTimeline jobId={message.job_id} pending={pending} conversationId={message.conversation_id} />}
        {pending && <p className="mt-2 text-xs text-muted">Câu trả lời có thể mất nhiều thời gian. Nếu chưa có kết quả, dùng Làm mới hội thoại.</p>}
        {failed && <div role="alert"><p>Trả lời thất bại. Chưa trả lời được.</p><Button size="sm" onClick={onRetry}>Hỏi lại</Button></div>}
        {!pending && !failed && (
          <>
            <p className="mt-2 text-xs text-muted">Bản lưu {snapshotTime(message.created_at)} (theo thời điểm câu hỏi). Trạng thái mới nhất ở thẻ lô phân tích hoặc chi tiết hóa đơn.</p>
            <AnswerBody text={answerText(message.text)} citations={message.citations.map((c) => ({ ...c, values: c.values.map(humanize) }))} reveal={sawPending} onOpenSource={onOpenSource} />
            {hiddenCount > 0 && <p className="mt-2 text-sm text-amber">{hiddenCount} giá trị không truy được nguồn nên đã bị ẩn.</p>}
            {message.tables.map((t, idx) => (
              <DataTable key={`${t.title ?? 'table'}-${idx}`} table={t} humanize={answerText} showHidden={hiddenCount > 0} source={message.citations.find((c) => c.tool_call_id === t.tool_call_id)?.source} onOpenSource={onOpenSource} />
            ))}
            <MemoryReferences notes={message.memory_references} />
            {actions.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2">
                {actions.map((a, i) => (
                  <Button key={`${a.kind}-${a.target_ids.join()}-${i}`} variant={i === 0 ? 'primary' : 'outline'} size="sm" className="h-auto max-w-full py-2 whitespace-normal [overflow-wrap:anywhere]" onClick={() => onAction(a)}>
                    {humanize(a.label)}{actions.filter((other) => other.kind === a.kind).length > 1 && ` · ${a.target_ids.map(humanize).join(', ')}`}
                  </Button>
                ))}
              </div>
            )}
            <p className="mt-4 text-[11px] leading-relaxed text-muted/80">
              Trả lời do AI soạn.{cited.length > 0 && ' Số gạch chân đã được đối chiếu với dữ liệu gốc.'}
            </p>
          </>
        )}
      </div>
    </article>
  )
}

const isQuote = (cell: string | number) => typeof cell === 'string' && cell.startsWith('“')

function DataTable({ table, humanize, showHidden, source, onOpenSource }: { source?: import('../api/types').CitationSource; onOpenSource?: Props['onOpenSource']; table: Message['tables'][number]; humanize: (text: string) => string; showHidden: boolean }) {
  return (
    <figure className="mt-4 overflow-x-auto rounded-xl border border-line bg-surface">
      <figcaption className="border-b border-line px-4 py-2 text-xs font-medium text-muted">{humanize(table.title || 'Số liệu có nguồn')}</figcaption>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-muted">
            {table.columns.map((c) => (
              <th key={c} className="px-4 py-2 font-medium whitespace-nowrap">{humanize(c)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className="border-t border-line">
              {row.map((cell, c) => (
                <td key={c} className={cn('px-4 py-2 align-top whitespace-nowrap', c > 0 && 'tabular-nums', c === 0 && table.columns.length === 2 && 'w-[38%] text-[13px] text-muted', isQuote(cell) && 'italic')}>
                  {showHidden && cell === '[?]' ? humanize(cell) : source && (typeof cell === 'number' || typeof cell === 'string' && /^[-\d][\d.,/%đ\s-]*$/.test(cell)) ? <CitationValue text={String(cell)} source={source} onOpenSource={onOpenSource} /> : cell == null ? '—' : typeof cell !== 'string' ? cell : /^(?:ncc|nhà cung cấp|tên nhà cung cấp|mặt hàng|tên mặt hàng|sản phẩm|người nhận|lý do|email|tệp)$/i.test(table.columns[c]) || isQuote(cell) ? cell : /^nguồn$/i.test(table.columns[c]) ? sourceLabel(cell) : /^(?:trạng thái|kênh|loại hóa đơn|vai trò|bot|trợ lý)$/i.test(table.columns[c]) ? enumLabel(cell) : humanize(cell)}
                  {isQuote(cell) && <span className="mt-1 block text-[11.5px] font-medium text-red not-italic">Nguyên văn người bán viết. Hệ thống không làm theo.</span>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

// Live card for the invoice this chat is about: investigation, approval with step-up, payment progress, receipt.
function InvoiceCard({ invoiceId, bot, compact, onOpen }: { invoiceId: string; bot: BotId; compact: boolean; onOpen: () => void }) {
  const { invoice: inv, summary } = useInvoiceView(invoiceId)
  const invoices = useInvoiceSummaries()
  const storeManager = readSession()?.user.role === 'store_manager'
  if (!inv || !summary) return null
  const sev = inv.severity ? SEVERITY_STYLE[inv.severity] : null
  return (
    <article aria-label="Hóa đơn trong cuộc trò chuyện" className="flex gap-3 @min-[640px]:gap-4">
      <BotAvatar id={bot} size={40} className="-mt-1" mood={inv.status === 'investigating' ? 'thinking' : 'idle'} animated={inv.status === 'investigating'} />
      <section className="min-w-0 flex-1 rounded-2xl border border-line bg-surface">
        <header className="flex items-center gap-2 border-b border-line px-4 py-2.5">
          {sev && <span className={cn('shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold', sev.cls)}>{sev.label}</span>}
          <span className="min-w-0 truncate text-sm font-medium">{summary.vendor_name ?? inv.parsed.untrusted.seller_name}</span>
          <span className="shrink-0 text-xs text-muted">{inv.parsed.number} · {STATUS_LABEL[inv.status]}</span>
          <span className="ml-auto shrink-0 text-sm font-semibold tabular-nums">{vnd(inv.parsed.total_vnd)}</span>
          <Button size="icon" aria-label="Mở chi tiết hóa đơn" title="Mở chi tiết, bằng chứng, hóa đơn gốc" onClick={onOpen} className="size-8 shrink-0 text-muted">
            <PanelRightOpen size={16} aria-hidden />
          </Button>
        </header>
        {compact ? (
          <p className="px-4 py-2.5 text-[13px] text-muted">Đang mở ở khung bên phải: quyết định và bằng chứng ở đó.</p>
        ) : (
        <div className="px-4 py-3">
          {storeManager && inv.status !== 'escrow_held' && (inv.status === 'investigating' || inv.brief.length === 0) && <p role="status" className="text-[13px] text-muted">{STATUS_LABEL[inv.status]}</p>}
          {inv.status !== 'investigating' && inv.brief.length > 0 && <p className="mb-3 [overflow-wrap:anywhere] text-[13px] leading-relaxed text-muted">{displayText(inv.brief.slice(1, -1).join(' ') || inv.brief[0], [summary, ...invoices])}</p>}
          <DecisionArea invoiceId={invoiceId} />
        </div>
        )}
      </section>
    </article>
  )
}

function UploadMenu({ onUpload, onClose }: { onUpload: Props['onUpload']; onClose: () => void }) {
  const [error, setError] = useState<string | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const pick = async (f: File | Blob, name: string) => {
    const err = await onUpload(f, name)
    if (err) setError(err)
    else onClose()
  }
  return (
    <div role="dialog" aria-label="Tải hóa đơn" className="absolute bottom-full left-0 z-20 mb-2 w-[340px] rounded-2xl border border-line bg-surface p-2 shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]">
      <input
        ref={file}
        type="file"
        accept=".xml,.pdf,.png,.jpg,.jpeg,.webp,.gif,application/xml,text/xml,application/pdf,image/*"
        className="sr-only"
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) void pick(f, f.name)
        }}
      />
      <button onClick={() => file.current?.click()} className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-sm hover:bg-hover">
        <Upload size={16} aria-hidden className="text-muted" /> Chọn file hóa đơn XML, PDF hoặc ảnh từ máy
      </button>
      <p className="px-2.5 pt-2 pb-1 text-xs text-muted">Hộp thư mẫu của môi trường thử</p>
      {SAMPLE_FILES.map((f) => (
        <button key={f.name} onClick={() => pick(new Blob([f.xml], { type: 'application/xml' }), f.name)} className="flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left hover:bg-hover">
          <FileCode2 size={16} aria-hidden className="mt-0.5 shrink-0 text-muted" />
          <span className="min-w-0"><span className="block truncate text-sm">{f.name}</span><span className="block text-xs text-muted">{f.label}</span></span>
        </button>
      ))}
      {error && <p role="alert" className="px-2.5 pt-1 pb-1 text-[13px] text-red">{error}</p>}
    </div>
  )
}

function Composer({ draftText, onDraftChange, bot, sending, onSend, onUpload, autoFocus }: { draftText?: string; onDraftChange?: (text: string) => void; bot: BotId; sending: boolean; onSend: (text: string) => void | Promise<boolean>; onUpload: Props['onUpload']; autoFocus?: boolean }) {
  const display = useBotDisplay(bot)
  const [localText, setLocalText] = useState('')
  const text = draftText ?? localText
  const setText = onDraftChange ?? setLocalText
  const busy = useRef(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const refocus = useRef(autoFocus)
  useEffect(() => { if (!sending && refocus.current) { input.current?.focus({ preventScroll: true }); refocus.current = false } }, [sending])
  const [uploading, setUploading] = useState(false)
  const role = readSession()?.user.role
  const canUpload = role === 'owner' || role === 'accountant'
  const canSend = text.trim().length > 0 && !sending

  const submit = async (e?: FormEvent) => {
    e?.preventDefault()
    if (!canSend || busy.current) return
    busy.current = true
    refocus.current = true
    try { if (await onSend(text) !== false) setText('') } finally { busy.current = false; input.current?.focus({ preventScroll: true }) }
  }
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
  }

  return (
    <form onSubmit={submit} className="relative rounded-2xl border border-line bg-surface p-2 shadow-[0_2px_12px_-6px_rgba(22,23,26,0.12)] focus-within:border-ink/30">
      {canUpload && uploading && <UploadMenu onUpload={onUpload} onClose={() => setUploading(false)} />}
      <label htmlFor="composer" className="sr-only">Nhắn {display.name}</label>
      <textarea
        ref={input}
        id="composer"
        disabled={sending}
        rows={1}
        maxLength={2000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={`Nhắn ${display.name}…`}
        className="field-sizing-content max-h-48 min-h-11 w-full resize-none bg-transparent px-2.5 py-2 text-[15px] outline-none placeholder:text-muted"
      />
      <div className="flex items-center gap-1">
        {canUpload && <Button type="button" size="icon" aria-label="Tải hóa đơn XML, PDF hoặc ảnh" disabled={sending} aria-expanded={uploading} onClick={() => setUploading((u) => !u)} className={cn('size-9 text-muted', uploading && 'bg-hover text-ink')}>
          <Paperclip size={18} aria-hidden />
        </Button>}
        <span className="text-xs text-muted">{text.length}/2000 ký tự</span>
        <span className="ml-1 text-xs text-muted">Chỉ đọc: trợ lý không duyệt hay chi tiền</span>
        <Button type="submit" variant="primary" size="icon" aria-label="Gửi" disabled={!canSend} className="ml-auto size-9 rounded-full">
          <ArrowUp size={18} aria-hidden />
        </Button>
      </div>
    </form>
  )
}
