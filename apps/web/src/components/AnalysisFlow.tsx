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

export function AnalysisFlow({ conversationId, onOpenInvoice, onAction, onProposal }: {
  conversationId: string; onProposal?: (available: boolean) => void; onOpenInvoice: (id: string) => void; onAction: (action: ProposedAction) => void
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
    {data.batches?.map((batch) => <BatchCard key={batch.batch_id} batch={batch} onOpenInvoice={onOpenInvoice} onAction={onAction} />)}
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
function BatchCard({ batch, onOpenInvoice, onAction }: { batch: AnalysisBatch; onOpenInvoice: (id: string) => void; onAction: (a: ProposedAction) => void }) {
  const done = batch.completed_count === batch.total_count
  const owner = readSession()?.user.role === 'owner'
  // Preview revalidates these candidates using the existing code-built eligibility path and Gate.
  const candidates = batch.bulk_candidate_invoice_ids ?? []
  const paid = batch.rows.reduce((sum, r) => sum + (r.auto_paid_vnd ?? 0), 0)
  const groups = done ? (['green', 'yellow', 'red', null] as const).map((severity) => ({ severity, rows: batch.rows.filter((r) => r.severity === severity) })) : [{ severity: null, rows: batch.rows }]
  return <section aria-label="Lô phân tích" className="rounded-2xl border border-line bg-surface p-4">
    <div className="flex justify-between gap-3"><h2 className="font-semibold">Lô phân tích</h2><p role="status">{batch.completed_count}/{batch.total_count} xong</p></div>
    <p className="text-xs text-muted">Kết quả cập nhật trực tiếp từ hệ thống <BusinessHelp concept="gate" /></p>
    {done && <p className="mt-2 text-sm">Tổng tự chi thành công: {vnd(paid)} qua cổng thanh toán. Phần cần duyệt và phần bị chặn ở bên dưới.</p>}
    {groups.filter((g) => g.rows.length).map((g, index) => <div key={index}>
      {done && <h3 className={`mt-4 font-medium ${g.severity ? colour[g.severity].cls : ''}`}>{g.severity ? colour[g.severity].label : 'Chưa hoàn tất'} · {g.rows.length} hóa đơn{g.severity && <BusinessHelp concept={g.severity} />}</h3>}
      <ul className="divide-y divide-line">{g.rows.map((row) => <ResultRow key={row.invoice_id} row={row} onOpen={() => onOpenInvoice(row.invoice_id)} />)}</ul>
    </div>)}
    {done && owner && candidates.length > 0 && <Button className="mt-3" onClick={() => onAction({ kind: 'preview_bulk_approval', target_ids: candidates, label: 'Duyệt hàng loạt phần sạch' })}>Duyệt hàng loạt phần sạch</Button>}
  </section>
}
function ResultRow({ row, onOpen }: { row: AnalysisRow; onOpen: () => void }) {
  const running = row.bot_states.filter((b) => b.state === 'running')
  return <li className="py-3 text-sm">
    <div className="flex flex-wrap justify-between gap-2"><span className="font-medium">{row.vendor_name}</span><span>{vnd(row.total_vnd)}</span></div>
    <p className="text-xs text-muted">{sourceLabel(row.source_label)} · <span className={row.severity ? colour[row.severity].cls : ''}>{row.severity ? colour[row.severity].label : STATUS_LABEL[row.status]}</span></p>
    {row.job_status === 'running' || row.job_status === 'queued' ? <p className="mt-1 text-xs">{running.length ? running.map((b) => `${BOTS[b.bot_id]?.name ?? 'Trợ lý'} đang làm`).join(' · ') : 'Đang chờ đội trợ lý'}</p> : null}
    <p className="my-2">{displayText(row.reason)}</p>
    {row.severity === 'green' && row.status === 'pending_approval' && <AutoPayExplanation invoiceId={row.invoice_id} amount={row.total_vnd} />}
    {row.auto_paid_vnd !== null && <p className="mb-2 text-green">Đã tự chi {vnd(row.auto_paid_vnd)}</p>}
    <Button size="sm" variant="outline" onClick={onOpen}>{row.primary_action}</Button>
  </li>
}
