import { Check } from 'lucide-react'
import { useEffect, useState } from 'react'
import { reasonLabel } from '../labels'
import { cn } from '../lib/cn'
import { dayLabel, millions, shortTime, vnd } from '../lib/format'
import * as core from '../sandbox/core'
import type { LedgerEntry, Mandate } from '../sandbox/model'
import { mandateOf } from '../sandbox/state'
import { useSandbox } from '../sandbox/view'
import type { Pane } from './RightPane'
import { Section, Stat } from './RightPane'
import { exportLedger } from './Reports'
import { StepUp } from './StepUp'
import { Button } from './ui/button'

const EXCLUDED: Record<string, string> = {
  NOT_BULK_APPROVABLE: 'Lý do này phải duyệt từng khoản',
  VERIFICATION_REQUIRED: 'Cần gọi xác minh trước',
  GATE_DENIED: 'Payment Gate chặn',
  INTENT_HASH_MISMATCH: 'Hóa đơn vừa thay đổi',
}

export function BulkView({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const [preview, setPreview] = useState<ReturnType<typeof core.bulkPreview> | null>(null)
  const [signing, setSigning] = useState(false)
  const [result, setResult] = useState<ReturnType<typeof core.bulkApprove> | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => setPreview(core.bulkPreview()), [])
  if (!preview) return null
  const name = (id: string) => {
    const inv = s.invoices.find((i) => i.invoice_id === id)!
    return { vendor: s.vendors.find((v) => v.vendor_id === inv.vendor_id)?.name ?? inv.parsed.untrusted.seller_name, reasons: inv.reason_codes.map(reasonLabel).join(' · ') }
  }
  const eligible = preview.items.filter((i) => i.eligible)
  const excluded = preview.items.filter((i) => !i.eligible)
  const row = (id: string, amount: number, note: string, muted?: boolean) => (
    <li key={id}>
      <button onClick={() => onPane({ kind: 'invoice', invoiceId: id })} className="flex w-full items-start gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
        <span className="min-w-0 flex-1">
          <span className={cn('block truncate text-sm font-medium', muted && 'text-muted')}>{name(id).vendor}</span>
          <span className="block text-[13px] text-muted">{note}</span>
        </span>
        <span className="text-sm tabular-nums">{vnd(amount)}</span>
      </button>
    </li>
  )

  if (result)
    return (
      <Section title="Kết quả">
        <p className="mb-2 flex items-center gap-2 text-sm font-medium text-green"><Check size={16} aria-hidden /> Đã duyệt {result.items.filter((i) => i.result === 'approved').length} khoản trong một lần xác thực</p>
        <p className="mb-3 text-[13px] text-muted">Mỗi hóa đơn có một lần duyệt riêng cùng mã lô. Thủ quỹ xếp lịch theo hạn trả; Payment Gate kiểm lại từng khoản lúc chi.</p>
        <ul className="-mx-2">{result.items.map((i) => row(i.invoice_id, i.amount_vnd, i.result === 'approved' ? 'Đã duyệt' : EXCLUDED[i.excluded_reason ?? ''] ?? 'Bị loại'))}</ul>
      </Section>
    )

  return (
    <>
      <Section title={`Được duyệt một lần · quy tắc chi tiền v${preview.mandate_version}`}>
        {eligible.length === 0 ? <p className="text-sm text-muted">Không có khoản nào đủ điều kiện.</p> : <ul className="-mx-2">{eligible.map((i) => row(i.invoice_id, i.amount_vnd, name(i.invoice_id).reasons))}</ul>}
      </Section>
      {excluded.length > 0 && (
        <Section title="Không đưa vào lô này">
          <ul className="-mx-2">{excluded.map((i) => row(i.invoice_id, i.amount_vnd, EXCLUDED[i.excluded_reason!], true))}</ul>
        </Section>
      )}
      {eligible.length > 0 && (
        <div className="space-y-2 px-5 py-4">
          {signing ? (
            <StepUp
              actionHash={preview.action_hash}
              summary={`duyệt ${eligible.length} khoản, tổng ${vnd(preview.eligible_total_vnd)}`}
              onCancel={() => setSigning(false)}
              onProof={(proof) => {
                try {
                  setResult(core.bulkApprove(preview.preview_id, proof))
                } catch (e) {
                  setError(e instanceof core.ApiError ? e.message : 'Có lỗi')
                  setSigning(false)
                }
              }}
            />
          ) : (
            <Button variant="primary" className="w-full" onClick={() => setSigning(true)}>Xác thực và duyệt {eligible.length} khoản · {vnd(preview.eligible_total_vnd)}</Button>
          )}
          {error && <p role="alert" className="text-[13px] text-red">{error}</p>}
        </div>
      )}
    </>
  )
}

const ENTRY: Record<LedgerEntry['kind'], string> = { payment: 'Chi', escrow_hold: 'Đặt cọc', escrow_release: 'Giải ngân cọc', escrow_refund: 'Hoàn cọc' }

export function HistoryView({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const days = [...new Set(s.ledger.map((e) => e.at.slice(0, 10)))]
  const vendorOf = (e: LedgerEntry) => s.vendors.find((v) => v.vendor_id === s.accounts.find((a) => a.vendor_account_id === e.payee_account_id)?.vendor_id)?.name ?? ''
  return (
    <>
      <div className="grid grid-cols-2 gap-2 px-5 pt-5 pb-4">
        <Stat label="Số dư ví" value={vnd(s.balance_vnd)} />
        <Stat label="Đã chi hôm nay" value={millions(s.ledger.filter((e) => e.at.startsWith(s.today) && e.kind === 'payment').reduce((n, e) => n + e.amount_vnd, 0))} hint="không tính cọc" />
      </div>
      {days.length === 0 && <p className="px-5 text-sm text-muted">Chưa có khoản chi nào.</p>}
      {days.map((d) => (
        <Section key={d} title={dayLabel(d)}>
          <ul className="-mx-2">
            {s.ledger.filter((e) => e.at.startsWith(d)).map((e) => (
              <li key={e.entry_id}>
                <button disabled={!e.invoice_id} onClick={() => e.invoice_id && onPane({ kind: 'invoice', invoiceId: e.invoice_id })} className="flex w-full items-start gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover disabled:hover:bg-transparent">
                  <span className="w-11 shrink-0 pt-px text-xs text-muted tabular-nums">{shortTime(e.at)}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{ENTRY[e.kind]} · {vendorOf(e)}</span>
                    <span className="block truncate text-[12px] text-muted">{e.memo} · {e.rail_txn_id}</span>
                  </span>
                  <span className="text-right">
                    <span className={cn('block text-sm tabular-nums', e.kind === 'escrow_refund' && 'text-green')}>{e.kind === 'escrow_refund' ? '+' : e.kind === 'escrow_release' ? '' : '−'}{vnd(e.amount_vnd)}</span>
                    <span className="block text-[11.5px] text-muted tabular-nums">còn {millions(e.balance_after_vnd)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Section>
      ))}
      <div className="space-y-2 px-5 py-4">
        {s.ledger.length > 0 && <Button variant="outline" className="w-full" onClick={() => exportLedger(s, s.ledger[s.ledger.length - 1].at.slice(0, 10), s.today)}>Tải toàn bộ sổ chi (CSV)</Button>}
        <p className="text-xs text-muted">Sổ chỉ ghi thêm, không sửa. Giải ngân cọc không trừ ví vì tiền đã ra lúc đặt cọc.</p>
      </div>
    </>
  )
}

export function SummaryView({ onPane }: { onPane: (p: Pane) => void }) {
  const s = useSandbox()
  const d = core.dailySummary()
  const m = mandateOf(s)
  const suspended = s.suspensions.filter((x) => !x.lifted_at)
  return (
    <>
      <div className="grid grid-cols-2 gap-2 px-5 pt-5 pb-4">
        <Stat label="Tự chi theo quy tắc" value={`${d.auto_paid.count} khoản`} hint={vnd(d.auto_paid.total_vnd)} />
        <Stat label="Bạn duyệt và đã chi" value={`${d.paid_by_owner.count} khoản`} hint={vnd(d.paid_by_owner.total_vnd)} />
        <Stat label="Chờ bạn duyệt" value={`${d.pending.count} khoản`} hint={vnd(d.pending.total_vnd)} />
        <Stat label="Bị khóa" value={`${d.blocked_count} khoản`} hint={d.failed_payments.length ? `${d.failed_payments.length} khoản chi lỗi` : 'không có chi lỗi'} />
      </div>
      <Section title="Hạn mức tự chi hôm nay">
        <div className="h-2 overflow-hidden rounded-full bg-ground">
          <div className="h-full rounded-full bg-[#5f7fe0]" style={{ width: `${Math.min(100, (d.auto_paid_today_vnd / m.limits.per_day_vnd) * 100)}%` }} />
        </div>
        <p className="mt-1.5 text-[13px] text-muted tabular-nums">{vnd(d.auto_paid_today_vnd)} / {vnd(m.limits.per_day_vnd)}</p>
      </Section>
      {d.scheduled.length > 0 && (
        <Section title="Đã xếp lịch">
          <ul className="-mx-2">
            {d.scheduled.map((x) => {
              const inv = s.invoices.find((i) => i.invoice_id === x.invoice_id)!
              return (
                <li key={x.invoice_id}>
                  <button onClick={() => onPane({ kind: 'invoice', invoiceId: x.invoice_id })} className="flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
                    <span className="min-w-0 flex-1 truncate text-sm">{s.vendors.find((v) => v.vendor_id === inv.vendor_id)?.name}</span>
                    <span className="text-xs text-muted">{dayLabel(x.scheduled_for)}</span>
                    <span className="w-28 text-right text-sm tabular-nums">{vnd(x.amount_vnd)}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        </Section>
      )}
      {suspended.length > 0 && (
        <Section title="Đang tạm dừng tự chi">
          <p className="text-[13px] text-muted">{suspended.map((x) => s.vendors.find((v) => v.vendor_id === x.vendor_id)?.name).join(', ')}.</p>
          <Button variant="outline" size="sm" className="mt-2" onClick={() => onPane({ kind: 'mandate' })}>Xem trong quy tắc chi tiền</Button>
        </Section>
      )}
      <div className="px-5 py-4">
        <Button variant="outline" className="w-full" onClick={() => onPane({ kind: 'history' })}>Lịch sử chi tiền</Button>
      </div>
    </>
  )
}

const MODES: { id: Mandate['mode']; label: string; hint: string }[] = [
  { id: 'auto_pay', label: 'Tự chi trong hạn mức', hint: 'Hóa đơn xanh của nhà cung cấp trong danh sách được trả đúng hạn, không hỏi bạn.' },
  { id: 'ask_first', label: 'Hỏi trước khi chi', hint: 'Mọi khoản đều chờ bạn duyệt.' },
  { id: 'review_only', label: 'Chỉ đối soát', hint: 'PayMatch không phát lệnh chi; bạn tự trả bên ngoài.' },
]
const M = 1_000_000

export function MandateView() {
  const s = useSandbox()
  const m = mandateOf(s)
  const [draft, setDraft] = useState(() => ({ mode: m.mode, per_invoice: m.limits.per_invoice_vnd / M, per_day: m.limits.per_day_vnd / M, start: m.auto_pay_window.start, end: m.auto_pay_window.end, vendors: m.auto_pay_vendor_ids, bulk_max: (m.bulk_approvable[0]?.max_amount_vnd ?? 0) / M }))
  const [signing, setSigning] = useState<'mandate' | string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<number | null>(null)
  const next: Omit<Mandate, 'version' | 'signed_at'> = {
    mode: draft.mode,
    limits: { per_invoice_vnd: Math.round(draft.per_invoice * M), per_day_vnd: Math.round(draft.per_day * M) },
    auto_pay_vendor_ids: draft.vendors,
    channel_rules: m.channel_rules,
    bulk_approvable: m.bulk_approvable.map((r, i) => (i === 0 ? { ...r, max_amount_vnd: Math.round(draft.bulk_max * M) } : r)),
    auto_pay_window: { start: draft.start, end: draft.end },
  }
  const ceilingError =
    next.limits.per_invoice_vnd > s.platform.per_invoice_vnd || next.limits.per_day_vnd > s.platform.per_day_vnd
      ? `Không vượt trần MoMo: ${vnd(s.platform.per_invoice_vnd)} mỗi hóa đơn, ${vnd(s.platform.per_day_vnd)} mỗi ngày (Thông tư 53/2026).`
      : next.limits.per_invoice_vnd > next.limits.per_day_vnd
        ? 'Hạn mức mỗi hóa đơn không được lớn hơn hạn mức ngày.'
        : null
  const changed = JSON.stringify(next) !== JSON.stringify({ mode: m.mode, limits: m.limits, auto_pay_vendor_ids: m.auto_pay_vendor_ids, channel_rules: m.channel_rules, bulk_approvable: m.bulk_approvable, auto_pay_window: m.auto_pay_window })
  const set = <K extends keyof typeof draft>(k: K, v: (typeof draft)[K]) => {
    setDraft((d) => ({ ...d, [k]: v }))
    setSaved(null)
  }
  const sign = (fn: () => unknown) => {
    try {
      fn()
      setError(null)
    } catch (e) {
      setError(e instanceof core.ApiError ? e.message : 'Có lỗi')
    }
    setSigning(null)
  }
  const suspended = s.suspensions.filter((x) => !x.lifted_at)
  const input = 'h-9 w-full rounded-lg border border-line bg-surface px-2.5 text-sm tabular-nums'

  return (
    <>
      {suspended.length > 0 && (
        <Section title="Tự động hạ quyền: đang tạm dừng tự chi">
          <p className="mb-2 text-[13px] text-muted">Khi một hóa đơn của nhà cung cấp có dấu hiệu bất thường, PayMatch tự rút nhà cung cấp đó khỏi tự chi cho tới khi bạn mở lại.</p>
          <ul className="space-y-2">
            {suspended.map((x) => {
              const v = s.vendors.find((y) => y.vendor_id === x.vendor_id)!
              return (
                <li key={x.vendor_id} className="rounded-xl border border-line px-3 py-2.5 text-[13px]">
                  <p className="font-medium">{v.name}</p>
                  <p className="text-muted">{x.reason_codes.map(reasonLabel).join(' · ')} · từ {shortTime(x.suspended_at)}</p>
                  {signing === x.vendor_id ? (
                    <div className="mt-2"><StepUp actionHash={core.liftActionHash(x.vendor_id)} summary={`mở lại tự chi cho ${v.name}`} onCancel={() => setSigning(null)} onProof={(p) => sign(() => core.liftSuspension(x.vendor_id, p))} /></div>
                  ) : (
                    <Button size="sm" variant="outline" className="mt-2" onClick={() => setSigning(x.vendor_id)}>Mở lại tự chi</Button>
                  )}
                </li>
              )
            })}
          </ul>
        </Section>
      )}
      <Section title={`Phiên bản ${m.version} · ký ${shortTime(m.signed_at)}`}>
        <fieldset className="space-y-1.5">
          <legend className="sr-only">Chế độ</legend>
          {MODES.map((x) => (
            <label key={x.id} className={cn('relative flex cursor-pointer gap-2.5 rounded-xl border px-3 py-2', draft.mode === x.id ? 'border-ink bg-hover' : 'border-line')}>
              <input type="radio" name="mode" checked={draft.mode === x.id} onChange={() => set('mode', x.id)} className="mt-1" />
              <span className="text-[13px]"><span className="block font-medium">{x.label}</span><span className="text-muted">{x.hint}</span></span>
            </label>
          ))}
        </fieldset>
        <div className="mt-3 grid grid-cols-2 gap-2 text-[13px]">
          <label><span className="text-xs text-muted">Mỗi hóa đơn (triệu)</span><input type="number" min={0} step={0.5} value={draft.per_invoice} onChange={(e) => set('per_invoice', Number(e.target.value))} className={input} /></label>
          <label><span className="text-xs text-muted">Mỗi ngày (triệu)</span><input type="number" min={0} step={1} value={draft.per_day} onChange={(e) => set('per_day', Number(e.target.value))} className={input} /></label>
          <label><span className="text-xs text-muted">Tự chi từ</span><input type="time" value={draft.start} onChange={(e) => set('start', e.target.value)} className={input} /></label>
          <label><span className="text-xs text-muted">đến</span><input type="time" value={draft.end} onChange={(e) => set('end', e.target.value)} className={input} /></label>
          <label className="col-span-2"><span className="text-xs text-muted">Duyệt hàng loạt hóa đơn ảnh/PDF dưới (triệu)</span><input type="number" min={0} step={0.5} value={draft.bulk_max} onChange={(e) => set('bulk_max', Number(e.target.value))} className={input} /></label>
        </div>
        {ceilingError && <p role="alert" className="mt-2 text-[13px] text-red">{ceilingError}</p>}
      </Section>
      <Section title="Nhà cung cấp được tự chi">
        <ul className="space-y-1">
          {s.vendors.map((v) => (
            <li key={v.vendor_id}>
              <label className="flex items-center gap-2.5 text-[13px]">
                <input type="checkbox" checked={draft.vendors.includes(v.vendor_id)} onChange={(e) => set('vendors', e.target.checked ? [...draft.vendors, v.vendor_id] : draft.vendors.filter((x) => x !== v.vendor_id))} />
                {v.name}
                {suspended.some((x) => x.vendor_id === v.vendor_id) && <span className="text-xs text-amber">tạm dừng</span>}
              </label>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-muted">Phần mềm luôn trả bằng thẻ ảo dùng một lần. Lý do mức đỏ không bao giờ được duyệt hàng loạt.</p>
      </Section>
      <div className="space-y-2 px-5 py-4">
        {signing === 'mandate' ? (
          <StepUp actionHash={core.mandateActionHash(next)} summary={`ký quy tắc chi tiền v${m.version + 1}`} onCancel={() => setSigning(null)} onProof={(p) => sign(() => setSaved(core.updateMandate(next, p).version))} />
        ) : (
          <Button variant="primary" className="w-full" disabled={!changed || !!ceilingError} onClick={() => setSigning('mandate')}>Xác thực và lưu phiên bản {m.version + 1}</Button>
        )}
        {saved && <p role="status" className="text-[13px] text-green">Đã lưu phiên bản {saved}. Payment Gate dùng ngay cho các lệnh chi tiếp theo.</p>}
        {error && <p role="alert" className="text-[13px] text-red">{error}</p>}
      </div>
    </>
  )
}
