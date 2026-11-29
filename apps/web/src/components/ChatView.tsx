import { useApprovalQueue } from '../api/operation-queries'
import { ArrowUp, FileCode2, Paperclip, PanelRightOpen, SquarePen, Upload } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from 'react'
import type { BotId, ConversationDetail, InvoiceSummary, Message, ProposedAction } from '../api/types'
import { BOTS } from '../bots'
import { readSession } from '../lib/session'
import { humanizeCodes, reasonLabel } from '../labels'
import { splitCitations } from '../lib/citations'
import { cn } from '../lib/cn'
import { vnd } from '../lib/format'
import { STATUS_LABEL } from '../labels'
import * as core from '../sandbox/core'
import { SAMPLE_FILES } from '../demo/samples'
import { BotAvatar } from './BotAvatar'
import { DecisionArea } from './Decision'
import { EvidenceList } from './Evidence'
import { ThinkingTimeline } from './ThinkingTimeline'
import { Button } from './ui/button'
import { useInvoiceView } from '../api/queries'

const SEVERITY_STYLE = {
  green: { label: 'Xanh', cls: 'bg-green-soft text-green' },
  yellow: { label: 'Vàng', cls: 'bg-amber-soft text-amber' },
  red: { label: 'Đỏ', cls: 'bg-red-soft text-red' },
}

type Props = {
  conversation: ConversationDetail | null
  bot: BotId
  invoiceId?: string
  draftTitle?: string
  sending: boolean
  onSend: (text: string) => void
  onNew: (bot: BotId) => void
  onAction: (action: ProposedAction) => void
  onUpload: (file: File | Blob, name: string) => Promise<string | null>
  onOpenInvoice: (invoiceId: string) => void
  paneInvoiceId?: string | null
}

export function ChatView({ conversation, bot, invoiceId, draftTitle, sending, onSend, onNew, onAction, onUpload, onOpenInvoice, paneInvoiceId }: Props) {
  const messages = conversation?.messages ?? []
  const invoice = useInvoiceView(conversation?.context?.invoice_id ?? invoiceId).summary ?? undefined
  const endRef = useRef<HTMLDivElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const questions = messages.filter((m) => m.role === 'user')
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [messages.length, messages.at(-1)?.status])

  return (
    <main className="@container flex min-w-0 flex-1 flex-col">
      <header className="flex h-16 shrink-0 items-center gap-3 border-b border-line px-5">
        <BotAvatar id={bot} size={40} />
        <div className="min-w-0">
          <h1 className="truncate text-[15px] leading-tight font-semibold">{BOTS[bot].name}</h1>
          <p className="truncate text-xs text-muted">{conversation?.title ?? (draftTitle || BOTS[bot].role)}</p>
        </div>
        {invoice && <InvoiceChip invoice={invoice} />}
        <Button size="icon" aria-label={`Cuộc trò chuyện mới với ${BOTS[bot].name}`} title="Cuộc trò chuyện mới" onClick={() => onNew(bot)} className="ml-auto size-9 shrink-0 text-muted">
          <SquarePen size={18} aria-hidden />
        </Button>
      </header>

      {messages.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center px-6 pb-[10vh]">
          <div className="w-full max-w-[680px]">
            <div className="mb-6 flex flex-col items-center text-center">
              <BotAvatar id={bot} size={88} />
              <h2 className="mt-3 text-2xl font-semibold tracking-tight">Nhắn {BOTS[bot].name}</h2>
              <p className="text-sm text-muted">
                {bot === 'chief-accountant' ? 'Kế toán trưởng sẽ hỏi cả đội và trả lời kèm nguồn số liệu.' : `${BOTS[bot].role}. Câu trả lời đi qua Kế toán trưởng và có nguồn số liệu.`}
              </p>
            </div>
            {invoice && <ContextCard invoice={invoice} bot={bot} />}
            <Composer bot={bot} sending={sending} onSend={onSend} onUpload={onUpload} autoFocus />
            <div className="mt-4 grid gap-2 sm:grid-cols-2">
              {suggestionsFor(bot, invoice).map((s) => (
                <button key={s} onClick={() => onSend(s)} className="rounded-xl border border-line bg-surface px-4 py-3 text-left text-sm hover:bg-hover">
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
              <ol className="mx-auto flex max-w-[760px] flex-col gap-7 px-6 pt-6 pb-10">
                {messages.map((m) => (
                  <li key={m.message_id} id={m.role === 'user' ? `q-${m.message_id}` : undefined} className="scroll-mt-6">{m.role === 'user' ? <UserMessage message={m} /> : <AssistantMessage message={m} bot={bot} onAction={onAction} />}</li>
                ))}
                {invoice && (
                  <li>
                    <InvoiceCard invoiceId={invoice.invoice_id} bot={bot} compact={paneInvoiceId === invoice.invoice_id} onOpen={() => onOpenInvoice(invoice.invoice_id)} />
                  </li>
                )}
              </ol>
              <div ref={endRef} />
            </div>
          </div>
          <div className="mx-auto w-full max-w-[760px] px-6 pb-5">
            <Composer bot={bot} sending={sending} onSend={onSend} onUpload={onUpload} />
          </div>
        </>
      )}
    </main>
  )
}

function suggestionsFor(bot: BotId, invoice?: InvoiceSummary): string[] {
  if (!invoice) return BOTS[bot].suggestions
  if (bot === 'chief-accountant') return [`Vì sao hóa đơn ${invoice.number} có màu này?`, 'Có nên duyệt hóa đơn này không?']
  return ['Bằng chứng cụ thể là gì?', 'Cần làm gì để gỡ vấn đề này?']
}

// What this chat is about: the invoice plus the findings (and evidence) of the bot being asked.
function ContextCard({ invoice, bot }: { invoice: InvoiceSummary; bot: BotId }) {
  const findings = (useInvoiceView(invoice.invoice_id).invoice?.findings ?? []).filter((f) => (f.bot_id === 'system' || bot === 'chief-accountant' ? f.severity !== 'green' : f.bot_id === bot))
  return (
    <section aria-label="Bối cảnh câu hỏi" className="mb-3 rounded-2xl border border-line bg-surface px-4 py-3">
      <p className="text-xs text-muted">Đang hỏi về</p>
      <p className="text-sm font-medium">{invoice.vendor_name ?? 'Người bán chưa có trong danh bạ'} · {invoice.symbol} · {invoice.number} · <span className="tabular-nums">{vnd(invoice.total_vnd)}</span></p>
      {findings.map((f) => (
        <div key={f.bot_id} className="mt-3 border-t border-line pt-3">
          <p className="flex items-center gap-2 text-[13px]">
            {f.bot_id === 'system' ? <span aria-hidden className="grid size-[22px] place-items-center rounded-full bg-ground text-[9px] font-semibold text-muted">HT</span> : <BotAvatar id={f.bot_id} size={22} animated={false} />}
            <span className="font-medium">{core.botName(f.bot_id)}</span>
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
              onClick={() => document.getElementById(`q-${q.message_id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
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
    <span className="ml-2 hidden min-w-0 items-center gap-2 rounded-full border border-line bg-surface py-1 pr-3 pl-1 overflow-hidden text-xs whitespace-nowrap lg:inline-flex">
      {sev && <span className={cn('rounded-full px-2 py-0.5 font-semibold', sev.cls)}>{sev.label}</span>}
      <span className="font-medium">{invoice.vendor_name ?? 'Người bán chưa có trong danh bạ'}</span>
      <span className="text-muted">{invoice.symbol} · {invoice.number}</span>
      <span className="font-medium tabular-nums">{vnd(invoice.total_vnd)}</span>
      {/* Colour is the risk verdict and stays; the status says what happened since. */}
      <span className="text-muted">· {STATUS_LABEL[invoice.status]}</span>
    </span>
  )
}

function UserMessage({ message }: { message: Message }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[80%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-[15px] leading-relaxed whitespace-pre-line text-on-accent">{message.text}</p>
    </div>
  )
}

function AssistantMessage({ message, bot, onAction }: { message: Message; bot: BotId; onAction: (a: ProposedAction) => void }) {
  const cited = message.citations.flatMap((c) => c.values)
  const pending = message.status === 'pending'
  const queue = useApprovalQueue(true)
  const canBulk = readSession()?.user.role === 'owner' && !queue.error && !queue.isFetching && queue.data?.groups.some((g) => g.bulk_approvable_count > 0)
  const actions = message.proposed_actions.filter((a) => a.kind !== 'preview_bulk_approval' || canBulk)
  return (
    <article className="flex gap-3">
      <BotAvatar id={bot} size={40} className="-mt-1" mood={pending ? 'thinking' : 'idle'} />
      <div className="min-w-0 flex-1">
        <span className="text-sm font-semibold">{BOTS[bot].name}</span>
        {message.job_id && <ThinkingTimeline jobId={message.job_id} pending={pending} />}
        {!pending && (
          <>
            <div className="mt-2 text-[15px] leading-relaxed whitespace-pre-line">
              {splitCitations(humanizeCodes(message.text), cited).map((seg, i) =>
                seg.cited ? (
                  <mark key={i} title="Con số này có nguồn từ dữ liệu gốc" className="rounded-sm bg-transparent font-medium text-ink underline decoration-[#5b2fc2]/50 decoration-dotted decoration-2 underline-offset-4">
                    {seg.text}
                  </mark>
                ) : (
                  <span key={i}>{seg.text}</span>
                ),
              )}
            </div>
            {message.tables.map((t) => (
              <DataTable key={t.title} table={t} />
            ))}
            {actions.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-2">
                {actions.map((a, i) => (
                  <Button key={a.kind} variant={i === 0 ? 'primary' : 'outline'} size="sm" onClick={() => onAction(a)}>
                    {a.label}
                  </Button>
                ))}
              </div>
            )}
            <p className="mt-3 text-xs text-muted">
              Trả lời do AI soạn.{cited.length > 0 && ' Số gạch chân đã được đối chiếu với dữ liệu gốc.'}
            </p>
          </>
        )}
      </div>
    </article>
  )
}

const isQuote = (cell: string | number) => typeof cell === 'string' && cell.startsWith('“')

function DataTable({ table }: { table: Message['tables'][number] }) {
  return (
    <figure className="mt-4 overflow-x-auto rounded-xl border border-line bg-surface">
      <figcaption className="border-b border-line px-4 py-2 text-xs font-medium text-muted">{table.title}</figcaption>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-muted">
            {table.columns.map((c) => (
              <th key={c} className="px-4 py-2 font-medium">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className="border-t border-line">
              {row.map((cell, c) => (
                <td key={c} className={cn('px-4 py-2 align-top', c > 0 && 'tabular-nums', c === 0 && table.columns.length === 2 && 'w-[38%] text-[13px] text-muted', isQuote(cell) && 'italic')}>
                  {cell}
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
  const storeManager = readSession()?.user.role === 'store_manager'
  if (!inv || !summary) return null
  const sev = inv.severity ? SEVERITY_STYLE[inv.severity] : null
  return (
    <article aria-label="Hóa đơn trong cuộc trò chuyện" className="flex gap-3">
      <BotAvatar id={bot} size={40} className="-mt-1" mood={inv.status === 'investigating' ? 'thinking' : 'idle'} animated={inv.status === 'investigating'} />
      <section className="min-w-0 flex-1 rounded-2xl border border-line bg-surface">
        <header className="flex items-center gap-2 border-b border-line px-4 py-2.5">
          {sev && <span className={cn('rounded-full px-2 py-0.5 text-xs font-semibold', sev.cls)}>{sev.label}</span>}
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
          {inv.status !== 'investigating' && inv.brief.length > 0 && <p className="mb-3 text-[13px] leading-relaxed text-muted">{inv.brief.slice(1, -1).join(' ') || inv.brief[0]}</p>}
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
        accept=".xml,application/xml,text/xml"
        className="sr-only"
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) void pick(f, f.name)
        }}
      />
      <button onClick={() => file.current?.click()} className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-sm hover:bg-hover">
        <Upload size={16} aria-hidden className="text-muted" /> Chọn file hóa đơn điện tử (.xml) từ máy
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

function Composer({ bot, sending, onSend, onUpload, autoFocus }: { bot: BotId; sending: boolean; onSend: (text: string) => void; onUpload: Props['onUpload']; autoFocus?: boolean }) {
  const [text, setText] = useState('')
  const [uploading, setUploading] = useState(false)
  const role = readSession()?.user.role
  const canUpload = role === 'owner' || role === 'accountant'
  const canSend = text.trim().length > 0 && !sending

  const submit = (e?: FormEvent) => {
    e?.preventDefault()
    if (!canSend) return
    onSend(text)
    setText('')
  }
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
  }

  return (
    <form onSubmit={submit} className="relative rounded-2xl border border-line bg-surface p-2 shadow-[0_2px_12px_-6px_rgba(22,23,26,0.12)] focus-within:border-ink/30">
      {canUpload && uploading && <UploadMenu onUpload={onUpload} onClose={() => setUploading(false)} />}
      <label htmlFor="composer" className="sr-only">Nhắn {BOTS[bot].name}</label>
      <textarea
        id="composer"
        autoFocus={autoFocus}
        rows={1}
        maxLength={2000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={`Nhắn ${BOTS[bot].name}…`}
        className="field-sizing-content max-h-48 min-h-11 w-full resize-none bg-transparent px-2.5 py-2 text-[15px] outline-none placeholder:text-muted"
      />
      <div className="flex items-center gap-1">
        {canUpload && <Button type="button" size="icon" aria-label="Tải hóa đơn XML" aria-expanded={uploading} onClick={() => setUploading((u) => !u)} className={cn('size-9 text-muted', uploading && 'bg-hover text-ink')}>
          <Paperclip size={18} aria-hidden />
        </Button>}
        <span className="ml-1 text-xs text-muted">Chỉ đọc: trợ lý không duyệt hay chi tiền</span>
        <Button type="submit" variant="primary" size="icon" aria-label="Gửi" disabled={!canSend} className="ml-auto size-9 rounded-full">
          <ArrowUp size={18} aria-hidden />
        </Button>
      </div>
    </form>
  )
}
