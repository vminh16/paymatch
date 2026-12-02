import { acceptsQuestions, useBots } from '../api/bots'
import { motion } from 'motion/react'
import { http } from '../api/http'
import type { CashFlow, Budget, PriceTrends } from '../api/money'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { Suspension } from '../api/operations'
import { listInvoices } from '../api/invoices'
import { listStores } from '../api/invoices'
import { canReadMoney, recordExpense, useMoney, useBusinessClock, type BusinessClock, vietnamDate, type Statistics, type History, type Payment, type MoneyInvoice, type Daily, type Expenses, type ExpenseInput } from '../api/money'
import { operationMessage, uncertainWrite } from '../api/operation-errors'
import { ApiError } from '../api/http'
import { readSession } from '../lib/session'
import type { ChatTarget } from '../lib/threads'
import { downloadCsv } from '../lib/csv'
import { vnd } from '../lib/format'
import { Section, Stat, type Pane } from './RightPane'
import { Button } from './ui/button'

type MoneyProps = { onPane: (p: Pane) => void; onChat?: (t: ChatTarget) => void }
type PeriodProps = MoneyProps & { period?: { from: string; to: string } }
function BusinessDay({ children }: { children: (clock: BusinessClock) => ReactNode }) {
  const clock = useBusinessClock(canReadMoney())
  return <MoneyRead query={clock}>{clock.data && children(clock.data)}</MoneyRead>
}
export function StatsView(props: PeriodProps) { return <BusinessDay>{(clock) => <StatsContent {...props} clock={clock} />}</BusinessDay> }
export function HistoryView(props: PeriodProps) { return <BusinessDay>{(clock) => <HistoryContent {...props} clock={clock} />}</BusinessDay> }
export function SummaryView(props: MoneyProps) { return <BusinessDay>{(clock) => <SummaryContent {...props} clock={clock} />}</BusinessDay> }
export function ExpensesView() { return <BusinessDay>{(clock) => <ExpensesContent clock={clock} />}</BusinessDay> }
function rangeError(from: string, to: string, limit: number) {
  const days = (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1
  return !Number.isFinite(days) || days < 1 ? 'Khoảng ngày không hợp lệ.' : days > limit ? `Chỉ được xem tối đa ${limit} ngày mỗi lần.` : null
}
type QueryState = { data: unknown; isFetching: boolean; error: unknown; refetch: () => unknown }
function MoneyRead({ query, children }: { query: QueryState; children: ReactNode }) {
  if (!canReadMoney()) return <p className="p-5 text-sm">Bạn không có quyền xem dữ liệu tiền.</p>
  const error = !!query.error && <div className="space-y-2"><p role="alert">Không tải được dữ liệu. {query.data !== undefined && 'Dữ liệu đang hiển thị có thể đã cũ. '}{operationMessage(query.error, 'read')}</p><Button variant="outline" onClick={() => query.refetch()}>Tải lại dữ liệu</Button></div>
  if (query.data === undefined) return error ? <div className="p-5">{error}</div> : <p role="status" className="p-5">Đang tải dữ liệu…</p>
  return <>
    <div className="min-h-5 px-5 text-xs text-muted">
      {query.isFetching && <p role="status">Đang cập nhật dữ liệu…</p>}
      {error}
    </div>
    {children}
  </>
}
const rowClass = 'min-w-0 space-y-1 border-b border-line py-3 text-sm [overflow-wrap:anywhere]'
const paymentDate = (payment: Payment) => vietnamDate(payment.source === 'prior_payable' ? payment.paid_on : payment.settled_at)
export function WalletView() {
  const q = useMoney<{ balance_vnd: number; as_of: string }>('/m/wallet')
  return <MoneyRead query={q}>{q.data && <div className="p-5"><Stat label="Số dư ví MoMo Doanh Nghiệp" value={vnd(q.data.balance_vnd)} hint={`Cập nhật ${vietnamDate(q.data.as_of)}`} /><Button variant="outline" className="mt-2" onClick={() => q.refetch()}>Cập nhật số dư</Button></div>}</MoneyRead>
}
function PaymentList({ payments, onPane, onChat, title = 'Chứng từ thanh toán', grouped = false }: { grouped?: boolean; payments: Payment[]; onPane: (p: Pane) => void; onChat?: (t: ChatTarget) => void; title?: string }) {
  if (grouped) return <Section title={title}>{payments.length === 0 ? <p>Chưa có khoản đã trả trong kỳ này.</p> : [...new Set(payments.map((p) => p.paid_on))].sort().reverse().map((day) => <PaymentList key={day} title={vietnamDate(day)} payments={payments.filter((p) => p.paid_on === day)} onPane={onPane} onChat={onChat} />)}</Section>
  return <Section title={title}>{payments.length === 0 ? <p>Chưa có khoản đã trả trong kỳ này.</p> : <ul>{payments.map((p, i) => <li className={rowClass} key={`${p.invoice_id}-${i}`}>
    <p className="font-medium">{p.vendor_name} · <span className="inline-block whitespace-nowrap tabular-nums">{vnd(p.amount_vnd)}</span></p>
    <p>Hóa đơn {p.number || 'chưa có số'} · {paymentDate(p)}</p><p>{p.source_label}</p>
    {p.source === 'gate' ? <Button variant="outline" size="sm" onClick={() => onPane({ kind: 'invoice', invoiceId: p.invoice_id })}>Xem hóa đơn</Button> : <div><p className="text-xs text-muted">Chứng từ công nợ trước PayMatch; chưa có trang chi tiết.</p>{onChat && <Button variant="outline" size="sm" onClick={() => onChat({ botId: 'chief-accountant', fresh: true, title: 'Tra cứu khoản đã trả', preparedText: `Tra cứu khoản công nợ đã trả trước PayMatch cho ${p.vendor_name}, hóa đơn ${p.number || 'chưa có số'}, ${vnd(p.amount_vnd)}, ngày ${vietnamDate(p.paid_on)}. Cho biết nguồn và chứng từ liên quan.` })}>Nhờ trợ lý tra cứu</Button>}</div>}
  </li>)}</ul>}</Section>
}
function InvoiceEvidence({ title, invoices, onPane }: { title: string; invoices: MoneyInvoice[]; onPane: (p: Pane) => void }) {
  return <Section title={title}>{invoices.length === 0 ? <p>Không có hóa đơn trong nhóm này.</p> : <ul>{invoices.map((i) => <li key={i.invoice_id} className={rowClass}><p>{i.vendor_name} · Hóa đơn {i.number}</p><p><span className="inline-block whitespace-nowrap tabular-nums">{vnd(i.amount_vnd)}</span> · nhận {vietnamDate(i.received_on)} · hạn trả {i.due_on ? vietnamDate(i.due_on) : 'chưa có'}</p><Button variant="outline" size="sm" onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>Xem hóa đơn</Button></li>)}</ul>}</Section>
}
function exportPayments(data: History, from: string, to: string) {
  downloadCsv(`lich-su-chi-${from}-${to}.csv`, [['Ngày trả', 'Nhà cung cấp', 'Số hóa đơn', 'Nguồn', 'Số tiền (đ)', 'Kênh', 'Mã giao dịch', 'Nội dung chuyển khoản'], ...data.payments.map((p) => [paymentDate(p), p.vendor_name, p.number || 'Chưa có số', p.source_label, p.amount_vnd, p.channel ? ({bank_transfer:'Chuyển khoản',virtual_card:'Thẻ ảo',escrow:'Cọc tạm giữ'}[p.channel] ?? '') : '', p.rail_txn_id ?? '', p.transfer_memo ?? ''])])
}
function PeriodInputs({ from, to, setFrom, setTo }: { from: string; to: string; setFrom: (v: string) => void; setTo: (v: string) => void }) {
  return <div className="grid min-w-0 grid-cols-2 gap-2 p-5"><label className="min-w-0 text-sm">Từ ngày<input className="block w-full min-w-0 rounded-lg border border-line p-2" type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} /></label><label className="min-w-0 text-sm">Đến ngày<input className="block w-full min-w-0 rounded-lg border border-line p-2" type="date" value={to} min={from} onChange={(e) => e.target.value && setTo(e.target.value)} /></label></div>
}
function StatsContent({ onPane, onChat, clock, period }: PeriodProps & { clock: BusinessClock }) {
  const [from, setFrom] = useState(() => period?.from ?? `${clock.today.slice(0, 8)}01`)
  const [to, setTo] = useState(() => period?.to ?? clock.today)
  const invalid = rangeError(from, to, clock.money_max_range_days)
  const q = useMoney<Statistics>(`/m/statistics?from=${from}&to=${to}`, !invalid)
  if (!canReadMoney()) return null
  const d = q.data
  return <><PeriodInputs {...{ from, to, setFrom, setTo }} />{invalid ? <p role="alert" className="p-5">{invalid}</p> : <MoneyRead query={q}>{d && <>
    <div className="grid grid-cols-1 gap-2 px-5"><MonthlyExpenseTile month={to.slice(0, 7)} /><Stat label="Đã chi" value={vnd(d.total_vnd)} hint="Theo ngày trả tiền" /><Stat label="Qua PayMatch" value={vnd(d.gate_total_vnd)} /><Stat label="Công nợ đã trả trước PayMatch" value={vnd(d.prior_payables_total_vnd)} /><Stat label="Chờ duyệt" value={vnd(d.pending.total_vnd)} hint={`${d.pending.count} hóa đơn nhận trong kỳ${d.pending.total_vnd === null ? ' · Chưa đủ số tiền' : ''}`} /><Stat label="Bị chặn" value={vnd(d.blocked.total_vnd)} hint={`${d.blocked.count} hóa đơn nhận trong kỳ${d.blocked.total_vnd === null ? ' · Chưa đủ số tiền' : ''}`} /></div>
    <p className="p-5 text-sm">{d.scope_note}</p>
    <Section title="Chi theo ngày"><PaidDayChart days={d.by_day} /></Section>
    <Section title="Chi theo nhà cung cấp">{d.by_vendor.length === 0 ? <p>Chưa có khoản đã trả trong kỳ này.</p> : d.by_vendor.map((v, index) => <div key={index} className={rowClass}><p>{v.vendor_name} · <span className="inline-block whitespace-nowrap">{vnd(v.amount_vnd)}</span> · <span>{v.share_pct.toLocaleString('vi-VN', { maximumFractionDigits: 2 })}%</span></p><p className="text-xs text-muted">{v.invoice_count} chứng từ thanh toán trong kỳ; đối chiếu danh sách bên dưới.</p><motion.div className="h-2 rounded bg-accent" initial={{ width: 0 }} animate={{ width: `${v.share_pct}%` }} /></div>)}</Section>
    <Section title="Chặn lại trước khi chi"><Stat label="Đã từ chối" value={vnd(d.rejected.total_vnd)} hint={`${d.rejected.count} hóa đơn nhận trong kỳ`} /><p className="text-sm">Khoản bị chặn và đã từ chối được giữ riêng; đây là số tiền chứng từ, không phải tiền tiết kiệm.</p></Section>
    <HeldEscrows onPane={onPane} /><RisingPrices onChat={onChat} />
    <div className="space-y-2 px-5"><Button variant="outline" className="w-full" onClick={() => onChat?.({ botId: 'chief-accountant', fresh: true, title: 'Nhận xét chi tiêu', preparedText: `Nhận xét chi tiêu từ ${vietnamDate(from)} đến ${vietnamDate(to)}. Phân biệt khoản đã trả qua PayMatch, công nợ đã trả trước PayMatch, chờ duyệt và bị chặn; dẫn chứng từng số liệu.` })}>Nhờ trợ lý nhận xét</Button><Button variant="outline" className="w-full" onClick={() => exportPayments(d, from, to)}>Tải sổ chi kỳ này (CSV)</Button><Button variant="outline" className="w-full" onClick={() => onPane({ kind: 'history' })}>Xem lịch sử chi tiền</Button></div>
    <PaymentList payments={d.payments} onPane={onPane} onChat={onChat} /><InvoiceEvidence title="Hóa đơn chờ duyệt" invoices={d.pending_invoices} onPane={onPane} /><InvoiceEvidence title="Hóa đơn bị chặn" invoices={d.blocked_invoices} onPane={onPane} /><InvoiceEvidence title="Hóa đơn đã từ chối" invoices={d.rejected_invoices} onPane={onPane} />
  </>}</MoneyRead>}</>
}
function MonthlyExpenseTile({ month }: { month: string }) {
  const q = useMoney<Expenses>(`/m/expense-records?month=${month}`)
  return <MoneyRead query={q}>{q.data && <Stat label="Chi ngoài hóa đơn" value={vnd(q.data.month_total_vnd)} hint={`Bảng kê tháng ${month.slice(5)}/${month.slice(0, 4)} · chỉ ghi sổ, tách khỏi tiền đã chi`} />}</MoneyRead>
}
function HistoryContent({ onPane, onChat, clock, period }: PeriodProps & { clock: BusinessClock }) {
  const [from, setFrom] = useState(() => period?.from ?? `${clock.today.slice(0, 8)}01`)
  const [to, setTo] = useState(() => period?.to ?? clock.today)
  const invalid = rangeError(from, to, clock.money_max_range_days)
  const q = useMoney<History>(`/m/payments?from=${from}&to=${to}`, !invalid)
  if (!canReadMoney()) return null
  return <><WalletView /><PeriodInputs {...{ from, to, setFrom, setTo }} />{invalid ? <p role="alert" className="p-5">{invalid}</p> : <MoneyRead query={q}>{q.data && <><div className="px-5"><Stat label="Đã chi trong kỳ" value={vnd(q.data.total_vnd)} hint={q.data.scope_note} /></div><PaymentList grouped payments={q.data.payments} onPane={onPane} onChat={onChat} /><div className="p-5"><Button variant="outline" onClick={() => exportPayments(q.data!, from, to)}>Tải sổ chi kỳ này (CSV)</Button></div></>}</MoneyRead>}</>
}
function SummaryContent({ onPane, onChat, clock }: MoneyProps & { clock: BusinessClock }) {
  const [date, setDate] = useState(clock.today)
  const q = useMoney<Daily>(`/m/summaries/daily?date=${date}`)
  if (!canReadMoney()) return null
  const d = q.data
  return <><label className="block p-5">Ngày tóm tắt<input className="ml-2 max-w-full rounded border border-line" type="date" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} /></label><MoneyRead query={q}>{d && <>
    <div className="grid grid-cols-1 gap-2 px-5">{[['Tự chi đã trả', d.auto_paid], ['Duyệt hàng loạt', d.bulk_approved], ['Duyệt từng hóa đơn', d.single_approved], ['Chờ duyệt hiện tại', d.pending]].map(([label, value]) => { const c = value as Daily['pending']; return <Stat key={String(label)} label={String(label)} value={vnd(c.total_vnd)} hint={`${c.count} khoản`} /> })}<Stat label="Bị chặn hiện tại" value={`${d.blocked_count} hóa đơn`} /></div>
    <p className="p-5 text-sm">Tự chi là tiền đã thực trả trong ngày theo ủy quyền. Duyệt từng hóa đơn và hàng loạt tính các lượt duyệt trong ngày còn hiệu lực hoặc đã dùng; không gồm lượt đã thu hồi hay thay thế. Khoản đã duyệt chưa đồng nghĩa với đã trả tiền. Hàng chờ và khoản bị chặn phản ánh trạng thái hiện tại.</p>
    <SummaryControls onPane={onPane} /><PaymentList title="Chứng từ tự chi đã trả trong ngày" payments={d.auto_paid_payments} onPane={onPane} onChat={onChat} /><Section title="Chứng từ duyệt">{d.approved_invoices?.length ? <ul>{d.approved_invoices.map((i, index) => <li className={rowClass} key={`${i.invoice_id}-${index}`}><p>{i.vendor_name} · Hóa đơn {i.number} · <span className="inline-block whitespace-nowrap tabular-nums">{vnd(i.amount_vnd)}</span></p><p>{i.method_label} · {vietnamDate(i.approved_at)}</p><Button variant="outline" size="sm" onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>Xem hóa đơn</Button></li>)}</ul> : <p>Không có khoản duyệt trong ngày.</p>}</Section><PaymentList payments={d.payments} onPane={onPane} onChat={onChat} /><InvoiceEvidence title="Chờ duyệt hiện tại" invoices={d.pending_invoices} onPane={onPane} /><InvoiceEvidence title="Bị chặn hiện tại" invoices={d.blocked_invoices} onPane={onPane} />
    <Section title="Chi lỗi hiện tại">{d.failed_payments.length === 0 ? <p>Không có khoản chi lỗi.</p> : d.failed_payments.map((i) => <Button key={i.invoice_id} variant="outline" onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>{i.vendor_name || 'Chưa biết nhà cung cấp'} · Hóa đơn {i.number || 'chưa có số'}</Button>)}</Section>
    <div className="p-5"><Button variant="outline" onClick={() => onPane({ kind: 'history' })}>Lịch sử chi tiền</Button></div>
  </>}</MoneyRead></>
}

function SummaryControls({ onPane }: Pick<MoneyProps, 'onPane'>) {
  const scheduled = useQuery({ queryKey: ['invoices'], queryFn: listInvoices, enabled: canReadMoney(), retry: false })
  const suspensions = useMoney<Suspension[]>('/m/auto-pay-suspensions')
  const rows = scheduled.data?.filter((i) => i.status === 'scheduled')
  return <><AutoPayBudget /><MoneyRead query={scheduled}>{rows && <Section title="Lịch chi hiện tại"><Stat label="Đã xếp lịch" value={vnd(rows.some((i) => i.total_vnd === null) ? null : rows.reduce((sum, i) => sum + i.total_vnd!, 0))} hint={`${rows.length} hóa đơn hiện tại`} /></Section>}</MoneyRead>
    <Section title="Đang tạm dừng tự chi"><MoneyRead query={suspensions}>{suspensions.data && <p>{suspensions.data.filter((s) => s.lifted_at === null).length} nhà cung cấp</p>}</MoneyRead><Button variant="outline" onClick={() => onPane({kind:'mandate'})}>Xem trong quy tắc chi tiền</Button></Section></>
}

type Form = { store_id: string; amount: string; payee_name: string; reason: string; spent_on: string }
type ExpenseAttempt = { body: ExpenseInput; key: string }
type ExpenseDraft = { form: Form; attempt: ExpenseAttempt | null; abandoned?: ExpenseAttempt | null; saved?: string | null }
function ExpensesContent({ clock }: { clock: BusinessClock }) {
  const user = readSession()?.user.user_id
  const key = `paymatch.expense.${user}`
  const blank = (): ExpenseDraft => ({ form: { store_id: '', amount: '', payee_name: '', reason: '', spent_on: clock.today }, attempt: null })
  const [draft, setDraft] = useState<ExpenseDraft>(() => { try { return JSON.parse(sessionStorage.getItem(key) || 'null') ?? blank() } catch { return blank() } })
  const [month, setMonth] = useState(() => clock.today.slice(0, 7))
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [error, setError] = useState<string | null>(draft.attempt ? 'Chưa rõ kết quả thao tác trước. Kiểm tra và gửi lại cùng yêu cầu để khôi phục.' : null)
  const q = useMoney<Expenses>(`/m/expense-records?month=${month}`)
  const stores = useQuery({ queryKey: ['stores', user], queryFn: listStores, enabled: canReadMoney(), retry: false })
  const qc = useQueryClient()
  useEffect(() => {
    const sync = () => { const saved = sessionStorage.getItem(key); if (saved) { const next = JSON.parse(saved) as ExpenseDraft; setDraft(next); if (!next.attempt) setError(null) } }
    window.addEventListener(key, sync)
    return () => window.removeEventListener(key, sync)
  }, [key])
  if (!canReadMoney()) return null
  const persist = (next: ExpenseDraft) => { sessionStorage.setItem(key, JSON.stringify(next)); setDraft(next); window.dispatchEvent(new Event(key)) }
  const change = (name: keyof Form, value: string) => { persist({ ...draft, form: { ...draft.form, [name]: value }, attempt: null, saved: null }); setError(null) }
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (lock.current) return
    const normalizedAmount = draft.form.amount.trim()
    const amount = /^(?:[0-9]+|[1-9][0-9]{0,2}(?:\.[0-9]{3})+)$/.test(normalizedAmount) ? Number(normalizedAmount.replaceAll('.', '')) : NaN
    if (!draft.attempt && (!Number.isSafeInteger(amount) || amount <= 0)) { setError('Số tiền phải là số nguyên dương, ví dụ 150.000 hoặc 150000.'); return }
    const attempt = draft.attempt ?? { key: crypto.randomUUID(), body: { store_id: draft.form.store_id || null, amount_vnd: amount, payee_name: draft.form.payee_name, reason: draft.form.reason, spent_on: draft.form.spent_on } }
    persist({ ...draft, attempt }); lock.current = true; setBusy(true); setError(null)
    try {
      const result = await recordExpense(attempt.body, attempt.key)
      if (readSession()?.user.user_id !== user) return
      const latest = JSON.parse(sessionStorage.getItem(key) || 'null') as ExpenseDraft | null
      const saved = `Đã ghi sổ ${result.payee_name} · ${vnd(result.amount_vnd)}.`
      if (latest?.attempt?.key === attempt.key) persist({ ...blank(), abandoned: latest.abandoned, saved })
      else if (latest?.abandoned?.key === attempt.key) persist({ ...latest, abandoned: null, saved })
      void qc.invalidateQueries({ queryKey: ['money', user] })
    } catch (err) {
      const unknown = uncertainWrite(err) || err instanceof ApiError && err.status === 401
      const latest = JSON.parse(sessionStorage.getItem(key) || 'null') as ExpenseDraft | null
      if (latest?.attempt?.key !== attempt.key) return
      if (!unknown) persist({ ...latest, attempt: null })
      setError(unknown ? 'Chưa rõ khoản này đã được ghi sổ chưa. Kiểm tra và gửi lại cùng yêu cầu để khôi phục; không tạo khoản thứ hai.' : operationMessage(err, 'write'))
    } finally { lock.current = false; setBusy(false) }
  }
  const input = 'mt-1 block h-9 w-full min-w-0 rounded-lg border border-line bg-surface px-2.5 text-sm'
  return <><p className="p-5 text-sm">Chi ngoài hóa đơn chỉ ghi sổ, PayMatch không tạo lệnh chi cho khoản này và nhắc lập bảng kê cuối tháng.</p><Section title="Ghi một khoản"><form onSubmit={submit} className="space-y-3">
    <fieldset disabled={busy || !!draft.attempt} className="min-w-0 space-y-3"><label className="block">Số tiền (đ)<input className={input} required type="text" inputMode="numeric" value={draft.form.amount} onChange={(e) => change('amount', e.target.value)} /></label><label className="block">Ngày chi<input className={input} type="date" required max={clock.today} value={draft.form.spent_on} onChange={(e) => change('spent_on', e.target.value)} /></label><label className="block">Người nhận<input className={input} required maxLength={120} value={draft.form.payee_name} onChange={(e) => change('payee_name', e.target.value)} /></label><label className="block">Lý do<input className={input} required maxLength={200} value={draft.form.reason} onChange={(e) => change('reason', e.target.value)} /></label><label className="block">Quán<select className={input} value={draft.form.store_id} onChange={(e) => change('store_id', e.target.value)}><option value="">Không gắn quán</option>{stores.data?.map((s) => <option key={s.store_id} value={s.store_id}>{s.name}</option>)}</select></label></fieldset>
    {stores.isPending && <p role="status">Đang tải danh sách quán…</p>}{stores.error && <div><p role="alert">Không tải được danh sách quán.</p><Button type="button" variant="outline" onClick={() => stores.refetch()}>Tải lại quán</Button></div>}
    {(error || draft.abandoned) && <p role="alert">{error}{draft.abandoned && ' Yêu cầu cũ có thể đã được ghi sổ. Kiểm tra bảng kê trước khi tạo khoản mới để tránh ghi trùng.'}</p>}
    {draft.attempt && !busy && <Button type="button" variant="outline" onClick={() => { persist({ ...draft, abandoned: draft.attempt, attempt: null }); setError(null) }}>Dừng khôi phục</Button>}
    {draft.abandoned && <Button type="button" variant="outline" disabled={busy} onClick={() => { const a = draft.abandoned!; persist({ form: { store_id: a.body.store_id ?? '', amount: String(a.body.amount_vnd), payee_name: a.body.payee_name, reason: a.body.reason, spent_on: a.body.spent_on }, attempt: a }); setError('Gửi lại cùng yêu cầu cũ để khôi phục kết quả.') }}>Khôi phục yêu cầu cũ</Button>}{draft.saved && <p role="status">{draft.saved}</p>}<Button type="submit" variant="primary" disabled={busy}>{busy ? 'Đang ghi sổ…' : draft.attempt ? 'Kiểm tra và gửi lại cùng yêu cầu' : 'Ghi sổ'}</Button>
  </form></Section><label className="block px-5">Tháng bảng kê<input className="ml-2 max-w-full rounded border border-line" type="month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} /></label>
    <MoneyRead query={q}>{q.data && <Section title={`Bảng kê ${month.slice(5)}/${month.slice(0, 4)}`}><Stat label="Tổng chi ngoài hóa đơn trong tháng" value={vnd(q.data.month_total_vnd)} />{q.data.items.length === 0 ? <p className="py-3">Chưa có khoản ghi sổ trong tháng.</p> : <ul>{q.data.items.map((e) => <li key={e.expense_id} className={rowClass}><p>{e.payee_name} · <span className="inline-block whitespace-nowrap tabular-nums">{vnd(e.amount_vnd)}</span></p><p>{e.reason} · {e.store_name || 'Không gắn quán'}</p><p>Ngày chi {vietnamDate(e.spent_on)} · {e.recorded_by} · ghi {vietnamDate(e.created_at)}</p></li>)}</ul>}<Button variant="outline" className="mt-3" onClick={() => downloadCsv(`bang-ke-${month}.csv`, [['Ngày chi', 'Người nhận', 'Lý do', 'Quán', 'Số tiền (đ)', 'Người ghi'], ...q.data!.items.map((e) => [vietnamDate(e.spent_on), e.payee_name, e.reason, e.store_name || 'Không gắn quán', e.amount_vnd, e.recorded_by])])}>Tải bảng kê tháng (CSV)</Button></Section>}</MoneyRead>
  </>
}


function PaidDayChart({ days }: { days: Statistics['by_day'] }) {
  const [hover, setHover] = useState<number | null>(null)
  const selected = hover === null ? null : days[hover]
  const peak = days.reduce<(typeof days)[number] | null>((max, day) => !max || day.amount_vnd > max.amount_vnd ? day : max, null)
  return <figure aria-label="Chi theo ngày" className="relative min-w-0">
    {peak && <p className="mb-2 text-xs text-muted">Cao nhất: {vnd(peak.amount_vnd)}</p>}
    {days.length === 0 ? <p>Chưa có ngày thanh toán trong kỳ.</p> : <><div className="flex h-40 items-end gap-0.5 border-b border-line">{days.map((d, index) => <button key={d.date} aria-label={`${vietnamDate(d.date)}: ${vnd(d.amount_vnd)} · ${d.invoice_count} chứng từ`} onMouseEnter={() => setHover(index)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(index)} onBlur={() => setHover(null)} className="flex h-full min-w-0 flex-1 items-end justify-center focus-visible:outline-2 focus-visible:outline-accent"><motion.span className="w-full max-w-9 rounded-t bg-accent" initial={{height:0}} animate={{height:`${d.height_pct}%`}} /></button>)}</div><div className="mt-1 flex gap-0.5">{days.map((d,index) => <span key={d.date} className="min-w-0 flex-1 text-center text-[10px] text-muted"><span className="sr-only">{vietnamDate(d.date)}</span>{index === 0 || index === days.length-1 || index % 7 === 0 ? d.date.slice(8) : ''}</span>)}</div></>}
    {selected && <div role="tooltip" className="pointer-events-none absolute top-6 left-0 rounded-lg bg-ink p-2 text-xs text-surface">{vietnamDate(selected.date)} · {vnd(selected.amount_vnd)} · {selected.invoice_count} chứng từ</div>}
  </figure>
}

export function CashFlowPreview({ onPane }: Pick<MoneyProps, 'onPane'>) {
  const q = useMoney<CashFlow>('/m/cash-flow')
  return <MoneyRead query={q}>{q.data && <><div className="p-2.5"><Stat label="Số dư ví" value={vnd(q.data.balance_vnd)} /><Stat label="Phải trả trong 7 ngày" value={vnd(q.data.due.total_vnd)} hint={`${q.data.due.count} hóa đơn`} /></div><Section title="Sắp đến hạn">{q.data.days.filter((day) => day.invoices.length > 0).length === 0 ? <p>Không có hóa đơn đến hạn trong 7 ngày.</p> : q.data.days.filter((day) => day.invoices.length > 0).map((day) => <div key={day.date} className="mb-2"><p className="text-xs text-muted">{vietnamDate(day.date)}</p><ul>{day.invoices.map((i) => <li key={i.invoice_id}><button className="flex w-full justify-between gap-2 rounded-lg py-2 text-left text-sm hover:bg-hover" onClick={() => onPane({kind:'invoice',invoiceId:i.invoice_id})}><span>{i.vendor_name}</span><span className="whitespace-nowrap">{vnd(i.amount_vnd)}</span></button></li>)}</ul></div>)}</Section></>}</MoneyRead>
}

export function CashFlowView({ onPane, onChat }: { onPane: (p: Pane) => void; onChat?: (t: ChatTarget) => void }) {
  const bots = useBots(canReadMoney())
  const treasury = bots.data?.some((b) => b.bot_id === 'treasury' && acceptsQuestions(b))
  const q = useMoney<CashFlow>('/m/cash-flow')
  const d = q.data
  if (!canReadMoney()) return null
  return <><MoneyRead query={q}>{d && <>
    <div className="grid min-w-0 grid-cols-1 gap-2 p-5"><Stat label="Số dư ví" value={vnd(d.balance_vnd)} hint={`Nguồn ví MoMo · ${vietnamDate(d.as_of)}`} /><Stat label="Phải trả trong 7 ngày" value={vnd(d.due.total_vnd)} hint={`${d.due.count} hóa đơn · hôm nay đến +6, gồm quá hạn, không gồm bị chặn`} /><Stat label="Còn lại nếu trả hết" value={vnd(d.remaining_vnd)} hint={d.remaining_vnd === null ? 'Chưa đủ số tiền trên chứng từ' : 'Chưa tính tiền bán hàng sẽ vào ví'} /><Stat label="Bị chặn, chưa được trả" value={vnd(d.blocked.total_vnd)} hint={`${d.blocked.count} hóa đơn · mọi hạn trả, cả chưa có hạn`} /><Stat label="Chưa có hạn trả" value={vnd(d.undated.total_vnd)} hint={`${d.undated.count} hóa đơn · không tính vào lịch`} /></div>
    <p className="px-5 text-sm">{d.scope_note}</p>
    {d.days.filter((day) => day.invoices.length > 0).map((day) => <Section key={day.date} title={`Hạn trả ${vietnamDate(day.date)} · ${vnd(day.due.total_vnd)}`}><InvoiceRows invoices={day.invoices} onPane={onPane} /></Section>)}
    <InvoiceEvidence title="Hóa đơn bị chặn riêng" invoices={d.blocked_invoices} onPane={onPane} /><InvoiceEvidence title="Hóa đơn chưa có hạn trả" invoices={d.undated_invoices} onPane={onPane} />
  </>}</MoneyRead><AutoPayBudget /><HeldEscrows onPane={onPane} />
    <div className="space-y-2 p-5"><Button variant="outline" onClick={() => onPane({ kind: 'history' })}>Lịch sử chi tiền</Button>{onChat && <Button variant="outline" onClick={() => onChat({ botId: treasury ? 'treasury' : 'chief-accountant', fresh:true, title:'Dòng tiền 7 ngày tới', preparedText:'Phân tích dòng tiền bảy ngày gồm hôm nay đến hết ngày +6 theo hạn trả trên hóa đơn, tách khoản bị chặn và dẫn chứng từng khoản.' })}>{treasury ? 'Hỏi Thủ quỹ về dòng tiền' : 'Hỏi Kế toán trưởng về dòng tiền'}</Button>}</div></>
}
function InvoiceRows({ invoices, onPane }: { invoices: MoneyInvoice[]; onPane: (p: Pane) => void }) {
  return invoices.length === 0 ? <p>Không có hóa đơn đến hạn trong ngày.</p> : <ul>{invoices.map((i) => <li key={i.invoice_id} className={rowClass}><p>{i.vendor_name} · Hóa đơn {i.number}</p><p><span className="inline-block whitespace-nowrap">{vnd(i.amount_vnd)}</span> · nhận {vietnamDate(i.received_on)} · hạn trả {i.due_on ? vietnamDate(i.due_on) : 'chưa có'}</p><Button variant="outline" size="sm" onClick={() => onPane({kind:'invoice',invoiceId:i.invoice_id})}>Xem hóa đơn</Button></li>)}</ul>
}
export function AutoPayBudget() {
  const q=useMoney<Budget>('/m/auto-pay-budget')
  return <Section title="Tự chi còn lại hôm nay"><MoneyRead query={q}>{q.data && <><Stat label="Còn được tự chi" value={vnd(q.data.auto_pay_remaining_vnd)} hint={`Nguồn hạn mức thanh toán · ${vietnamDate(q.data.as_of)}`} /><p className="mt-3 text-sm">Hạn mức tự chi hôm nay</p><div role="progressbar" aria-label="Hạn mức tự chi hôm nay" aria-valuemin={0} aria-valuemax={q.data.auto_pay_limit_vnd} aria-valuenow={q.data.auto_pay_used_vnd + q.data.auto_pay_reserved_vnd} className="h-2 overflow-hidden rounded bg-ground"><motion.div className="h-full bg-accent" initial={{width:0}} animate={{width:`${q.data.auto_pay_limit_vnd > 0 ? Math.min(100, (q.data.auto_pay_used_vnd + q.data.auto_pay_reserved_vnd) / q.data.auto_pay_limit_vnd * 100) : 0}%`}} /></div><p className="text-sm">Trần {vnd(q.data.auto_pay_limit_vnd)} · đã dùng {vnd(q.data.auto_pay_used_vnd)} · đang giữ hạn mức {vnd(q.data.auto_pay_reserved_vnd)}.</p></>}</MoneyRead></Section>
}
type HeldEscrow = { escrow_id: string; purchase_order_id: string; source_invoice_id: string | null; amount_vnd: number; created_at: string; expires_on: string }
export function HeldEscrows({ onPane }: { onPane: (p: Pane) => void }) {
  const user=readSession()?.user.user_id
  const q=useQuery({queryKey:['money',user,'held-escrows'],enabled:canReadMoney(),retry:false,queryFn:async () => {
    const items: HeldEscrow[]=[]
    let cursor: string | null=null
    do {
      const page: {items:HeldEscrow[];next_cursor:string|null}=await http(`/m/escrows?status=held${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
      items.push(...page.items)
      cursor=page.next_cursor
    } while(cursor)
    return items
  }})
  return <Section title="Cọc đang giữ"><MoneyRead query={q}>{q.data && (q.data.length===0 ? <p>Không có cọc đang giữ.</p> : <ul>{q.data.map((e) => <li key={e.escrow_id} className={rowClass}><p className="whitespace-nowrap">{vnd(e.amount_vnd)}</p><p>Nguồn sổ cọc thanh toán · tạo {vietnamDate(e.created_at)} · hết hạn {vietnamDate(e.expires_on)}</p><p>Chưa tính là đã chi cho nhà cung cấp.</p><Button variant="outline" size="sm" onClick={() => onPane({kind:'purchase_order',purchaseOrderId:e.purchase_order_id})}>Xem đơn đặt hàng</Button>{e.source_invoice_id && <Button variant="outline" size="sm" onClick={() => onPane({kind:'invoice',invoiceId:e.source_invoice_id!})}>Xem hóa đơn nguồn</Button>}</li>)}</ul>)}</MoneyRead></Section>
}
function RisingPrices({ onChat }: { onChat?: (t: ChatTarget) => void }) {
  const q=useMoney<PriceTrends>('/m/price-trends')
  return <Section title="Giá tăng và giá vượt hợp đồng"><MoneyRead query={q}>{q.data && <><p className="text-sm">{q.data.comparison_note}</p>{q.data.series.length===0 ? <p>Chưa có mặt hàng tăng giá hoặc vượt hợp đồng trong dữ liệu hiện có.</p> : q.data.series.map((s,index) => <div key={index} className={rowClass}><p>{s.item_name} · {s.vendor_name}</p><p>Nguồn hóa đơn và hợp đồng · tháng {s.latest_month?.split('-').reverse().join('/') ?? 'chưa có số liệu'} · đơn vị {s.base_unit}</p>{s.points.map((p) => <p key={p.month}>{p.month.split('-').reverse().join('/')} · giá bình quân {vnd(Number(p.avg_unit_price))}</p>)}<p>Giá hợp đồng {vnd(Number(s.contract_unit_price))} · tăng so với tháng trước: {s.change_vs_previous_pct === null ? 'chưa đủ lịch sử' : `${Number(s.change_vs_previous_pct).toLocaleString('vi-VN')}%`} · so với hợp đồng: {s.latest_vs_contract_pct === null ? 'chưa có số liệu' : `${Number(s.latest_vs_contract_pct).toLocaleString('vi-VN')}%`}.</p>{onChat && <Button variant="outline" size="sm" onClick={() => onChat({botId:'procurement',fresh:true,title:'Tra cứu giá',preparedText:`Đối chiếu giá ${s.item_name} của ${s.vendor_name} trong kỳ ${vietnamDate(q.data!.from)} đến ${vietnamDate(q.data!.to)}; dẫn chứng hóa đơn và hợp đồng.`})}>Tra chứng từ giá</Button>}</div>)}</>}</MoneyRead></Section>
}
