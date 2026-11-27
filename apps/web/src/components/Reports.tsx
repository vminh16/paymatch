import { useState, type FormEvent } from 'react'
import { reasonLabel } from '../labels'
import { cn } from '../lib/cn'
import { downloadCsv } from '../lib/csv'
import { dayLabel, millions, vnd } from '../lib/format'
import * as core from '../sandbox/core'
import type { LedgerEntry } from '../sandbox/model'
import type { SandboxState } from '../sandbox/state'
import { storeName, useSandbox } from '../sandbox/view'
import { Section, Stat, type Pane } from './RightPane'
import { Button } from './ui/button'

type Period = 'today' | 'week' | 'month'
const PERIODS: { id: Period; label: string }[] = [{ id: 'today', label: 'Hôm nay' }, { id: 'week', label: '7 ngày' }, { id: 'month', label: 'Tháng này' }]
const WEEK_DAYS = 7
const CHART_H = 110
const BAR = '#5f7fe0'
const BAR_HOVER = '#2f4fb8'

function rangeOf(period: Period, today: string): [string, string] {
  if (period === 'today') return [today, today]
  if (period === 'month') return [`${today.slice(0, 8)}01`, today]
  const d = new Date(`${today}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - (WEEK_DAYS - 1))
  return [d.toISOString().slice(0, 10), today]
}

const vendorOfEntry = (s: SandboxState, e: LedgerEntry) => s.vendors.find((v) => v.vendor_id === s.accounts.find((a) => a.vendor_account_id === e.payee_account_id)?.vendor_id)?.name ?? ''
const ENTRY: Record<LedgerEntry['kind'], string> = { payment: 'Chi', escrow_hold: 'Đặt cọc', escrow_release: 'Giải ngân cọc', escrow_refund: 'Hoàn cọc' }
const CHANNEL = { bank_transfer: 'Chuyển khoản', virtual_card: 'Thẻ ảo', escrow: 'Cọc tạm giữ' }

export function exportLedger(s: SandboxState, from: string, to: string) {
  const rows = s.ledger.filter((e) => e.at.slice(0, 10) >= from && e.at.slice(0, 10) <= to).reverse()
  downloadCsv(`lich-su-chi-${from}-${to}.csv`, [
    ['Thời gian', 'Loại', 'Nhà cung cấp', 'Số tiền (đ)', 'Kênh', 'Mã giao dịch', 'Nội dung chuyển khoản', 'Số dư sau (đ)'],
    ...rows.map((e) => [`${e.at.slice(0, 10)} ${e.at.slice(11, 16)}`, ENTRY[e.kind], vendorOfEntry(s, e), e.amount_vnd, CHANNEL[e.channel], e.rail_txn_id, e.memo, e.balance_after_vnd]),
  ])
}

export function StatsView({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const [period, setPeriod] = useState<Period>('month')
  const [from, to] = rangeOf(period, s.today)
  const r = core.spendingReport(from, to)
  const top = Math.max(...r.by_vendor.map((v) => v.amount_vnd), 1)
  return (
    <>
      <fieldset className="mx-5 mt-5 inline-flex rounded-xl bg-ground p-1">
        <legend className="sr-only">Khoảng thời gian</legend>
        {PERIODS.map((p) => (
          <label key={p.id} className={cn('relative cursor-pointer rounded-lg px-3 py-1.5 text-sm text-muted has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30', period === p.id && 'bg-surface font-medium text-ink shadow-sm')}>
            <input type="radio" name="period" value={p.id} checked={period === p.id} onChange={() => setPeriod(p.id)} className="sr-only" />
            {p.label}
          </label>
        ))}
      </fieldset>
      <div className="grid grid-cols-2 gap-2 px-5 pt-3 pb-4">
        <Stat label="Đã chi cho nhà cung cấp" value={vnd(r.paid_vnd)} hint={`${r.payment_count} khoản`} />
        <Stat label="Chặn lại trước khi chi" value={vnd(r.stopped.amount_vnd)} hint={`${r.stopped.count} hóa đơn bị khóa hoặc từ chối`} />
        <Stat label="Đang chờ duyệt" value={vnd(r.pending_vnd)} hint="hóa đơn nhận trong kỳ" />
        <Stat label="Chi ngoài hóa đơn" value={vnd(r.expenses_vnd)} hint="chỉ ghi sổ, không chi qua PayMatch" />
      </div>
      {r.escrow_held_vnd > 0 && <p className="px-5 pb-3 text-[13px] text-muted">Đang giữ cọc {vnd(r.escrow_held_vnd)}, chưa tính là đã chi.</p>}

      {period !== 'today' && (
        <Section title="Chi theo ngày">
          <DayChart days={r.by_day} />
        </Section>
      )}

      <Section title="Chi theo nhà cung cấp">
        {r.by_vendor.length === 0 && <p className="text-sm text-muted">Chưa chi khoản nào trong kỳ này.</p>}
        <ul className="space-y-2.5">
          {r.by_vendor.map((v) => (
            <li key={v.vendor_id} className="text-sm">
              <div className="flex items-baseline gap-2">
                <span className="min-w-0 flex-1 truncate">{s.vendors.find((x) => x.vendor_id === v.vendor_id)?.name}</span>
                <span className="tabular-nums">{vnd(v.amount_vnd)}</span>
                <span className="w-10 text-right text-xs text-muted tabular-nums">{Math.round((v.amount_vnd / r.paid_vnd) * 100)}%</span>
              </div>
              <div className="mt-1 h-1.5 rounded-full bg-ground">
                <div className="h-full rounded-full" style={{ width: `${(v.amount_vnd / top) * 100}%`, background: BAR }} />
              </div>
            </li>
          ))}
        </ul>
      </Section>

      {r.price_changes.length > 0 && (
        <Section title="Giá hoặc quy cách khác hợp đồng">
          <ul className="-mx-2">
            {r.price_changes.map((id) => {
              const inv = s.invoices.find((i) => i.invoice_id === id)!
              const codes = core.latestJobOf(id)?.result.reason_codes ?? []
              return (
                <li key={id}>
                  <button onClick={() => onPane({ kind: 'invoice', invoiceId: id })} className="flex w-full items-start gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium">{s.vendors.find((v) => v.vendor_id === inv.vendor_id)?.name}</span>
                      <span className="block truncate text-[12.5px] text-muted">{codes.filter((c) => c === 'PRICE_ABOVE_CONTRACT' || c === 'PACK_SIZE_CHANGED').map(reasonLabel).join(' · ')}</span>
                    </span>
                    <span className="text-sm tabular-nums">{vnd(inv.parsed.total_vnd)}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        </Section>
      )}

      <div className="space-y-2 px-5 py-4">
        <Button variant="outline" className="w-full" onClick={() => exportLedger(s, from, to)}>Tải sổ chi kỳ này (CSV)</Button>
        <Button variant="outline" className="w-full" onClick={() => onPane({ kind: 'history' })}>Xem lịch sử chi tiền</Button>
        <p className="text-xs text-muted">Số liệu tính từ sổ chi của Payment Gate. Giải ngân cọc tính vào ngày giải ngân.</p>
      </div>
    </>
  )
}

// One series, so no legend; the peak is labelled, hover or focus shows each day.
function DayChart({ days }: { days: { date: string; amount_vnd: number }[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const max = Math.max(...days.map((d) => d.amount_vnd), 1)
  const peak = days.findIndex((d) => d.amount_vnd === max)
  const tick = (i: number) => i === 0 || i === days.length - 1 || (days.length <= WEEK_DAYS ? true : i % 7 === 0)
  return (
    <figure aria-label="Tiền đã chi theo ngày" className="relative">
      <div className="flex items-end gap-[2px] border-b border-line" style={{ height: CHART_H }}>
        {days.map((d, i) => (
          <button
            key={d.date}
            aria-label={`${dayLabel(d.date)}: ${vnd(d.amount_vnd)}`}
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(i)}
            onBlur={() => setHover(null)}
            className="relative flex h-full flex-1 flex-col items-center justify-end"
          >
            {i === peak && hover === null && <span className="mb-1 text-[11px] font-medium whitespace-nowrap text-ink tabular-nums">{millions(d.amount_vnd)}</span>}
            <span className="w-full max-w-9 rounded-t-[4px]" style={{ height: `${(d.amount_vnd / max) * (CHART_H - 20)}px`, background: d.amount_vnd === 0 ? 'transparent' : hover === i ? BAR_HOVER : BAR }} />
          </button>
        ))}
      </div>
      <div className="mt-1.5 flex gap-[2px]">
        {days.map((d, i) => (
          <span key={d.date} className="flex-1 text-center text-[11px] text-muted tabular-nums">{tick(i) ? d.date.slice(8, 10) : ''}</span>
        ))}
      </div>
      {hover !== null && (
        <div role="tooltip" className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-lg bg-ink px-2.5 py-1.5 text-xs whitespace-nowrap text-surface shadow-lg" style={{ left: `${((hover + 0.5) / days.length) * 100}%` }}>
          <span className="block font-medium">{dayLabel(days[hover].date)}</span>
          <span className="tabular-nums">{vnd(days[hover].amount_vnd)}</span>
        </div>
      )}
    </figure>
  )
}

// ---------- QT-05: purchases without an invoice are recorded only, never paid ----------
const FIELD_ERROR: Record<string, string> = {
  amount_vnd: 'Số tiền phải là số nguyên lớn hơn 0.',
  payee_name: 'Cần tên người nhận.',
  reason: 'Cần ghi lý do chi.',
  spent_on: 'Ngày chi không được sau hôm nay.',
  store_id: 'Quán không hợp lệ.',
}

export function ExpensesView({ userName }: { userName: string }) {
  const s = useSandbox()
  const empty = { store_id: '', amount: '', payee_name: '', reason: '', spent_on: s.today }
  const [form, setForm] = useState(empty)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const month = s.today.slice(0, 7)
  const rows = s.expenses.filter((e) => e.spent_on.startsWith(month))
  const total = rows.reduce((n, e) => n + e.amount_vnd, 0)

  const submit = (e: FormEvent) => {
    e.preventDefault()
    try {
      core.recordExpense({ store_id: form.store_id || null, amount_vnd: Number(form.amount.replace(/\D/g, '')), payee_name: form.payee_name, reason: form.reason, spent_on: form.spent_on }, userName)
      setForm(empty)
      setError(null)
      setSaved(true)
    } catch (err) {
      setSaved(false)
      setError(err instanceof core.ApiError ? (FIELD_ERROR[err.message] ?? err.message) : 'Không ghi được khoản này.')
    }
  }
  const set = (k: keyof typeof empty) => (e: { target: { value: string } }) => {
    setSaved(false)
    setForm((f) => ({ ...f, [k]: e.target.value }))
  }
  const input = 'h-9 w-full rounded-lg border border-line bg-surface px-2.5 text-sm outline-none focus:ring-2 focus:ring-ink/15'

  return (
    <>
      <p className="px-5 pt-5 text-[13px] text-muted">Khoản mua không có hóa đơn (đá mua gấp, gas, chợ) chỉ được ghi sổ. PayMatch không chi những khoản này, và nhắc lập bảng kê cuối tháng.</p>
      <Section title="Ghi một khoản">
        <form onSubmit={submit} className="space-y-2.5">
          <div className="grid grid-cols-2 gap-2">
            <label className="text-xs text-muted">Số tiền (đ)
              <input inputMode="numeric" required value={form.amount} onChange={set('amount')} className={cn(input, 'mt-1 text-ink tabular-nums')} />
            </label>
            <label className="text-xs text-muted">Ngày chi
              <input type="date" required max={s.today} value={form.spent_on} onChange={set('spent_on')} className={cn(input, 'mt-1 text-ink')} />
            </label>
          </div>
          <label className="block text-xs text-muted">Người nhận
            <input required maxLength={120} value={form.payee_name} onChange={set('payee_name')} className={cn(input, 'mt-1 text-ink')} />
          </label>
          <label className="block text-xs text-muted">Lý do
            <input required maxLength={200} value={form.reason} onChange={set('reason')} className={cn(input, 'mt-1 text-ink')} />
          </label>
          <label className="block text-xs text-muted">Quán
            <select value={form.store_id} onChange={set('store_id')} className={cn(input, 'mt-1 text-ink')}>
              <option value="">Không gắn quán</option>
              {s.stores.map((x) => <option key={x.store_id} value={x.store_id}>{x.name}</option>)}
            </select>
          </label>
          {error && <p role="alert" className="text-sm text-red">{error}</p>}
          {saved && <p role="status" className="text-sm text-green">Đã ghi sổ.</p>}
          <Button type="submit" variant="primary" className="w-full">Ghi sổ</Button>
        </form>
      </Section>
      <Section title={`Tháng ${month.slice(5, 7)}/${month.slice(0, 4)} · ${vnd(total)}`}>
        {rows.length === 0 && <p className="text-sm text-muted">Chưa có khoản nào.</p>}
        <ul className="divide-y divide-line">
          {rows.map((e) => (
            <li key={e.expense_id} className="flex items-start gap-3 py-2 text-sm">
              <span className="w-11 shrink-0 pt-px text-xs text-muted tabular-nums">{e.spent_on.slice(8, 10)}/{e.spent_on.slice(5, 7)}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{e.payee_name}</span>
                <span className="block truncate text-[12.5px] text-muted">{e.reason} · {storeName(s, e.store_id)} · {e.recorded_by}</span>
              </span>
              <span className="tabular-nums">{vnd(e.amount_vnd)}</span>
            </li>
          ))}
        </ul>
      </Section>
      {rows.length > 0 && (
        <div className="px-5 py-4">
          <Button
            variant="outline"
            className="w-full"
            onClick={() => downloadCsv(`bang-ke-${month}.csv`, [['Ngày chi', 'Người nhận', 'Lý do', 'Quán', 'Số tiền (đ)', 'Người ghi'], ...[...rows].reverse().map((e) => [e.spent_on, e.payee_name, e.reason, storeName(s, e.store_id), e.amount_vnd, e.recorded_by])])}
          >
            Tải bảng kê tháng (CSV)
          </Button>
        </div>
      )}
    </>
  )
}
