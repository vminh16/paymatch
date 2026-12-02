import { AutoPayExplanation } from './AutoPayExplanation'
import { BusinessHelp } from './BusinessHelp'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { analysisPath, getAnalysis, startAnalysis, type AnalysisBatch, type AnalysisRow, type ConversationAnalysis } from '../api/analysis'
import { ApiError } from '../api/http'
import { streamSse } from '../api/sse'
import type { ProposedAction, Severity } from '../api/types'
import { BOTS } from '../bots'
import { readSession } from '../lib/session'
import { displayText } from '../lib/display-text'
import { vnd } from '../lib/format'
import { STATUS_LABEL, sourceLabel } from '../labels'
import { Button } from './ui/button'

export function AnalysisFlow({ conversationId, onOpenInvoice, onOpenDetail, onAction, onProposal }: {
  conversationId: string; onProposal?: (available: boolean) => void; onOpenInvoice: (id: string) => void; onOpenDetail?: (batchId: string) => void; onAction: (action: ProposedAction) => void
}) {
  const qc = useQueryClient()
  const key = ['analysis', conversationId]
  const { data, error, refetch } = useQuery({ queryKey: key, queryFn: () => getAnalysis(conversationId), retry: false })
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  // Keep the same command key after an uncertain network outcome, including reload.
  const storageKey = `paymatch.analysis-command.${readSession()?.user.user_id}.${conversationId}`
  const command = useRef(sessionStorage.getItem(storageKey))
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  useEffect(() => { onProposal?.(!!data?.proposal) }, [data?.proposal, onProposal])
  const hasBatches = !!data?.batches?.length
  useEffect(() => {
    if (!hasBatches) return
    const controller = new AbortController()
    void streamSse(`${analysisPath(conversationId)}/events`, ({ event, data }) => {
      if (event === 'analysis.snapshot' && data && typeof data === 'object') {
        const snapshot = data as ConversationAnalysis
        const previous = qc.getQueryData<ConversationAnalysis>(['analysis', conversationId])
        const changed = snapshot.batches?.some(batch => {
          const before = previous?.batches.find(b => b.batch_id === batch.batch_id)
          return !before || before.completed_count !== batch.completed_count || batch.rows.some(row => before.rows.find(r => r.invoice_id === row.invoice_id)?.status !== row.status)
        })
        qc.setQueryData(['analysis', conversationId], snapshot)
        if (changed) for (const queryKey of [['digest'], ['invoices'], ['approval-queue'], ['invoice'], ['findings']]) void qc.invalidateQueries({ queryKey })
      }
    }, controller.signal)
    return () => controller.abort()
  }, [conversationId, qc, hasBatches])

  const start = async () => {
    if (busy) return
    command.current ??= crypto.randomUUID()
    sessionStorage.setItem(storageKey, command.current)
    setBusy(true); setFailure(null)
    try {
      const batch = await startAnalysis(conversationId, command.current)
      if (!mounted.current) return
      qc.setQueryData<ConversationAnalysis>(key, (old) => ({ proposal: null, batches: [...(old?.batches.filter((b) => b.batch_id !== batch.batch_id) ?? []), batch] }))
      command.current = null
      sessionStorage.removeItem(storageKey)
      void qc.invalidateQueries({ queryKey: ['invoices'] })
      void qc.invalidateQueries({ queryKey: ['digest'] })
      void qc.invalidateQueries({ queryKey: ['conversations'] })
    } catch (e) {
      if (!mounted.current) return
      if (e instanceof ApiError && e.status < 500) {
        command.current = null
        sessionStorage.removeItem(storageKey)
        setFailure('Chưa bắt đầu được lô. Hãy làm mới danh sách hóa đơn rồi thử lại.')
        void refetch()
      } else setFailure('Chưa rõ lô đã bắt đầu chưa. Bấm thử lại để kiểm tra cùng lệnh, không tạo trùng.')
    } finally { if (mounted.current) setBusy(false) }
  }
  if (error && !data) return <div role="alert">Chưa tải được lô phân tích. <Button onClick={() => refetch()}>Thử lại</Button></div>
  if (!data) return <p role="status">Đang kiểm tra hóa đơn mới…</p>
  return <div className="space-y-4">
    {error && <div role="alert">Chưa cập nhật được lô; đang giữ kết quả lần trước. <Button onClick={() => refetch()}>Thử lại</Button></div>}
    {data.batches?.map((batch) => <BatchCard key={batch.batch_id} batch={batch} onOpenInvoice={onOpenInvoice} onOpenDetail={onOpenDetail} onAction={onAction} />)}
    {data.proposal && <section aria-label="Đề xuất phân tích" className="rounded-2xl border border-line bg-surface p-4">
      <p className="mb-3 text-sm">{data.proposal.summary}</p>
      <Button variant="primary" disabled={busy} onClick={() => void start()}>{busy ? 'Đang bắt đầu…' : data.proposal.label}</Button>
    </section>}
    {failure && <div role="alert" className="text-sm">{failure}<Button disabled={busy} onClick={() => void start()}>Thử lại lệnh phân tích</Button></div>}
  </div>
}

const colour: Record<Severity, { label: string; cls: string }> = {
  green: { label: 'Xanh', cls: 'text-green' }, yellow: { label: 'Vàng', cls: 'text-amber' }, red: { label: 'Đỏ', cls: 'text-red' },
}
const SEVERITIES = ['red', 'yellow', 'green'] as const
// Chat shows only progress, counts and the invoices that need a person; the full list lives in the side pane.
const CHAT_RED_LIMIT = 3
function BatchCard({ batch, onOpenInvoice, onOpenDetail, onAction }: { batch: AnalysisBatch; onOpenInvoice: (id: string) => void; onOpenDetail?: (batchId: string) => void; onAction: (a: ProposedAction) => void }) {
  const done = batch.completed_count === batch.total_count
  const owner = readSession()?.user.role === 'owner'
  // Preview revalidates these candidates using the existing code-built eligibility path and Gate.
  const candidates = batch.bulk_candidate_invoice_ids ?? []
  const paid = batch.rows.reduce((sum, r) => sum + (r.auto_paid_vnd ?? 0), 0)
  const queued = batch.rows.filter((r) => ['auto_pay_eligible', 'approved', 'scheduled'].includes(r.status))
  const percent = batch.total_count ? Math.round((batch.completed_count / batch.total_count) * 100) : 100
  const counts = SEVERITIES.map((severity) => ({ severity, count: batch.rows.filter((r) => r.severity === severity).length })).filter((c) => c.count)
  const reds = batch.rows.filter((r) => r.severity === 'red')
  const working = [...new Set(batch.rows.flatMap((r) => r.bot_states.filter((b) => b.state === 'running').map((b) => BOTS[b.bot_id]?.name ?? 'Trợ lý')))]
  return <section aria-label="Lô phân tích" className="rounded-2xl border border-line bg-surface p-4">
    <div className="flex justify-between gap-3">
      <h2 className="font-semibold">{done ? `Đã kiểm xong ${batch.total_count} hóa đơn` : `Đang kiểm tra ${batch.total_count} hóa đơn mới`}</h2>
      <p role="status" className="text-sm text-muted">{batch.completed_count}/{batch.total_count} xong · {percent}%</p>
    </div>
    <div role="progressbar" aria-label="Tiến độ phân tích" aria-valuemin={0} aria-valuemax={batch.total_count} aria-valuenow={batch.completed_count} className="mt-2 h-2 overflow-hidden rounded-full bg-hover">
      <div className={`h-full rounded-full transition-[width] duration-500 ${done ? 'bg-green' : 'bg-accent'}`} style={{ width: `${percent}%` }} />
    </div>
    <p className="mt-3 text-sm">{done
      ? paid ? `Đã tự chi ${vnd(paid)} qua cổng thanh toán. Phần cần bạn xem nằm bên dưới.` : 'Xong rồi! Phần cần bạn xem nằm bên dưới.'
      : 'Đội trợ lý đang đối chiếu giá, tài khoản và hợp đồng cho từng hóa đơn. Bạn chờ một chút nhé, có thể làm việc khác, xong mình cập nhật ngay tại đây.'}</p>
    {done && queued.length > 0 && <p role="note" className="mt-1 text-sm">{queued.length} hóa đơn xanh đã được quy tắc tự chi duyệt, tổng {vnd(queued.reduce((sum, r) => sum + (r.total_vnd ?? 0), 0))}. Tiền chỉ bị trừ khi đến ngày chi; bạn xem ngày chi và hủy được trong mục Hôm nay.</p>}
    {!done && working.length > 0 && <p className="mt-1 text-xs text-muted">{working.join(' · ')} đang làm</p>}
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      {counts.map(({ severity, count }) => <span key={severity} className={colour[severity].cls}>{colour[severity].label} · {count}<BusinessHelp concept={severity} /></span>)}
      {onOpenDetail && <Button size="sm" variant="outline" className="ml-auto" onClick={() => onOpenDetail(batch.batch_id)}>Xem chi tiết từng hóa đơn</Button>}
    </div>
    {reds.length > 0 && <div className="mt-4">
      <h3 className="font-medium text-red">Cần bạn xử lý · {reds.length} hóa đơn</h3>
      <ul className="divide-y divide-line">{reds.slice(0, CHAT_RED_LIMIT).map((row) => <ResultRow key={row.invoice_id} row={row} onOpen={() => onOpenInvoice(row.invoice_id)} />)}</ul>
      {reds.length > CHAT_RED_LIMIT && onOpenDetail && <Button size="sm" variant="ghost" onClick={() => onOpenDetail(batch.batch_id)}>Xem thêm {reds.length - CHAT_RED_LIMIT} hóa đơn đỏ</Button>}
    </div>}
    {done && owner && candidates.length > 0 && <Button className="mt-3" onClick={() => onAction({ kind: 'preview_bulk_approval', target_ids: candidates, label: 'Duyệt hàng loạt phần sạch' })}>Duyệt hàng loạt phần sạch</Button>}
  </section>
}

// Side pane: every invoice of one batch, grouped by colour, filterable by name.
export function AnalysisDetail({ conversationId, batchId, onOpenInvoice }: { conversationId: string; batchId?: string; onOpenInvoice: (id: string) => void }) {
  // The chat's AnalysisFlow keeps this cache live over SSE; the pane only reads it.
  const { data, error, refetch } = useQuery({ queryKey: ['analysis', conversationId], queryFn: () => getAnalysis(conversationId), retry: false })
  const [filter, setFilter] = useState<Severity | 'running' | 'all'>('all')
  const [search, setSearch] = useState('')
  if (error && !data) return <div role="alert" className="p-5">Chưa tải được lô phân tích. <Button onClick={() => refetch()}>Thử lại</Button></div>
  const batch = data?.batches.find((b) => b.batch_id === batchId) ?? data?.batches.at(-1)
  if (!batch) return <p role="status" className="p-5 text-sm text-muted">Đang tải lô phân tích…</p>
  const query = search.trim().toLocaleLowerCase('vi')
  const rows = batch.rows.filter((r) => (filter === 'all' || (filter === 'running' ? !r.severity : r.severity === filter)) && (!query || r.vendor_name.toLocaleLowerCase('vi').includes(query)))
  const groups = ([...SEVERITIES, null] as const).map((severity) => ({ severity, rows: rows.filter((r) => r.severity === severity) })).filter((g) => g.rows.length)
  const options: { value: typeof filter; label: string }[] = [{ value: 'all', label: 'Tất cả' }, { value: 'red', label: 'Đỏ' }, { value: 'yellow', label: 'Vàng' }, { value: 'green', label: 'Xanh' }, { value: 'running', label: 'Đang kiểm' }]
  return <div className="space-y-3 p-5">
    <p role="status" className="text-sm text-muted">{batch.completed_count}/{batch.total_count} hóa đơn đã kiểm xong</p>
    <div className="flex flex-wrap gap-2" role="group" aria-label="Lọc theo màu">
      {options.map((o) => <Button key={o.value} size="sm" variant={filter === o.value ? 'primary' : 'outline'} aria-pressed={filter === o.value} onClick={() => setFilter(o.value)}>{o.label}</Button>)}
    </div>
    <input type="search" aria-label="Tìm nhà cung cấp" placeholder="Tìm nhà cung cấp…" value={search} onChange={(e) => setSearch(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
    {!groups.length && <p className="text-sm text-muted">Không có hóa đơn khớp bộ lọc.</p>}
    {groups.map((g) => <div key={g.severity ?? 'running'}>
      <h3 className={`mt-2 text-sm font-medium ${g.severity ? colour[g.severity].cls : ''}`}>{g.severity ? colour[g.severity].label : 'Đang kiểm tra'} · {g.rows.length} hóa đơn</h3>
      <ul className="divide-y divide-line">{g.rows.map((row) => <li key={row.invoice_id}>
        <button className="flex w-full justify-between gap-3 rounded-lg px-1 py-2 text-left text-sm hover:bg-hover" onClick={() => onOpenInvoice(row.invoice_id)}>
          <span className="min-w-0"><span className="block truncate font-medium">{row.vendor_name}</span><span className="text-xs text-muted">{sourceLabel(row.source_label)} · {row.severity ? colour[row.severity].label : STATUS_LABEL[row.status]}</span></span>
          <span className="whitespace-nowrap">{vnd(row.total_vnd)}</span>
        </button>
      </li>)}</ul>
    </div>)}
  </div>
}
function ResultRow({ row, onOpen }: { row: AnalysisRow; onOpen: () => void }) {
  const running = row.bot_states.filter((b) => b.state === 'running')
  return <li className="py-3 text-sm">
    <div className="flex flex-wrap justify-between gap-2"><span className="font-medium">{row.vendor_name}</span><span>{vnd(row.total_vnd)}</span></div>
    <p className="text-xs text-muted">{sourceLabel(row.source_label)} · <span className={row.severity ? colour[row.severity].cls : ''}>{row.severity ? colour[row.severity].label : STATUS_LABEL[row.status]}</span></p>
    {row.job_status === 'running' || row.job_status === 'queued' ? <p className="mt-1 text-xs">{running.length ? running.map((b) => `${BOTS[b.bot_id]?.name ?? 'Trợ lý'} đang làm`).join(' · ') : 'Đang chờ đội trợ lý'}</p> : null}
    {row.reason_labels?.length ? <div className="my-2 break-words">
      <ul aria-label="Lý do cần xử lý" className="list-disc space-y-1 pl-5">
        {row.reason_labels.slice(0, 3).map((label, index) => <li key={index}>{displayText(label)}</li>)}
      </ul>
      {row.reason_labels.length > 3 && <p className="mt-1 text-xs text-muted">và {row.reason_labels.length - 3} lý do khác</p>}
      <p className="mt-1 text-xs text-muted">Mở hóa đơn để xem kết quả kiểm tra.</p>
    </div> : <p className="my-2">{displayText(row.reason)}</p>}
    {row.severity === 'green' && row.status === 'pending_approval' && <AutoPayExplanation invoiceId={row.invoice_id} amount={row.total_vnd} />}
    {row.auto_paid_vnd !== null && <p className="mb-2 text-green">Đã tự chi {vnd(row.auto_paid_vnd)}</p>}
    <Button size="sm" variant="outline" onClick={onOpen}>{row.primary_action}</Button>
  </li>
}
