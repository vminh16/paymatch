import { Check } from 'lucide-react'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { getInvoice, listStores, type ApiInvoiceSummary } from '../api/invoices'
import { getMe } from '../api/auth'
import { ApiError } from '../api/http'
import { operationMessage, uncertainWrite } from '../api/operation-errors'
import { useApprovalQueue, useMandateData } from '../api/operation-queries'
import { getVendors, createBatch, previewBatch, previewOperation, signMandate, liftSuspension, type Batch, type BatchPreview, type ExclusionCode, type Mandate, type MandatePayload, type PlatformLimits, type Vendor, type Suspension } from '../api/operations'
import { readSession } from '../lib/session'
import { reasonLabel, STATUS_LABEL } from '../labels'
import { cn } from '../lib/cn'
import { dayLabel, millions, shortTime, vnd } from '../lib/format'
import * as core from '../sandbox/core'
import type { LedgerEntry } from '../sandbox/model'
import { mandateOf } from '../sandbox/state'
import { useSandbox } from '../sandbox/view'
import type { Pane } from './RightPane'
import { Section, Stat } from './RightPane'
import { exportLedger } from './Reports'
import { RealStepUp } from './StepUp'
import { ActionFeedback } from './ui/action-feedback'
import { Button } from './ui/button'

const suspensionKey = (s: Suspension) => `${s.vendor_id}:${s.suspended_at}`

const restoreFocus = (id: string) => window.requestAnimationFrame(() => document.getElementById(id)?.focus())

const EXCLUDED: Record<ExclusionCode, string> = {
  NOT_BULK_APPROVABLE: 'Không đủ điều kiện duyệt hàng loạt theo quy tắc hiện tại',
  VERIFICATION_REQUIRED: 'Cần gọi xác minh trước',
  GATE_DENIED: 'Payment Gate chặn',
  INTENT_HASH_MISMATCH: 'Hóa đơn vừa thay đổi',
  INVALID_STATE: 'Hóa đơn không còn ở trạng thái được duyệt',
}

export function OperationError({ error, retry, preview = false, write = false }: { error: unknown; retry: () => unknown; preview?: boolean; write?: boolean }) {
  const message = operationMessage(error, write ? 'write' : 'read')
  return <div className="space-y-2 p-5"><p role="alert" className="text-sm text-red">{message}</p><Button variant="outline" onClick={() => retry()}>{preview ? 'Lấy bản xem trước mới' : 'Tải lại dữ liệu'}</Button></div>
}

export function BulkEntry({ onOpen }: { onOpen: () => void }) {
  const queue = useApprovalQueue(true)
  if (readSession()?.user.role !== 'owner') return null
  const count = queue.data?.groups.reduce((n, g) => n + g.bulk_approvable_count, 0) ?? 0
  return <Button variant="outline" className="m-2" disabled={queue.isFetching || !!queue.error || count === 0} onClick={onOpen}>Xem trước duyệt hàng loạt{count > 0 ? ` · ${count} khoản đủ điều kiện` : ''}</Button>
}

type BulkSnapshot = BatchPreview & { invoices: ApiInvoiceSummary[]; truncated: boolean }
type BulkOutcome = { pending: boolean; result: Batch | null; error: unknown; snapshot: BulkSnapshot | null }
const emptyBulkOutcome: BulkOutcome = { pending: false, result: null, error: null, snapshot: null }

export function BulkView({ onPane }: { onPane: (p: Pane) => void }) {
  const queue = useApprovalQueue(true)
  const owner = readSession()?.user.role === 'owner'
  const vendors = useQuery({ queryKey: ['vendors'], queryFn: getVendors, enabled: owner, retry: false })
  const stores = useQuery({ queryKey: ['stores'], queryFn: listStores, enabled: owner, retry: false })
  const qc = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)
  const [checkedInvoices, setCheckedInvoices] = useState<ApiInvoiceSummary[] | null>(null)
  const [checkError, setCheckError] = useState<unknown>(null)
  const [checking, setChecking] = useState(false)
  // An unused preview is renewed on reopen; pending and confirmed outcomes outlive the pane.
  const [scope] = useState(() => crypto.randomUUID())
  const [generation, setGeneration] = useState(0)
  const [signing, setSigning] = useState(false)
  const outcomeKey = ['bulk-outcome', readSession()?.user.user_id]
  const { data: outcome = emptyBulkOutcome } = useQuery<BulkOutcome>({ queryKey: outcomeKey, queryFn: skipToken, initialData: emptyBulkOutcome, enabled: false, gcTime: Infinity })
  const { result, error } = outcome
  const updateOutcome = (value: Partial<BulkOutcome>) => qc.setQueryData<BulkOutcome>(outcomeKey, (old) => ({ ...old ?? emptyBulkOutcome, ...value }))
  const locked = useRef(false)
  const ids = [...new Set(queue.data?.groups.flatMap((g) => g.invoices.filter((i) => i.status === 'pending_approval').map((i) => i.invoice_id)) ?? [])]
  const preview = useQuery({
    queryKey: ['batch-preview', scope, generation],
    queryFn: async () => ({
      ...await previewBatch(ids.slice(0, 200)),
      invoices: queue.data!.groups.flatMap((g) => g.invoices),
      truncated: ids.length > 200,
    }),
    enabled: readSession()?.user.role === 'owner' && !!queue.data && !queue.isFetching && !queue.error && ids.length > 0 && !result && !error && !outcome.pending && !refreshing,
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
  if (readSession()?.user.role !== 'owner') return <p className="p-5 text-sm text-muted">Chỉ chủ chuỗi được duyệt hàng loạt.</p>
  const refresh = async () => {
    if (qc.getQueryData<BulkOutcome>(outcomeKey)?.pending) return
    setRefreshing(true)
    setCheckedInvoices(null)
    setSigning(false)
    updateOutcome(emptyBulkOutcome)
    await queue.refetch()
    setGeneration((n) => n + 1)
    setRefreshing(false)
  }
  if (outcome.pending && !signing) return <p role="status" className="p-5">Đang gửi duyệt. Vui lòng chờ kết quả từ máy chủ.</p>
  const snapshot = outcome.snapshot ?? preview.data
  if (error && uncertainWrite(error)) return <div className="space-y-3 p-5">
    <ActionFeedback message={operationMessage(error)} />
    {checkedInvoices ? <><p role="status">Đã tải lại hàng chờ và trạng thái hóa đơn từ máy chủ. Trạng thái duyệt chưa xác nhận đã chi tiền.</p>
      <ul>{checkedInvoices.map((i) => <li key={i.invoice_id}><Button variant="outline" onClick={() => onPane({ kind: 'invoice', invoiceId: i.invoice_id })}>Hóa đơn {i.symbol} / {i.number ?? i.invoice_id} · {STATUS_LABEL[i.status]}</Button></li>)}</ul>
      <Button variant="outline" onClick={() => refresh()}>Lấy bản xem trước mới</Button></> :
      <Button variant="outline" disabled={checking} onClick={async () => {
        setChecking(true)
        setCheckError(null)
        try {
          const checked = await queue.refetch()
          if (checked.error) throw checked.error
          const invoices = await Promise.all(outcome.snapshot!.items.filter((i) => i.eligible).map((i) => getInvoice(i.invoice_id)))
          setCheckedInvoices(invoices)
        } catch (e) {
          setCheckError(e)
        } finally {
          setChecking(false)
        }
      }}>{checking ? 'Đang kiểm tra…' : 'Kiểm tra kết quả'}</Button>}
    {!!checkError && <ActionFeedback message={operationMessage(checkError, 'read')} />}
  </div>
  if (error || (!result && (queue.error || preview.error))) return <OperationError preview write={!!error} error={error ?? queue.error ?? preview.error} retry={refresh} />
  if (!result && (refreshing || queue.isPending || (ids.length > 0 && preview.isPending))) return <p role="status" className="p-5 text-sm text-muted">Đang tải bản xem trước…</p>
  if (!ids.length && !result) return <p className="p-5 text-sm text-muted">Không có hóa đơn chờ duyệt hàng loạt.</p>
  return <BulkContent preview={snapshot!} result={result} invoices={snapshot!.invoices} vendors={vendors.data ?? []} stores={stores.data ?? []} truncated={snapshot!.truncated} signing={signing} onSigning={setSigning} onPane={onPane} onRefresh={refresh} onProof={async (proof) => {
    if (locked.current || qc.getQueryData<BulkOutcome>(outcomeKey)?.pending) return
    locked.current = true
    updateOutcome({ pending: true, snapshot: preview.data! })
    try {
      updateOutcome({ result: await createBatch(preview.data!.preview_id, proof), pending: false })
    } catch (e) {
      updateOutcome({ error: e, pending: false })
      setSigning(false)
    } finally {
      await Promise.all(['invoice', 'invoices', 'approval-queue', 'notifications'].map((key) => qc.invalidateQueries({ queryKey: [key] })))
      locked.current = false
    }
  }} />
}

function BulkContent({ preview, result, invoices, vendors, stores, truncated, signing, onSigning, onPane, onRefresh, onProof }: {
  preview: BatchPreview; result: Batch | null; invoices: ApiInvoiceSummary[]; vendors: Vendor[]; stores: { store_id: string; name: string }[]; truncated: boolean; signing: boolean
  onSigning: (value: boolean) => void; onPane: (p: Pane) => void; onRefresh: () => unknown; onProof: (proof: string) => Promise<void>
}) {
  const triggerId = useId()
  const eligible = preview.items.filter((i) => i.eligible)
  const excluded = preview.items.filter((i) => !i.eligible)
  const row = (id: string, note: string) => {
    const invoice = invoices.find((i) => i.invoice_id === id)
    const vendor = vendors.find((v) => v.vendor_id === invoice?.vendor_id)?.name ?? invoice?.vendor_name ?? 'Người bán chưa có trong danh bạ'
    const store = stores.find((s) => s.store_id === invoice?.store_id)?.name ?? (invoice?.store_id ? 'Chưa tải được tên quán' : 'Chưa gắn quán')
    return (
    <li key={id}>
      <button onClick={() => onPane({ kind: 'invoice', invoiceId: id })} className="flex w-full items-start gap-3 rounded-xl px-2 py-2 text-left hover:bg-hover">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{vendor}</span>
          <span className="block text-[13px] text-muted">{invoice?.symbol} / {invoice?.number} · {store}</span>
          <span className="block text-[13px] text-muted">{invoice?.reason_codes?.map(reasonLabel).join(' · ')}</span>
          <span className="block text-[13px] text-muted">{note}</span>
        </span>
        <span className="text-sm tabular-nums">{vnd(preview.items.find((i) => i.invoice_id === id)?.amount_vnd ?? null)}</span>
      </button>
    </li>
  )}
  const approvedCount = result?.items.filter((i) => i.result === 'approved').length ?? 0
  if (result) return (
    <Section title="Kết quả">
      <p className="mb-2 text-xs text-muted">{result.created_at ? `Kết quả lúc ${new Date(result.created_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })} (giờ VN)` : 'Máy chủ chưa cung cấp thời điểm duyệt.'}</p>
      <p role="status" className="mb-2 flex items-center gap-2 text-sm font-medium">
        {approvedCount > 0 ? <><Check size={16} aria-hidden />Đã duyệt {approvedCount} khoản trong một lần xác thực</> : 'Không có khoản nào được duyệt.'}
      </p>
      <p className="mb-3 text-[13px] text-muted">Đây là kết quả duyệt, chưa xác nhận đã chi tiền. Payment Gate kiểm lại từng khoản lúc chi.</p>
      <ul className="-mx-2">{result.items.map((i) => row(i.invoice_id, i.result === 'approved' ? 'Đã duyệt' : i.excluded_reason ? EXCLUDED[i.excluded_reason] : 'Bị loại; máy chủ chưa cung cấp lý do'))}</ul>
      <Button variant="outline" onClick={() => onRefresh()}>Lấy bản xem trước mới</Button>
    </Section>
  )

  return <>
    {truncated && <p role="status" className="p-5 text-sm">Chỉ xem trước 200 hóa đơn chờ đầu tiên. Các khoản còn lại chưa được đưa vào lô.</p>}
    <Section title={`Được duyệt một lần · quy tắc chi tiền v${preview.mandate_version}`}>
      <p className="mb-2 text-[13px] text-muted">Hết hạn: {new Date(preview.expires_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })} (giờ VN). Tổng đủ điều kiện: {vnd(preview.eligible_total_vnd)}.</p>
      {eligible.length ? <ul className="-mx-2">{eligible.map((i) => row(i.invoice_id, 'Đủ điều kiện theo bản xem trước'))}</ul> : <p className="text-sm text-muted">Không có khoản nào đủ điều kiện.</p>}
    </Section>
    {!!excluded.length && <Section title="Không đưa vào lô này"><ul className="-mx-2">{excluded.map((i) => row(i.invoice_id, i.excluded_reason ? EXCLUDED[i.excluded_reason] : 'Bị loại; máy chủ chưa cung cấp lý do'))}</ul></Section>}
    <div className="space-y-2 px-5 py-4">{eligible.length > 0 && (signing ? <RealStepUp actionHash={preview.action_hash} summary={`duyệt ${eligible.length} khoản, tổng ${vnd(preview.eligible_total_vnd)}`} onCancel={() => { onSigning(false); restoreFocus(triggerId) }} onProof={onProof} /> : <Button id={triggerId} variant="primary" className="w-full" onClick={() => onSigning(true)}>Xác thực và duyệt {eligible.length} khoản · {vnd(preview.eligible_total_vnd)}</Button>)}<Button variant="outline" disabled={signing} onClick={() => onRefresh()}>Lấy bản xem trước mới</Button></div>
  </>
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
          {readSession()?.user.role !== 'store_manager' && <Button variant="outline" size="sm" className="mt-2" onClick={() => onPane({ kind: 'mandate' })}>Xem trong quy tắc chi tiền</Button>}
        </Section>
      )}
      <div className="px-5 py-4">
        <Button variant="outline" className="w-full" onClick={() => onPane({ kind: 'history' })}>Lịch sử chi tiền</Button>
      </div>
    </>
  )
}

const MODES: { id: Mandate['mode']; label: string; hint: string }[] = [
  { id: 'auto_pay', label: 'Tự chi trong hạn mức', hint: 'Hóa đơn xanh của nhà cung cấp trong danh sách có thể được tự chi nếu đủ điều kiện. Payment Gate kiểm lại trước khi chi.' },
  { id: 'ask_first', label: 'Hỏi trước khi chi', hint: 'Mọi khoản đều chờ bạn duyệt.' },
  { id: 'review_only', label: 'Chỉ đối soát', hint: 'PayMatch không phát lệnh chi; bạn tự trả bên ngoài.' },
]
const M = 1_000_000
const limitVnd = (text: string) => {
  if (!/^\d+(?:[.,]\d{1,6})?$/.test(text)) return null
  const [whole, fraction = ''] = text.replace(',', '.').split('.')
  const value = Number(whole + fraction.padEnd(6, '0'))
  return Number.isSafeInteger(value) ? value : null
}

export function MandateView() {
  const data = useMandateData()
  const session = readSession()
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: () => getMe(session!), enabled: session?.user.role === 'owner', retry: false })
  if (!data.enabled) return null
  const readError = data.error ?? me.error
  const ready = data.mandate !== undefined && data.platform && data.vendors && data.suspensions && (session?.user.role !== 'owner' || me.data)
  if (readError && !ready) return <OperationError error={data.error ?? me.error} retry={() => { data.refetch(); me.refetch() }} />
  if (data.loading || (session?.user.role === 'owner' && me.isPending)) return <p role="status" className="p-5 text-sm text-muted">Đang tải quy tắc chi tiền…</p>
  const refresh = () => Promise.all(['mandate', 'auto-pay-suspensions', 'invoices', 'invoice', 'approval-queue', 'notifications'].map((key) => qc.invalidateQueries({ queryKey: [key] })))
  return <>
    <MandateContent mandate={data.mandate!} platform={data.platform!} vendors={data.vendors!} suspensions={data.suspensions!} owner={session?.user.role === 'owner'} readError={readError}
      onPreview={(action, id, payload) => previewOperation(action, id ?? me.data!.tenant.tenant_id, payload)}
      onSave={async (payload, proof) => {
        try {
          return await signMandate(payload, proof)
        } finally {
          await refresh()
        }
      }}
      onLift={async (id, proof) => {
        try {
          await liftSuspension(id, proof)
        } finally {
          await refresh()
        }
      }} onReload={() => { data.refetch(); me.refetch() }} />
  </>
}

const channelLabel = (rule: MandatePayload['channel_rules'][number]) =>
  `${{ goods: 'Hàng hóa', utility: 'Điện nước', software: 'Phần mềm' }[rule.invoice_type]} · ${{ bank_transfer: 'Chuyển khoản', virtual_card: 'Thẻ ảo', escrow: 'Cọc tạm giữ' }[rule.channel]}`

function ChannelRules({ rules }: { rules: MandatePayload['channel_rules'] }) {
  const software = rules.filter((r) => r.invoice_type === 'software')
  return <div className="space-y-1 text-sm">
    {rules.length ? rules.map((r, i) => <p key={i}>{channelLabel(r)}</p>) : <p>Chưa có quy tắc kênh thanh toán.</p>}
    {!!software.length && software.every((r) => r.channel === 'virtual_card') && <p>Phần mềm chỉ thanh toán bằng thẻ ảo.</p>}
  </div>
}

export function MandateDetails({ mandate, platform, vendors, suspensions }: { mandate: Mandate | null; platform: PlatformLimits; vendors: Vendor[]; suspensions: Suspension[] }) {
  return <dl className="mx-1 mt-1 divide-y divide-line rounded-xl border border-line">
    {([
      ['Chế độ', mandate ? MODES.find((x) => x.id === mandate.mode)!.label : 'Chưa ký · Chỉ đối soát'],
      ['Phiên bản', mandate ? String(mandate.version) : 'Chưa có'],
      ['Trần MoMo', `${vnd(platform.auto_pay_per_invoice_vnd)} mỗi hóa đơn, ${vnd(platform.auto_pay_per_day_vnd)} mỗi ngày`],
      ...(mandate ? [
        ['Hạn mức mỗi hóa đơn', vnd(mandate.limits.per_invoice_vnd)], ['Hạn mức mỗi ngày', vnd(mandate.limits.per_day_vnd)],
        ['Kênh thanh toán', mandate.channel_rules.map(channelLabel).join('; ') || 'Chưa có quy tắc kênh thanh toán'],
        ['Khung giờ tự chi', `${mandate.auto_pay_window.start}–${mandate.auto_pay_window.end} (giờ Việt Nam)`],
        ['Nhà cung cấp được tự chi', mandate.auto_pay_vendor_ids.map((id) => vendors.find((v) => v.vendor_id === id)?.name ?? id).join(', ') || 'Không có'],
        ['Duyệt hàng loạt', mandate.bulk_approvable.map((r) => `${r.reason_codes.map(reasonLabel).join(', ')}: tối đa ${vnd(r.max_amount_vnd)}`).join('; ') || 'Không có quy tắc bổ sung'],
      ] : []),
      ['Tạm dừng tự chi', suspensions.map((x) => `${vendors.find((v) => v.vendor_id === x.vendor_id)?.name ?? x.vendor_id}: ${x.reason_codes.map(reasonLabel).join(', ')}`).join('; ') || 'Không có'],
    ] as [string, string][]).map(([label, value]) => <div key={label} className="flex flex-col gap-0.5 px-3 py-2.5"><dt className="text-xs text-muted">{label}</dt><dd className="text-sm font-medium">{value}</dd></div>)}
  </dl>
}

function MandateContent({ mandate, platform, vendors, suspensions, owner, readError, onPreview, onSave, onLift, onReload }: {
  mandate: Mandate | null; platform: PlatformLimits; vendors: Vendor[]; suspensions: Suspension[]; owner: boolean; readError: unknown
  onPreview: (action: 'sign_mandate' | 'lift_auto_pay_suspension', id: string | null, payload: MandatePayload | Record<string, never>) => Promise<{ action_hash: string }>
  onSave: (payload: MandatePayload, proof: string) => Promise<Mandate>; onLift: (id: string, proof: string) => Promise<void>; onReload: () => unknown
}) {
  const [m, setBaseline] = useState<MandatePayload & { version: number; signed: { at: string } }>(() => mandate ?? { version: 0, mode: 'review_only', limits: { per_invoice_vnd: 0, per_day_vnd: 0 }, auto_pay_vendor_ids: [], channel_rules: [], bulk_approvable: [], auto_pay_window: { start: '', end: '' }, signed: { at: '' } })
  const draftOf = (m: MandatePayload) => ({ mode: m.mode, per_invoice: String(m.limits.per_invoice_vnd / M), per_day: String(m.limits.per_day_vnd / M), start: m.auto_pay_window.start, end: m.auto_pay_window.end, vendors: m.auto_pay_vendor_ids, bulk_max: String((m.bulk_approvable[0]?.max_amount_vnd ?? 0) / M) })
  const [draft, setDraft] = useState(() => draftOf(m))
  const triggerPrefix = useId()
  const cancel = (id: string) => { setSigning(null); restoreFocus(triggerPrefix + id) }
  const [signing, setSigning] = useState<{ id: string; hash: string; payload: MandatePayload; suspension?: Suspension } | null>(null)
  const [busy, setBusy] = useState(false)
  const locked = useRef(false)
  const [error, setError] = useState<{ id: string; message: string; eventKey?: string } | null>(null)
  const [saved, setSaved] = useState<number | null>(null)
  const [lifted, setLifted] = useState<Suspension[]>([])
  const [actionSuspensions, setActionSuspensions] = useState<Suspension[]>([])
  const next: MandatePayload = {
    mode: draft.mode,
    limits: { per_invoice_vnd: limitVnd(draft.per_invoice)!, per_day_vnd: limitVnd(draft.per_day)! },
    auto_pay_vendor_ids: [...draft.vendors].sort(),
    channel_rules: m.channel_rules,
    bulk_approvable: m.bulk_approvable.map((r, i) => (i === 0 ? { ...r, max_amount_vnd: limitVnd(draft.bulk_max)! } : r)),
    auto_pay_window: { start: draft.start, end: draft.end },
  }
  const ceilingError =
    [draft.per_invoice, draft.per_day, ...(m.bulk_approvable.length ? [draft.bulk_max] : [])].some((v) => limitVnd(v) === null)
      ? `Nhập hạn mức hợp lệ (triệu đồng), dùng dấu phẩy hoặc dấu chấm cho phần thập phân. Muốn đặt 0, hãy nhập 0. Số tiền tối đa ${vnd(Number.MAX_SAFE_INTEGER)}.`
      : next.limits.per_invoice_vnd > platform.auto_pay_per_invoice_vnd || next.limits.per_day_vnd > platform.auto_pay_per_day_vnd
      ? `Không vượt trần MoMo: ${vnd(platform.auto_pay_per_invoice_vnd)} mỗi hóa đơn, ${vnd(platform.auto_pay_per_day_vnd)} mỗi ngày.`
      : next.limits.per_invoice_vnd > next.limits.per_day_vnd
        ? 'Hạn mức mỗi hóa đơn không được lớn hơn hạn mức ngày.'
        : null
  const newerVersion = (mandate?.version ?? 0) > m.version
  const current = useRef({ readError, newerVersion })
  useLayoutEffect(() => { current.current = { readError, newerVersion } }, [readError, newerVersion])
  const changed = JSON.stringify(next) !== JSON.stringify({ mode: m.mode, limits: m.limits, auto_pay_vendor_ids: [...m.auto_pay_vendor_ids].sort(), channel_rules: m.channel_rules, bulk_approvable: m.bulk_approvable, auto_pay_window: m.auto_pay_window })
  const set = <K extends keyof typeof draft>(k: K, v: (typeof draft)[K]) => {
    setDraft((d) => ({ ...d, [k]: v }))
    setSaved(null)
    if (error?.id === 'mandate') setError(null)
  }
  const begin = async (id: string) => {
    if (locked.current) return
    locked.current = true
    setBusy(true)
    setError(null)
    const suspension = suspensions.find((x) => x.vendor_id === id && !x.lifted_at)
    if (suspension) setActionSuspensions((rows) => [...rows.filter((x) => x.vendor_id !== id), suspension])
    try {
      const preview = await onPreview(id === 'mandate' ? 'sign_mandate' : 'lift_auto_pay_suspension', id === 'mandate' ? null : id, id === 'mandate' ? next : {})
      setSigning({ id, hash: preview.action_hash, payload: next, suspension })
    } catch (e) {
      setError({ id, message: operationMessage(e, 'read'), eventKey: suspension && suspensionKey(suspension) })
    } finally {
      locked.current = false
      setBusy(false)
    }
  }
  const sign = async (proof: string) => {
    if (!signing || locked.current) return
    locked.current = true
    setBusy(true)
    let sent = false
    try {
      if (current.current.readError) throw current.current.readError
      if (current.current.newerVersion) throw new ApiError(409, 'MANDATE_CHANGED', '')
      sent = true
      if (signing.id === 'mandate') {
        const result = await onSave(signing.payload, proof)
        setBaseline(result)
        setSaved(result.version)
      } else {
        await onLift(signing.id, proof)
        const suspension = signing.suspension
        if (suspension) setLifted((rows) => [...rows.filter((x) => x.vendor_id !== signing.id), suspension])
      }
      setError(null)
    } catch (e) {
      setError({ id: signing.id, message: operationMessage(e, sent ? 'write' : 'read'), eventKey: signing.suspension && suspensionKey(signing.suspension) })
    } finally {
      setSigning(null)
      locked.current = false
      setBusy(false)
    }
  }
  const suspended = suspensions.filter((x) => !x.lifted_at)
  const suspensionRows = [
    ...suspended,
    ...actionSuspensions.filter((x) => !suspended.some((s) => s.vendor_id === x.vendor_id)),
  ].filter((x) => suspended.some((s) => s.vendor_id === x.vendor_id) || lifted.some((s) => suspensionKey(s) === suspensionKey(x)) || error?.id === x.vendor_id)
  if (!owner) return <div className="p-5"><MandateDetails mandate={mandate} platform={platform} vendors={vendors} suspensions={suspended} /></div>
  const input = 'h-9 w-full rounded-lg border border-line bg-surface px-2.5 text-sm tabular-nums'

  return (
    <>
      {suspensionRows.length > 0 && (
        <Section title="Tự động hạ quyền và mở lại tự chi">
          <p className="mb-2 text-[13px] text-muted">Các lần tạm dừng tự chi và kết quả mở lại được hiển thị dưới đây. Chủ chuỗi cần xác thực để gỡ tạm dừng.</p>
          <ul className="space-y-2">
            {suspensionRows.map((x) => {
              const v = vendors.find((y) => y.vendor_id === x.vendor_id) ?? { name: x.vendor_id }
              return (
                <li key={x.vendor_id} className="rounded-xl border border-line px-3 py-2.5 text-[13px]">
                  <p className="font-medium">{v.name}</p>
                  <p className="text-muted">{x.reason_codes.map(reasonLabel).join(' · ')} · từ {new Date(x.suspended_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })} (giờ VN)</p>
                  {lifted.some((s) => suspensionKey(s) === suspensionKey(x)) ? <ActionFeedback success message={`Đã mở lại tự chi cho ${v.name}.`} /> : signing?.id === x.vendor_id ? (
                    <div className="mt-2"><RealStepUp actionHash={signing.hash} summary={`mở lại tự chi cho ${v.name}`} onCancel={() => cancel(x.vendor_id)} onProof={sign} /></div>
                  ) : (
                    <Button id={triggerPrefix + x.vendor_id} size="sm" variant="outline" className="mt-2" disabled={busy || !!signing || lifted.some((s) => suspensionKey(s) === suspensionKey(x))} onClick={() => begin(x.vendor_id)}>Mở lại tự chi</Button>
                  )}
                  {error?.id === x.vendor_id && error.eventKey === suspensionKey(x) && <ActionFeedback message={error.message} />}
                </li>
              )
            })}
          </ul>
        </Section>
      )}
      <Section title={mandate ? `Phiên bản ${mandate.version} · ký ${shortTime(mandate.signed.at)}` : 'Chưa ký · Chỉ đối soát'}>
        {!mandate && <p className="mb-2 text-sm text-muted">Chưa có quy tắc đã ký. Chọn khung giờ tự chi và kiểm tra các trường trước khi ký phiên bản đầu tiên.</p>}
        <p className="mb-2 text-xs text-muted">Trần MoMo: {vnd(platform.auto_pay_per_invoice_vnd)} mỗi hóa đơn, {vnd(platform.auto_pay_per_day_vnd)} mỗi ngày.</p>
        <fieldset disabled={busy || !!signing}>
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
            <label><span className="text-xs text-muted">Mỗi hóa đơn (triệu)</span><input type="text" inputMode="decimal" aria-label="Mỗi hóa đơn (triệu)" value={draft.per_invoice} onChange={(e) => set('per_invoice', e.target.value)} className={input} />{limitVnd(draft.per_invoice) !== null && <span className="block text-xs text-muted">Sẽ ký: {vnd(limitVnd(draft.per_invoice))}</span>}</label>
            <label><span className="text-xs text-muted">Mỗi ngày (triệu)</span><input type="text" inputMode="decimal" aria-label="Mỗi ngày (triệu)" value={draft.per_day} onChange={(e) => set('per_day', e.target.value)} className={input} />{limitVnd(draft.per_day) !== null && <span className="block text-xs text-muted">Sẽ ký: {vnd(limitVnd(draft.per_day))}</span>}</label>
            <label><span className="text-xs text-muted">Tự chi từ (giờ VN)</span><input type="time" value={draft.start} onChange={(e) => set('start', e.target.value)} className={input} /></label>
            <label><span className="text-xs text-muted">đến</span><input type="time" value={draft.end} onChange={(e) => set('end', e.target.value)} className={input} /></label>
            {m.bulk_approvable.length > 0 && <label className="col-span-2"><span className="text-xs text-muted">Quy tắc duyệt hàng loạt đầu tiên (triệu)</span><input type="text" inputMode="decimal" aria-label="Quy tắc duyệt hàng loạt đầu tiên (triệu)" value={draft.bulk_max} onChange={(e) => set('bulk_max', e.target.value)} className={input} />{limitVnd(draft.bulk_max) !== null && <span className="block text-xs text-muted">Sẽ ký: {vnd(limitVnd(draft.bulk_max))}</span>}</label>}
          </div>
        </fieldset>
        {m.bulk_approvable.map((r, i) => <p key={i} className="mt-2 text-xs text-muted">Quy tắc {i + 1}: {r.reason_codes.map(reasonLabel).join(', ')} · tối đa {vnd(i === 0 ? next.bulk_approvable[0].max_amount_vnd : r.max_amount_vnd)}</p>)}
        {!m.bulk_approvable.length && <p className="mt-2 text-xs text-muted">Không có quy tắc bổ sung cho hóa đơn vàng.</p>}
        {ceilingError && <p role="alert" className="mt-2 text-[13px] text-red">{ceilingError}</p>}
      </Section>
      <Section title="Kênh thanh toán sẽ ký (chỉ đọc)"><ChannelRules rules={m.channel_rules} /></Section>
      <Section title="Nhà cung cấp được tự chi">
        <fieldset disabled={busy || !!signing}><ul className="space-y-1">
          {vendors.map((v) => (
            <li key={v.vendor_id}>
              <label className="flex items-center gap-2.5 text-[13px]">
                <input type="checkbox" checked={draft.vendors.includes(v.vendor_id)} onChange={(e) => set('vendors', e.target.checked ? [...draft.vendors, v.vendor_id] : draft.vendors.filter((x) => x !== v.vendor_id))} />
                {v.name}
                {suspended.some((x) => x.vendor_id === v.vendor_id) && <span className="text-xs text-amber">tạm dừng</span>}
              </label>
            </li>
          ))}
        </ul></fieldset>
        {!vendors.length && <p className="text-sm text-muted">Chưa có nhà cung cấp.</p>}
        <p className="mt-2 text-xs text-muted">Hóa đơn xanh sạch được duyệt hàng loạt khi quy tắc cho phép chi. Hóa đơn vàng phải khớp toàn bộ mã lý do trong cùng một quy tắc và không vượt hạn mức. Khoản đỏ, cần xác minh hoặc qua cọc không được duyệt hàng loạt.</p>
      </Section>
      <div className="space-y-2 px-5 py-4">
        {!!readError && <><p role="alert">{operationMessage(readError, 'read')} Bản nháp được giữ lại; tải lại dữ liệu trước khi ký.</p><Button variant="outline" onClick={onReload}>Tải lại dữ liệu</Button></>}
        {newerVersion && <div className="space-y-2"><p role="alert">Quy tắc chi tiền đã có phiên bản mới. Bản nháp được giữ lại; hãy kiểm tra quy tắc mới trước khi xác thực lại.</p>
          <MandateDetails mandate={mandate} platform={platform} vendors={vendors} suspensions={suspended} />
          <Button variant="outline" disabled={busy || !!signing} onClick={() => { setBaseline(mandate!); setDraft(draftOf(mandate!)); setSaved(null); setError(null) }}>Bỏ bản nháp và dùng phiên bản {mandate!.version}</Button>
        </div>}
        {signing?.id === 'mandate' ? (
          <RealStepUp actionHash={signing.hash} summary={`ký quy tắc chi tiền v${m.version + 1}`} onCancel={() => cancel('mandate')} onProof={sign} />
        ) : (
          <Button id={triggerPrefix + 'mandate'} variant="primary" className="w-full" disabled={!!readError || newerVersion || busy || !!signing || (!!mandate && !changed) || !!ceilingError || !draft.start || !draft.end} onClick={() => begin('mandate')}>Xác thực và lưu phiên bản {m.version + 1}</Button>
        )}
        {saved && !changed && (mandate?.version ?? 0) <= saved && <ActionFeedback success message={`Đã lưu phiên bản ${saved}.`} />}
        {error?.id === 'mandate' && <><ActionFeedback message={error.message} /><Button variant="outline" onClick={() => { setError(null); onReload() }}>Tải lại dữ liệu</Button></>}
      </div>
    </>
  )
}
