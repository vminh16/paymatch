import { useBusinessClock } from '../api/money'
import { displayText } from '../lib/display-text'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { Check, CircleAlert, Copy, Landmark, Lock, PackageCheck, Phone } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useState, type ReactNode } from 'react'
import { approveInvoice, cancelInvoicePayment, getAdjustmentRequest, getApprovalPreview, payInvoiceNow, rejectInvoice, type AdjustmentLetter, type ApprovalInput, type ApprovalPreview, type RejectReason } from '../api/decisions'
import { createEscrow, getEscrow, getEscrowPreview } from '../api/escrows'
import { ApiError } from '../api/http'
import { operationMessage } from '../api/operation-errors'
import { listStores, type MerchantInvoiceView } from '../api/invoices'
import type { ApiJob } from '../api/jobs'
import { getPurchaseOrder } from '../api/purchase-orders'
import { forgetReceiptKey, useConfirmGoodsReceipt } from '../api/goods-receipts'
import { useInvoiceView, useJobProgress, useLatestJobId } from '../api/queries'
import type { BotId } from '../api/types'
import { approveVendorVerification, createAccountChange, getLatestAccountChange, getPendingEscrowAccount, getVendor, previewVendorVerification, recordVendorCallback, rejectVendorVerification, type CallbackResult, type ProposedAccount, type VendorAccount } from '../api/vendors'
import { BOTS } from '../bots'
import { reasonLabel } from '../labels'
import { cn } from '../lib/cn'
import { dayLabel, quantity, shortTime, vnd } from '../lib/format'
import { readSession } from '../lib/session'
import * as core from '../sandbox/core'
import type { Invoice, JobEvent, Verification } from '../api/model'
import { unlockOf, UNLOCK_TEXT } from '../lib/unlock'
import { useSandbox } from '../sandbox/view'
import { BotAvatar } from './BotAvatar'
import { RealStepUp, StepUp } from './StepUp'
import { TOOL_LABEL } from './ThinkingTimeline'
import { ActionFeedback } from './ui/action-feedback'
import { Button } from './ui/button'

// Everything the owner can do with one invoice, by status. Used in the right pane and inline in chat.
// The UI only calls merchant-style endpoints; Gate re-checks every payment and the rail moves the money.

const CHANNEL: Record<string, string> = { bank_transfer: 'Chuyển khoản', virtual_card: 'Thẻ ảo dùng một lần', escrow: 'Giải ngân từ cọc tạm giữ' }
const fmtDate = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`

function useRun() {
  const [error, setError] = useState<string | null>(null)
  const run = <T,>(fn: () => T): T | undefined => {
    setError(null)
    try {
      return fn()
    } catch (e) {
      setError(e instanceof core.ApiError ? e.message : 'Có lỗi, thử lại')
      return undefined
    }
  }
  return { error, run, setError }
}
const ErrorLine = ({ error }: { error: string | null }) => (error ? <ActionFeedback message={error} /> : null)

const Rows = ({ rows }: { rows: [string, ReactNode][] }) => (
  <dl className="divide-y divide-line rounded-xl border border-line text-[13px]">
    {rows.map(([k, v]) => (
      <div key={k} className="flex gap-3 px-3 py-2">
        <dt className="w-24 shrink-0 text-muted">{k}</dt>
        <dd className="min-w-0 flex-1 font-medium break-words">{v}</dd>
      </div>
    ))}
  </dl>
)

export function DecisionArea({ invoiceId, onAsk, remoteOnly = false }: { invoiceId: string; onAsk?: (bot: BotId) => void; remoteOnly?: boolean }) {
  const s = useSandbox()
  const inv = remoteOnly ? undefined : s.invoices.find((i) => i.invoice_id === invoiceId)
  const storeManager = readSession()?.user.role === 'store_manager'
  const { invoice, summary } = useInvoiceView(!inv || storeManager ? invoiceId : null)
  if (storeManager) {
    return invoice?.status === 'escrow_held' ? <RealEscrowHeld key={invoiceId} invoice={invoice} /> : null
  }
  if (!inv && invoice?.status === 'pending_approval' && summary?.total_vnd === null && invoice.reason_codes.includes('NON_XML_SOURCE')) {
    return <div className="space-y-2"><Button variant="primary" onClick={() => document.getElementById(`manual-fields-${invoiceId}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' })}>Nhập số liệu</Button><RealPendingDecision key={invoiceId} invoice={invoice} missingTotal /></div>
  }
  if (!inv) {
    switch (invoice?.status) {
      case 'new':
      case 'investigating':
        return <RealInvestigation invoiceId={invoiceId} />
      case 'pending_approval':
        return <RealPendingDecision key={invoiceId} invoice={invoice} />
      case 'blocked':
        return <Unlock
          key={invoiceId}
          invoice={invoice}
          renderReject={invoice.allowed_actions.includes('reject') ? (onCancel) => <RealRejectFlow invoice={invoice} onCancel={onCancel} /> : undefined}
          accountChange={invoice.vendor_id && <RealAccountChange key={invoice.vendor_id} vendorId={invoice.vendor_id} invoiceId={invoiceId} onAsk={onAsk} />}
          escrow={<RealEscrowSetup invoice={invoice} />}
        />
      case 'escrow_held':
        return <RealEscrowHeld key={invoiceId} invoice={invoice} />
      case 'approved':
      case 'scheduled':
      case 'paying':
      case 'auto_pay_eligible':
        return <RealPaymentProgress key={invoiceId} invoice={invoice} />
      case 'paid':
        return <RealReceipt invoice={invoice} />
      case 'rejected':
        return <RealRejected key={invoiceId} invoiceId={invoiceId} />
      default:
        return null
    }
  }
  switch (inv.status) {
    case 'new':
    case 'investigating':
      return <SandboxInvestigation invoice={inv} />
    case 'pending_approval':
      return <SandboxPendingDecision key={invoiceId} invoice={inv} />
    case 'blocked':
      return <SandboxUnlock key={invoiceId} invoice={inv} onAsk={onAsk} />
    case 'approved':
    case 'scheduled':
    case 'paying':
    case 'auto_pay_eligible':
      return <SandboxPaymentProgress invoice={inv} />
    case 'escrow_held':
      return <SandboxEscrowHeld invoice={inv} />
    case 'paid':
      return <SandboxReceipt invoice={inv} />
    case 'rejected':
      return <SandboxRejected invoice={inv} />
    default:
      return null
  }
}

// ---------- intelligence loop: live investigation ----------
function SandboxInvestigation({ invoice }: { invoice: Invoice }) {
  useSandbox()
  const job = core.latestJobOf(invoice.invoice_id)
  if (!job) return null
  const events = core.visibleEvents(job.job_id)
  const bots = [...new Set(job.events.filter((e) => e.bot_id && e.bot_id !== 'chief-accountant').map((e) => e.bot_id!))]
  return <InvestigationLive bots={bots} events={events} />
}

function RealInvestigation({ invoiceId }: { invoiceId: string }) {
  const jobId = useLatestJobId(invoiceId)
  const { job, events } = useJobProgress(jobId)
  const botStates = job?.bot_states ?? []
  const bots = [...new Set([...botStates.map((b) => b.bot_id), ...events.map((e) => e.bot_id)])]
    .filter((id): id is string => !!id && id !== 'chief-accountant')
  return <InvestigationLive bots={bots} events={events} botStates={botStates} />
}

function InvestigationLive({ bots, events, botStates }: { bots: string[]; events: JobEvent[]; botStates?: ApiJob['bot_states'] }) {
  return (
    <div aria-live="polite" className="space-y-1">
      <p className="mb-2 text-[13px] text-muted">{bots.length ? `Kế toán trưởng giao việc cho ${bots.length} bot, mỗi bot chỉ đọc dữ liệu, không bot nào chi được tiền.` : 'Kế toán trưởng đang nhận hóa đơn và chọn bot cần hỏi…'}</p>
      {bots.map((bot) => {
        const name = Object.hasOwn(BOTS, bot) ? BOTS[bot as BotId].name : 'Trợ lý'
        const mine = events.filter((e) => e.bot_id === bot)
        const saved = botStates?.find((b) => b.bot_id === bot)
        const terminal = saved?.state === 'done' || saved?.state === 'failed' || saved?.state === 'timeout'
        const done = mine.find((e) => e.event === 'bot.finished') ?? (terminal ? { severity: saved.severity ?? 'yellow' } : undefined)
        const tool = mine.findLast((e) => e.event === 'bot.tool_called')?.tool_id
        const toolLabel = tool && Object.hasOwn(TOOL_LABEL, tool) ? TOOL_LABEL[tool] : 'tra cứu dữ liệu'
        const state = done ? 'done' : mine.length ? 'running' : 'waiting'
        return (
          <div key={bot} className={cn('flex items-center gap-2.5 rounded-lg px-1 py-1 text-[13px] transition-opacity', state === 'waiting' && 'opacity-45')}>
            <BotAvatar id={bot} size={26} animated={state === 'running'} />
            <span className="min-w-0 flex-1">
              <span className="font-medium">{name}</span>{' '}
              <span className="text-muted">{state === 'waiting' ? 'chờ lượt' : tool ? toolLabel : 'nhận việc'}{state === 'running' && '…'}</span>
            </span>
            {state === 'running' && <motion.span aria-hidden className="size-1.5 rounded-full bg-ink" animate={{ opacity: [0.2, 1, 0.2] }} transition={{ duration: 1, repeat: Infinity }} />}
            {done && <span aria-label={done.severity === 'green' ? 'Không có vấn đề' : 'Có điểm cần xem'} className={cn('size-2.5 rounded-full', done.severity === 'red' ? 'bg-red' : done.severity === 'yellow' ? 'bg-[#e0a100]' : 'bg-green')} />}
          </div>
        )
      })}
    </div>
  )
}

// ---------- action loop: approve ----------
type InvoiceView = Invoice & { allowed_actions: string[] }
type RenderFlow = (onCancel: () => void) => ReactNode
type PreviewView = Pick<ApprovalPreview, 'channel' | 'amount_vnd' | 'gate_decision' | 'gate_reasons' | 'verification_required'> & {
  payee: { account_name: string; bank_name: string | null; account_number_masked: string | null; isCardMerchant: boolean } | null
}
type PrepareApproval = (payOn: string, result: Verification['result'] | null) => RenderSigning | Promise<RenderSigning | null>
type RenderSigning = (summary: string, onCancel: () => void, onError: (error: string) => void) => ReactNode

const actionError = (error: unknown) => error instanceof core.ApiError ? displayText(error.message) : operationMessage(error)
const loadError = (error: unknown) => operationMessage(error, 'read')
// A failed write outranks a failed load: only the write can leave the outcome unknown.
const feedbackOf = (write: unknown, load: unknown) => write ? actionError(write) : load ? loadError(load) : null

function invalidateInvoice(qc: QueryClient, id: string) {
  return Promise.all([
    qc.invalidateQueries({ queryKey: ['invoices'] }),
    qc.invalidateQueries({ queryKey: ['invoice', id] }),
    qc.invalidateQueries({ queryKey: ['findings', id] }),
    qc.invalidateQueries({ queryKey: ['invoice-jobs', id] }),
  ])
}

function SandboxPendingDecision({ invoice }: { invoice: Invoice }) {
  const preview = core.approvalPreview(invoice.invoice_id)
  return <PendingDecision
    invoice={invoice}
    preview={preview}
    reviewOnly={preview.review_only}
    renderApprove={(onCancel) => <ApproveFlow invoice={invoice} onCancel={onCancel} />}
    renderReject={(onCancel) => <RejectFlow invoice={invoice} onCancel={onCancel} />}
  />
}

function RealPendingDecision({ invoice, missingTotal = false }: { invoice: InvoiceView; missingTotal?: boolean }) {
  const id = invoice.invoice_id
  const canApprove = !missingTotal && invoice.allowed_actions.includes('approve')
  const canReject = invoice.allowed_actions.includes('reject')
  const [staleError, setStaleError] = useState<string | null>(null)
  const preview = useQuery({
    queryKey: ['approval-preview', id],
    queryFn: () => getApprovalPreview(id),
    enabled: canApprove,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  })
  if (!canApprove && !canReject) return null

  return <PendingDecision
    invoice={invoice}
    preview={preview.data}
    // shortcut: mandate review_only is wired in step 9.
    reviewOnly={false}
    error={preview.error ? operationMessage(preview.error, 'read') : staleError}
    approvalLoading={preview.isFetching || preview.isError}
    renderApprove={canApprove ? (onCancel) => preview.data && <RealApproveFlow
      invoice={invoice}
      preview={preview.data}
      onCancel={onCancel}
      onStale={(error) => {
        setStaleError(displayText(error.message))
        onCancel()
        void preview.refetch()
      }}
    /> : undefined}
    renderReject={canReject ? (onCancel) => <RealRejectFlow invoice={invoice} onCancel={onCancel} /> : undefined}
  />
}

function PendingDecision({ invoice, preview, reviewOnly, error = null, approvalLoading = false, renderApprove, renderReject }: {
  invoice: Invoice
  preview?: Pick<ApprovalPreview, 'gate_decision' | 'verification_required'>
  reviewOnly: boolean
  error?: string | null
  approvalLoading?: boolean
  renderApprove?: RenderFlow
  renderReject?: RenderFlow
}) {
  const [mode, setMode] = useState<'idle' | 'approve' | 'reject'>('idle')
  const cancel = () => setMode('idle')
  if (mode === 'approve' && renderApprove) return renderApprove(cancel)
  if (mode === 'reject' && renderReject) return renderReject(cancel)
  return (
    <div className="space-y-2">
      {preview?.verification_required && <Notice tone="amber" icon={<Phone size={15} />}>Người nhận khớp cảnh báo chéo của MoMo. Duyệt cần ghi kết quả gọi số lưu sẵn.</Notice>}
      <div className="flex gap-2">
        {renderApprove && <Button variant="primary" className="flex-1" disabled={!preview || approvalLoading || preview.gate_decision === 'DENY' || reviewOnly} onClick={() => setMode('approve')}>
          Duyệt {vnd(invoice.parsed.total_vnd)}
        </Button>}
        {renderReject && <Button variant="outline" onClick={() => setMode('reject')}>Từ chối</Button>}
      </div>
      {reviewOnly && <p className="text-xs text-muted">Quy tắc chi tiền đang ở chế độ chỉ đối soát: bạn tự trả bên ngoài.</p>}
      <ErrorLine error={error} />
    </div>
  )
}

export function ApproveFlow({ invoice, onCancel }: { invoice: Invoice; onCancel: () => void }) {
  useSandbox()
  const p = core.approvalPreview(invoice.invoice_id)
  const today = core.getState().today
  const phone = core.getState().vendors.find((vendor) => vendor.vendor_id === invoice.vendor_id)?.phone_on_file
  return <ApprovalForm
    preview={{ ...p, payee: p.payee && { ...p.payee, isCardMerchant: p.payee.kind === 'card_merchant' } }}
    dueOn={p.pay_on}
    today={today}
    phone={phone}
    onCancel={onCancel}
    prepare={(pay_on, result) => {
      const verification = result ? { result } : undefined
      const actionHash = core.approveActionHash(invoice.invoice_id, p.intent_hash, p.job_id, verification ?? null)
      return (summary, cancel, onError) => <StepUp
        actionHash={actionHash}
        summary={summary}
        onCancel={cancel}
        onProof={(auth_proof) => {
          try {
            core.approve(invoice.invoice_id, { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof, verification, pay_on })
          } catch (error) {
            onError(actionError(error))
          }
        }}
      />
    }}
  />
}

function RealApproveFlow({ invoice, preview, onCancel, onStale }: {
  invoice: InvoiceView; preview: ApprovalPreview; onCancel: () => void; onStale: (error: ApiError) => void
}) {
  const qc = useQueryClient()
  const id = invoice.invoice_id
  const businessClock = useBusinessClock()
  const today = businessClock.data?.today
  const payNow = useMutation({ mutationFn: () => payInvoiceNow(id) })
  const approve = useMutation({
    mutationFn: async ({ body, payToday }: { body: ApprovalInput; payToday: boolean }) => {
      await approveInvoice(id, body)
      try {
        if (payToday) await payNow.mutateAsync()
      } finally {
        await invalidateInvoice(qc, id)
      }
    },
  })
  if (!today) return <div><ErrorLine error={businessClock.error ? operationMessage(businessClock.error, 'read') : null} /><p role="status">Đang tải ngày nghiệp vụ…</p><Button onClick={() => businessClock.refetch()}>Tải lại ngày nghiệp vụ</Button></div>
  return <ApprovalForm
    preview={{ ...preview, payee: preview.payee && {
      ...preview.payee,
      isCardMerchant: preview.channel === 'virtual_card',
      account_number_masked: preview.channel === 'virtual_card' ? preview.payee.merchant_id : preview.payee.account_number_masked,
    } }}
    dueOn={invoice.due_on}
    today={today}
    phone={preview.phone_on_file_masked}
    onCancel={onCancel}
    prepare={async (payOn, result) => {
      const verification: Verification | undefined = result
        ? { called_phone_on_file: true, result, at: businessClock.data!.now }
        : undefined
      const p = verification ? await getApprovalPreview(id, verification) : preview
      if (
        p.job_id !== preview.job_id || p.intent_hash !== preview.intent_hash ||
        p.gate_decision !== preview.gate_decision || p.verification_required !== preview.verification_required
      ) {
        onStale(new ApiError(409, 'INTENT_HASH_MISMATCH', 'Hóa đơn đã cập nhật, vui lòng xem trước lại.'))
        return null
      }
      return (summary, cancel, onError) => <RealStepUp
        actionHash={p.action_hash}
        summary={summary}
        onCancel={cancel}
        onProof={async (auth_proof) => {
          try {
            await approve.mutateAsync({
              body: { intent_hash: p.intent_hash, job_id: p.job_id, auth_proof, verification },
              payToday: p.channel !== 'escrow' && payOn === today,
            })
          } catch (error) {
            if (error instanceof ApiError && error.status === 409 && error.code === 'INTENT_HASH_MISMATCH') onStale(error)
            else onError(actionError(error))
          }
        }}
      />
    }}
  />
}

function ApprovalForm({ preview: p, dueOn, today, phone, prepare, onCancel }: {
  preview: PreviewView; dueOn: string | null; today: string; phone?: string | null; prepare: PrepareApproval; onCancel: () => void
}) {
  const [payOn, setPayOn] = useState(dueOn ?? today)
  const [verification, setVerification] = useState<Verification['result'] | null>(null)
  const [signing, setSigning] = useState<{ render: RenderSigning; summary: string } | null>(null)
  const [preparing, setPreparing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const escrow = p.channel === 'escrow'
  const ready = p.gate_decision !== 'DENY' && (!p.verification_required || verification === 'confirmed')

  const startSigning = async () => {
    setPreparing(true)
    setError(null)
    try {
      const render = await prepare(payOn, p.verification_required ? verification : null)
      if (render) setSigning({ render, summary: `${escrow ? 'giải ngân' : 'trả'} ${vnd(p.amount_vnd)} cho ${p.payee?.account_name}` })
    } catch (error) {
      setError(loadError(error))
    } finally {
      setPreparing(false)
    }
  }

  if (signing)
    return (
      <div className="space-y-2">
        {signing.render(signing.summary, () => { setSigning(null); setError(null) }, (message) => {
          setSigning(null)
          setError(message)
        })}
        <ErrorLine error={error} />
      </div>
    )

  return (
    <div className="space-y-3">
      <Rows
        rows={[
          ['Trả cho', p.payee ? <span key="payee">{p.payee.account_name}<span className="block text-xs font-normal text-muted">{p.payee.isCardMerchant ? 'Mã cửa hàng thẻ' : p.payee.bank_name} {p.payee.account_number_masked} · lấy từ danh bạ đã xác minh, không lấy từ hóa đơn</span></span> : 'Chưa có tài khoản đã xác minh'],
          ['Số tiền', <span key="amount" className="tabular-nums">{vnd(p.amount_vnd)}</span>],
          ['Kênh', CHANNEL[p.channel]],
        ]}
      />
      {!escrow && (
        <fieldset className="text-[13px]">
          <legend className="mb-1.5 text-xs text-muted">Ngày trả</legend>
          <div className="flex gap-2">
            {[...new Set(dueOn ? [dueOn, today] : [today])].sort().map((d) => (
              <label key={d} className={cn('relative flex flex-1 cursor-pointer items-center justify-center rounded-lg border px-2 py-1.5', payOn === d ? 'border-ink bg-hover font-medium' : 'border-line')}>
                <input type="radio" name="pay_on" className="sr-only" checked={payOn === d} onChange={() => setPayOn(d)} />
                {d === today ? 'Trả ngay hôm nay' : `Đến hạn ${dayLabel(d)}`}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <GateLine decision={p.gate_decision} reasons={p.gate_reasons} />
      {p.verification_required && (
        <fieldset className="rounded-xl border border-amber/30 bg-amber-soft/60 px-3 py-2.5 text-[13px]">
          <legend className="sr-only">Kết quả gọi xác minh</legend>
          <p className="mb-2">Gọi số lưu trong hợp đồng <span className="font-medium tabular-nums">{phone}</span>, không dùng số trong tin nhắn. Kết quả:</p>
          {(['confirmed', 'not_reachable', 'denied_by_vendor'] as const).map((r) => (
            <label key={r} className="flex items-center gap-2 py-0.5">
              <input type="radio" name="verification" checked={verification === r} onChange={() => setVerification(r)} />
              {r === 'confirmed' ? 'Người bán xác nhận đúng tài khoản và số tiền' : r === 'not_reachable' ? 'Không liên lạc được' : 'Người bán nói không phải họ'}
            </label>
          ))}
        </fieldset>
      )}
      <ErrorLine error={error} />
      <div className="flex gap-2">
        <Button variant="primary" className="flex-1" disabled={!ready || preparing} onClick={startSigning}>Xác thực và duyệt</Button>
        <Button variant="outline" onClick={onCancel} disabled={preparing}>Hủy</Button>
      </div>
    </div>
  )
}

function GateLine({ decision, reasons }: { decision: string; reasons: { code: string; detail: string }[] }) {
  const why = reasons.filter((r) => r.code !== 'APPROVAL_MISSING' || reasons.length === 1)
  return (
    <div className={cn('rounded-xl px-3 py-2.5 text-[13px]', decision === 'DENY' ? 'bg-red-soft text-red' : 'bg-ground')}>
      <p className="font-medium">{decision === 'DENY' ? 'Cổng thanh toán PayMatch sẽ chặn khoản này' : 'Cổng thanh toán PayMatch: cần bạn duyệt'}</p>
      <ul className="mt-1 space-y-0.5 text-muted">
        {why.map((r) => <li key={r.code} className={decision === 'DENY' ? 'text-red' : undefined}>{displayText(r.detail)}</li>)}
      </ul>
      {decision !== 'DENY' && <p className="mt-1 text-xs text-muted">Lúc chi, cổng thanh toán PayMatch kiểm lại toàn bộ; hóa đơn, người nhận hay số tiền đổi thì lần duyệt mất hiệu lực.</p>}
    </div>
  )
}

function Notice({ tone, icon, children }: { tone: 'red' | 'amber' | 'muted' | 'green'; icon?: ReactNode; children: ReactNode }) {
  const cls = { red: 'bg-red-soft text-red', amber: 'bg-amber-soft text-amber', muted: 'bg-ground text-muted', green: 'bg-green-soft text-green' }[tone]
  return <p className={cn('flex gap-2 rounded-lg px-3 py-2 text-[13px] leading-relaxed', cls)}>{icon && <span aria-hidden className="mt-0.5 shrink-0">{icon}</span>}<span>{children}</span></p>
}

// ---------- payment progress and receipt ----------
type StepState = 'done' | 'running' | 'todo'
type Step = { label: string; meta?: string; state: StepState }

function Steps({ steps }: { steps: Step[] }) {
  return (
    <ol className="space-y-0">
      {steps.map((st, i) => (
        <li key={st.label} className="relative flex gap-3 pb-3 last:pb-0">
          {i < steps.length - 1 && <span aria-hidden className={cn('absolute top-5 left-[9px] h-[calc(100%-14px)] w-px', st.state === 'done' ? 'bg-green/40' : 'bg-line')} />}
          <span aria-hidden className={cn('relative grid size-[19px] shrink-0 place-items-center rounded-full border', st.state === 'done' ? 'border-green bg-green text-surface' : st.state === 'running' ? 'border-ink' : 'border-line bg-surface')}>
            {st.state === 'done' && <Check size={12} strokeWidth={3} />}
            {st.state === 'running' && <motion.span className="size-2 rounded-full bg-ink" animate={{ scale: [0.6, 1, 0.6] }} transition={{ duration: 1.1, repeat: Infinity }} />}
          </span>
          <span className={cn('text-[13px] leading-[19px]', st.state === 'todo' && 'text-muted')}>
            {displayText(st.label)}
            {st.meta && <span className="block text-xs text-muted">{st.meta}</span>}
          </span>
        </li>
      ))}
    </ol>
  )
}

const stepState = (done: boolean, running: boolean): StepState => (done ? 'done' : running ? 'running' : 'todo')

function SandboxPaymentProgress({ invoice }: { invoice: Invoice }) {
  const s = useSandbox()
  const { error, run } = useRun()
  const approval = [...s.approvals].reverse().find((a) => a.invoice_id === invoice.invoice_id && a.status !== 'superseded')
  const intent = core.intentOf(invoice.invoice_id)
  const live = intent && ['authorized', 'executing', 'settled'].includes(intent.status) ? intent : null
  const due = invoice.scheduled_for ?? s.today
  const future = invoice.status === 'scheduled' && due > s.today
  return <PaymentProgress
    steps={[
      { label: approval?.method === 'mandate' ? `Tự duyệt theo quy tắc chi tiền v${approval.mandate_version}` : approval?.method === 'bulk' ? 'Bạn duyệt hàng loạt' : 'Bạn duyệt (đã xác thực)', meta: approval && shortTime(approval.created_at), state: 'done' },
      { label: future ? `Hẹn trả ${dayLabel(due)}` : 'Đến ngày trả', meta: future ? 'Thủ quỹ xếp theo hạn trả để giữ tiền trong ví lâu nhất' : undefined, state: stepState(!future, false) },
      { label: 'Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức', meta: live?.authorized_at ? shortTime(live.authorized_at) : undefined, state: stepState(!!live, !future && !live) },
      { label: `${CHANNEL[live?.channel ?? approval?.channel ?? 'bank_transfer']} qua MoMo`, meta: live ? `Nội dung: ${live.transfer_memo}` : undefined, state: stepState(live?.status === 'settled', invoice.status === 'paying') },
    ]}
    error={error}
    onPayNow={future ? () => run(() => core.payNow(invoice.invoice_id)) : undefined}
    onCancel={invoice.status === 'scheduled' ? () => run(() => core.cancelPayment(invoice.invoice_id)) : undefined}
  />
}

const APPROVAL_LABEL = { single: 'Duyệt từng khoản', bulk: 'Duyệt hàng loạt', mandate: 'Tự duyệt theo quy tắc chi tiền' }
const merchantTime = (at: string) => new Date(at).toLocaleString('vi-VN', {
  hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit',
})

function RealPaymentProgress({ invoice }: { invoice: MerchantInvoiceView }) {
  const qc = useQueryClient()
  const { invoice_id: id, status, scheduled_for, payment, approval, allowed_actions } = invoice
  const action = useMutation({
    mutationFn: (run: (id: string) => Promise<unknown>) => run(id),
    onSuccess: () => invalidateInvoice(qc, id),
  })
  const settled = payment?.status === 'settled'
  const executing = payment ? payment.status === 'executing' : status === 'paying'
  const authorized = settled || executing || payment?.status === 'authorized'
  const dateReached = authorized || payment?.status === 'created' || status === 'paying' || status === 'paid'
  const auto = status === 'auto_pay_eligible'
  const approved = approval && approval.status !== 'superseded' ? approval : null
  return <PaymentProgress
    steps={[
      { label: approved ? APPROVAL_LABEL[approved.method] : auto ? 'Chờ tự duyệt theo quy tắc chi tiền' : 'Đã duyệt', meta: approved ? merchantTime(approved.created_at) : undefined, state: stepState(!!approved || !auto, false) },
      { label: scheduled_for ? `Hẹn trả ${dayLabel(scheduled_for)}` : 'Đến ngày trả', state: stepState(dateReached, false) },
      { label: 'Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức', state: stepState(authorized, payment?.status === 'created') },
      { label: payment ? `${CHANNEL[payment.channel]} qua MoMo` : 'Chi qua MoMo', state: stepState(settled, executing) },
    ]}
    error={action.error ? actionError(action.error) : null}
    busy={action.isPending}
    onPayNow={allowed_actions.includes('pay_now') ? () => action.mutate(payInvoiceNow) : undefined}
    onCancel={allowed_actions.includes('cancel_payment') ? () => action.mutate(cancelInvoicePayment) : undefined}
  />
}

function PaymentProgress({ steps, error, busy, onPayNow, onCancel }: {
  steps: Step[]; error: string | null; busy?: boolean; onPayNow?: () => void; onCancel?: () => void
}) {
  return (
    <div className="space-y-3">
      <Steps steps={steps} />
      <ErrorLine error={error} />
      {(onPayNow || onCancel) && (
        <div className="flex gap-2">
          {onPayNow && <Button variant="primary" className="flex-1" disabled={busy} onClick={onPayNow}>Trả ngay hôm nay</Button>}
          {onCancel && <Button variant="outline" className={cn(!onPayNow && 'flex-1')} disabled={busy} onClick={onCancel}>Hủy lịch trả</Button>}
        </div>
      )}
    </div>
  )
}

function SandboxReceipt({ invoice }: { invoice: Invoice }) {
  const s = useSandbox()
  const entry = s.ledger.find((e) => e.invoice_id === invoice.invoice_id && (e.kind === 'payment' || e.kind === 'escrow_release'))
  if (!entry) return null
  const acc = s.accounts.find((a) => a.vendor_account_id === entry.payee_account_id)
  return <Receipt
    amount={entry.amount_vnd}
    payee={acc?.account_name ?? ''}
    account={acc?.kind === 'card_merchant' ? `Thẻ ảo, cửa hàng ${acc.merchant_id}` : `${acc?.bank_name} ${acc?.account_number}`}
    channel={CHANNEL[entry.channel]}
    memo={entry.memo}
    time={`${shortTime(entry.at)} ${fmtDate(entry.at.slice(0, 10))}`}
    balance={entry.balance_after_vnd}
  />
}

function RealReceipt({ invoice: { payment, approval } }: { invoice: MerchantInvoiceView }) {
  return <Receipt
    channel={payment ? CHANNEL[payment.channel] : undefined}
    time={payment?.settled_at ? merchantTime(payment.settled_at) : undefined}
    approved={approval && approval.status !== 'superseded' ? `${APPROVAL_LABEL[approval.method]} · ${merchantTime(approval.created_at)}` : undefined}
  />
}

function Receipt({ amount, payee, account, channel, memo, time, balance, approved }: {
  amount?: number; payee?: string; account?: string; channel?: string; memo?: string
  time?: string; balance?: number; approved?: string
}) {
  const rows: [string, ReactNode][] = []
  if (payee !== undefined) rows.push(['Người nhận', payee])
  if (account !== undefined) rows.push(['Tài khoản', account])
  if (channel !== undefined) rows.push(['Kênh', channel])
  if (memo !== undefined) rows.push(['Nội dung', memo])
  if (time !== undefined) rows.push(['Thời gian', time])
  if (balance !== undefined) rows.push(['Số dư sau', <span key="balance" className="tabular-nums">{vnd(balance)}</span>])
  if (approved !== undefined) rows.push(['Phê duyệt', approved])
  return (
    <motion.section initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} aria-label="Biên nhận chi tiền" className="space-y-2.5">
      <p className="flex items-center gap-2 text-[15px] font-semibold text-green">
        <span className="grid size-6 place-items-center rounded-full bg-green text-surface"><Check size={14} strokeWidth={3} aria-hidden /></span>
        Đã chi{amount !== undefined && ` ${vnd(amount)}`}
      </p>
      {rows.length > 0 && <Rows rows={rows} />}
    </motion.section>
  )
}

// ---------- reject with a correction request ----------
const REJECT_REASONS = ['PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM', 'NO_GOODS_RECEIPT', 'DUPLICATE_INVOICE'] as const

export function RejectFlow({ invoice, onCancel }: { invoice: Invoice; onCancel: () => void }) {
  const { error, run } = useRun()
  return <RejectionForm
    invoice={invoice}
    onCancel={onCancel}
    error={error}
    draftFor={(reason) => core.adjustmentDraft(invoice, reason)}
    onReject={(reason, note) => run(() => core.reject(invoice.invoice_id, reason, note ?? null))}
  />
}

function RealRejectFlow({ invoice, onCancel }: { invoice: Invoice; onCancel: () => void }) {
  const qc = useQueryClient()
  const id = invoice.invoice_id
  const [reason, setReason] = useState<RejectReason>(REJECT_REASONS.find((r) => invoice.reason_codes.includes(r)) ?? 'OTHER')
  const key = ['adjustment-request', id]
  const hasFraud = invoice.reason_codes.some((code) => core.FRAUD_SIGNALS.includes(code))
  const adjustment = useQuery({
    queryKey: [...key, reason],
    queryFn: () => getAdjustmentRequest(id, reason),
    enabled: !hasFraud && !!invoice.vendor_id && reason !== 'OTHER',
    retry: false,
  })
  const reject = useMutation({
    mutationFn: ({ reason, note }: { reason: RejectReason; note?: string }) => rejectInvoice(id, reason, note),
    onSuccess: (result) => {
      qc.setQueryData(key, result.adjustment_request)
      return invalidateInvoice(qc, id)
    },
  })
  return <RejectionForm
    invoice={invoice}
    onCancel={onCancel}
    error={feedbackOf(reject.error, adjustment.error)}
    busy={reject.isPending}
    selectedReason={reason}
    onReasonChange={setReason}
    draftFor={() => !hasFraud && invoice.vendor_id && reason !== 'OTHER' ? adjustment.isFetching ? undefined : adjustment.data : null}
    onReject={(reason, note) => reject.mutate({ reason, note })}
  />
}

function RejectionForm({ invoice, onCancel, error, busy = false, draftFor, onReject, selectedReason, onReasonChange }: {
  invoice: Invoice
  onCancel: () => void
  error: string | null
  busy?: boolean
  selectedReason?: RejectReason
  onReasonChange?: (reason: RejectReason) => void
  draftFor: (reason: RejectReason) => AdjustmentLetter | null | undefined
  onReject: (reason: RejectReason, note?: string) => void
}) {
  const fits = REJECT_REASONS.filter((r) => invoice.reason_codes.includes(r))
  const [localReason, setReason] = useState<RejectReason>(fits[0] ?? 'OTHER')
  const reason = selectedReason ?? localReason
  const [note, setNote] = useState('')
  const draft = draftFor(reason)
  return (
    <div className="space-y-3">
      <label className="block text-[13px]">
        <span className="text-xs text-muted">Lý do từ chối</span>
        <select value={reason} onChange={(e) => (onReasonChange ?? setReason)(e.target.value as RejectReason)} className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3">
          {[...fits, 'OTHER' as const].map((r) => <option key={r} value={r}>{r === 'OTHER' ? 'Lý do khác' : reasonLabel(r)}</option>)}
        </select>
      </label>
      <label className="block text-[13px]">
        <span className="text-xs text-muted">Ghi chú (không bắt buộc)</span>
        <input value={note} onChange={(e) => setNote(e.target.value)} className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
      </label>
      {draft ? <AdjustmentPreview subject={draft.subject} body={draft.body} /> : draft === null && <p className="text-xs text-muted">{invoice.reason_codes.some((code) => core.FRAUD_SIGNALS.includes(code))
        ? 'Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.'
        : 'Lý do này không cần hóa đơn điều chỉnh.'}</p>}
      <ErrorLine error={error} />
      <div className="flex gap-2">
        <Button variant="primary" className="flex-1" disabled={busy} onClick={() => onReject(reason, note.trim() || undefined)}>Từ chối hóa đơn</Button>
        <Button variant="outline" onClick={onCancel}>Hủy</Button>
      </div>
    </div>
  )
}

function AdjustmentPreview({ subject, body }: { subject: string; body: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="rounded-xl border border-line">
      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
        <p className="min-w-0 flex-1 truncate text-[13px] font-medium">{subject}</p>
        <Button size="sm" variant="ghost" aria-label="Sao chép thư" onClick={() => navigator.clipboard?.writeText(`${subject}\n\n${body}`).then(() => setCopied(true))}>
          <Copy size={14} aria-hidden /> {copied ? 'Đã chép' : 'Chép'}
        </Button>
      </div>
      <p className="max-h-56 overflow-y-auto px-3 py-2 text-[13px] leading-relaxed whitespace-pre-line">{body}</p>
      <p className="border-t border-line px-3 py-1.5 text-[11.5px] text-muted">Số liệu do hệ thống điền từ hợp đồng, không do AI viết. Bạn tự gửi cho người bán.</p>
    </div>
  )
}

function SandboxRejected({ invoice }: { invoice: Invoice }) {
  const s = useSandbox()
  const adj = s.adjustments.find((a) => a.invoice_id === invoice.invoice_id)
  const flagged = s.trace.some((t) => t.invoice_id === invoice.invoice_id && t.event === 'indicator.flagged')
  return <Rejected rejection={invoice.rejected} flagged={flagged} adj={core.adjustmentApplies(invoice, invoice.rejected?.reason_code) ? adj : null} />
}

function RealRejected({ invoiceId }: { invoiceId: string }) {
  const adjustment = useQuery({
    queryKey: ['adjustment-request', invoiceId],
    queryFn: () => getAdjustmentRequest(invoiceId),
    retry: false,
  })
  return <Rejected adj={adjustment.data} error={adjustment.error ? loadError(adjustment.error) : null} />
}

function Rejected({ rejection, flagged, adj, error = null }: {
  rejection?: Invoice['rejected']; flagged?: boolean; adj?: AdjustmentLetter | null; error?: string | null
}) {
  return (
    <div className="space-y-2.5">
      <Notice tone="muted">Đã từ chối{rejection ? ` lúc ${shortTime(rejection.at)}: ${rejection.reason_code === 'OTHER' ? 'lý do khác' : reasonLabel(rejection.reason_code).toLowerCase()}` : ''}{rejection?.note ? ` (${rejection.note})` : ''}. Không có khoản chi nào.</Notice>
      {flagged && <Notice tone="green">Dấu hiệu lừa đảo đã gửi ẩn danh cho mạng cảnh báo chéo của MoMo để bảo vệ các cửa hàng khác.</Notice>}
      {adj && <AdjustmentPreview subject={adj.subject} body={adj.body} />}
      <ErrorLine error={error} />
    </div>
  )
}

// ---------- red invoice: the one way to unlock ----------
function SandboxUnlock({ invoice, onAsk }: { invoice: Invoice; onAsk?: (bot: BotId) => void }) {
  return <Unlock
    invoice={invoice}
    renderReject={(onCancel) => <RejectFlow invoice={invoice} onCancel={onCancel} />}
    accountChange={<SandboxAccountChange invoice={invoice} onAsk={onAsk} />}
    escrow={<SandboxEscrowSetup invoice={invoice} />}
  />
}

function Unlock({ invoice, renderReject, accountChange, escrow }: {
  invoice: Invoice; renderReject?: RenderFlow; accountChange?: ReactNode; escrow?: ReactNode
}) {
  const [rejecting, setRejecting] = useState(false)
  const way = unlockOf(invoice.reason_codes)
  if (rejecting && renderReject) return renderReject(() => setRejecting(false))
  return (
    <div className="space-y-3">
      <Notice tone="red" icon={<Lock size={15} />}>{way ? UNLOCK_TEXT[way] : 'Hóa đơn đang bị khóa'}. Cổng thanh toán PayMatch không cho chi hóa đơn đỏ, kể cả khi bạn bấm duyệt.</Notice>
      {way === 'account_change' && accountChange}
      {way === 'escrow' && escrow}
      {renderReject && <Button variant="outline" className="w-full" onClick={() => setRejecting(true)}>Từ chối hóa đơn</Button>}
    </div>
  )
}

function SandboxAccountChange({ invoice, onAsk }: { invoice: Invoice; onAsk?: (bot: BotId) => void }) {
  const s = useSandbox()
  const [signing, setSigning] = useState(false)
  const { error, run } = useRun()
  const vendor = s.vendors.find((v) => v.vendor_id === invoice.vendor_id)
  const v = s.verifications.find((x) => x.vendor_id === invoice.vendor_id && x.target_status === 'verified' && x.status !== 'approved')
  const current = s.accounts.find((a) => a.vendor_id === invoice.vendor_id && a.status === 'verified' && a.kind === 'bank_account')
  if (!vendor) return null
  return <AccountChange
    vendorName={vendor.name}
    phone={vendor.phone_on_file}
    current={current && `${current.bank_name} ${current.account_number}`}
    verification={v}
    error={error}
    onAsk={onAsk}
    onRecord={v && ((result) => run(() => core.recordCallback(v.verification_id, result)))}
    onReject={v && (() => run(() => core.rejectVerification(v.verification_id, DENIED_ACCOUNT_NOTE)))}
    onApprove={() => setSigning(true)}
    renderSigning={v && signing ? (summary) => <StepUp
      actionHash={core.verificationActionHash(v.verification_id)}
      summary={summary}
      onCancel={() => setSigning(false)}
      onProof={(proof) => {
        if (!run(() => core.approveVerification(v.verification_id, proof))) setSigning(false)
      }}
    /> : undefined}
  />
}

const DENIED_ACCOUNT_NOTE = 'Người bán xác nhận không yêu cầu đổi'

function RealAccountChange({ vendorId, invoiceId, onAsk }: { vendorId: string; invoiceId: string; onAsk?: (bot: BotId) => void }) {
  const qc = useQueryClient()
  const owner = readSession()?.user.role === 'owner'
  const vendorKey = ['vendor', vendorId]
  const verificationsKey = ['vendor-verifications', vendorId]
  const vendor = useQuery({ queryKey: vendorKey, queryFn: () => getVendor(vendorId), retry: false })
  const verification = useQuery({ queryKey: verificationsKey, queryFn: () => getLatestAccountChange(vendorId), retry: false })
  const [signing, setSigning] = useState<{ id: string; actionHash: string } | null>(null)
  const write = useMutation({
    mutationFn: (execute: () => Promise<unknown>) => execute(),
    onSettled: () => Promise.all([
      qc.invalidateQueries({ queryKey: vendorKey }),
      qc.invalidateQueries({ queryKey: verificationsKey }),
      invalidateInvoice(qc, invoiceId),
    ]),
  })
  const preview = useMutation({
    mutationFn: (id: string) => previewVendorVerification(id),
    onSuccess: ({ action_hash }, id) => setSigning({ id, actionHash: action_hash }),
  })
  const message = feedbackOf(write.error, preview.error ?? vendor.error ?? verification.error)
  if (!vendor.data || verification.data === undefined || vendor.isError || verification.isError) return <ErrorLine error={message} />

  const v = verification.data
  const current = vendor.data.accounts.find((account) => account.status === 'verified' && account.kind === 'bank_account')
  return <AccountChange
    vendorName={vendor.data.name}
    phone={vendor.data.phone_on_file_masked}
    current={current && `${current.bank_name ?? current.bank_code ?? ''} ${current.account_number_masked ?? ''}`.trim()}
    verification={v && { ...v, proposed_account: { ...v.proposed_account, bank_name: v.proposed_account.bank_code } }}
    error={message}
    busy={write.isPending || preview.isPending}
    onAsk={onAsk}
    onCreate={(account) => write.mutate(() => createAccountChange(vendorId, invoiceId, account))}
    onRecord={v ? (result) => {
      preview.reset()
      write.mutate(() => recordVendorCallback(v.verification_id, result))
    } : undefined}
    onReject={v && owner ? () => write.mutate(() => rejectVendorVerification(v.verification_id, DENIED_ACCOUNT_NOTE)) : undefined}
    onApprove={v && owner ? () => {
      write.reset()
      preview.mutate(v.verification_id)
    } : undefined}
    renderSigning={owner && v && signing?.id === v.verification_id ? (summary) => <RealStepUp
      actionHash={signing.actionHash}
      summary={summary}
      onCancel={() => setSigning(null)}
      onProof={async (proof) => {
        try {
          await write.mutateAsync(() => approveVendorVerification(signing.id, proof))
        } finally {
          setSigning(null)
        }
      }}
    /> : undefined}
  />
}

function ProposedAccountForm({ busy, submitLabel, onSubmit }: { busy?: boolean; submitLabel: string; onSubmit: (account: ProposedAccount) => void }) {
  return (
    <form className="space-y-2" onSubmit={(event) => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      const bank_code = String(fields.get('bank_code')).trim()
      const account_number = String(fields.get('account_number')).trim()
      const account_name = String(fields.get('account_name')).trim()
      if (!busy && bank_code && account_number && account_name) onSubmit({ bank_code, account_number, account_name })
    }}>
      <label className="block">
        <span className="text-xs text-muted">Mã ngân hàng</span>
        <input name="bank_code" required className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
      </label>
      <label className="block">
        <span className="text-xs text-muted">Số tài khoản</span>
        <input name="account_number" inputMode="numeric" required className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
      </label>
      <label className="block">
        <span className="text-xs text-muted">Tên chủ tài khoản</span>
        <input name="account_name" required className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
      </label>
      <Button type="submit" variant="primary" className="w-full" disabled={busy}>{submitLabel}</Button>
    </form>
  )
}

function AccountChange({ vendorName, phone, current, verification: v, error, busy, onAsk, onCreate, onRecord, onReject, onApprove, renderSigning }: {
  vendorName: string
  phone: string
  current?: string
  verification?: {
    status: 'pending' | 'approved' | 'rejected'
    proposed_account: { bank_name: string; account_number: string; account_name: string }
    callback: { result: CallbackResult } | null
  } | null
  error: string | null
  busy?: boolean
  onAsk?: (bot: BotId) => void
  onCreate?: (account: ProposedAccount) => void
  onRecord?: (result: CallbackResult) => void
  onReject?: () => void
  onApprove?: () => void
  renderSigning?: (summary: string) => ReactNode
}) {
  if (!v) return <>
    <p className="text-[13px] text-muted">Chưa có yêu cầu đổi tài khoản nào được ghi nhận cho người bán này.</p>
    {onCreate && <ProposedAccountForm busy={busy} submitLabel="Ghi nhận yêu cầu đổi tài khoản" onSubmit={onCreate} />}
    <ErrorLine error={error} />
  </>
  if (v.status === 'rejected')
    return <>
      <Notice tone="muted">Bạn đã không chấp nhận tài khoản mới; tài khoản cũ giữ nguyên. Hóa đơn vẫn khóa vì tin nhắn đổi tài khoản: nếu người bán gửi lại hóa đơn sạch thì duyệt hóa đơn đó, hóa đơn này nên từ chối.</Notice>
      <ErrorLine error={error} />
    </>
  const result = v.callback?.result
  return (
    <div className="space-y-3 text-[13px]">
      <Rows
        rows={[
          ['Đang dùng', current || 'Chưa có'],
          ['Đề nghị đổi', `${v.proposed_account.bank_name} ${v.proposed_account.account_number}, ${v.proposed_account.account_name}`],
        ]}
      />
      <Steps
        steps={[
          { label: `Gọi số lưu trong hợp đồng: ${phone}`, meta: 'Không gọi số trong tin nhắn hay trên hóa đơn', state: result === 'confirmed' ? 'done' : 'running' },
          { label: 'Xác thực để cập nhật danh bạ', meta: 'Tài khoản cũ ngừng dùng, hóa đơn được điều tra lại', state: result === 'confirmed' ? 'running' : 'todo' },
        ]}
      />
      {!result || result === 'not_reachable' ? (
        <div className="space-y-1.5">
          {result === 'not_reachable' && <Notice tone="amber">Lần gọi trước không liên lạc được. Gọi lại trước khi làm gì tiếp.</Notice>}
          <p className="text-xs text-muted">Kết quả cuộc gọi</p>
          <div className="grid gap-1.5">
            <Button variant="outline" size="sm" disabled={busy} onClick={() => onRecord?.('confirmed')}>Người bán xác nhận có đổi tài khoản</Button>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => onRecord?.('denied_by_vendor')}>Người bán nói không hề yêu cầu đổi</Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => onRecord?.('not_reachable')}>Không liên lạc được</Button>
          </div>
        </div>
      ) : result === 'denied_by_vendor' ? (
        <div className="space-y-2">
          <Notice tone="red" icon={<CircleAlert size={15} />}>Người bán không yêu cầu đổi: tin nhắn là giả mạo. Không chuyển vào tài khoản mới.</Notice>
          {onReject && <Button variant="outline" className="w-full" disabled={busy} onClick={onReject}>Ghi nhận và giữ tài khoản cũ</Button>}
          {onAsk && <Button variant="ghost" size="sm" className="w-full" onClick={() => onAsk('fraud-control')}>Hỏi Chống gian lận nên làm gì tiếp</Button>}
        </div>
      ) : renderSigning ? (
        renderSigning(`đổi tài khoản nhận của ${vendorName} sang ${v.proposed_account.bank_name} ${v.proposed_account.account_number}`)
      ) : (
        onApprove && <Button variant="primary" className="w-full" disabled={busy} onClick={onApprove}>Xác thực đổi tài khoản</Button>
      )}
      <ErrorLine error={error} />
    </div>
  )
}

const NO_VENDOR_TEXT = 'Người bán chưa có trong danh bạ: thêm nhà cung cấp trước khi đặt cọc.'
const NO_PO_TEXT = 'Cần một đơn đặt hàng để đặt cọc tạm giữ; hóa đơn này không gắn đơn đặt nào.'

function SandboxEscrowSetup({ invoice }: { invoice: Invoice }) {
  const s = useSandbox()
  const [signing, setSigning] = useState<'account' | 'escrow' | null>(null)
  const { error, run } = useRun()
  const po = s.purchaseOrders.find((p) => p.purchase_order_id === invoice.purchase_order_id)
  const account = s.accounts.find((a) => a.vendor_id === invoice.vendor_id && ['escrow_only', 'verified'].includes(a.status))
  const pending = s.verifications.find((x) => x.vendor_id === invoice.vendor_id && x.target_status === 'escrow_only' && x.status === 'pending')
  if (invoice.reason_codes.includes('UNKNOWN_VENDOR') || !invoice.vendor_id) return <p className="text-[13px] text-muted">{NO_VENDOR_TEXT}</p>
  if (!po) return <p className="text-[13px] text-muted">{NO_PO_TEXT}</p>
  const preview = account ? core.escrowPreview(po.purchase_order_id, account.vendor_account_id) : null
  return <EscrowSetup
    po={{ total_vnd: po.total_vnd, item: po.lines[0]?.name.toLowerCase() }}
    account={account && `${account.bank_name} ${account.account_number}, ${account.account_name}`}
    pending={pending && `${pending.proposed_account.bank_name} ${pending.proposed_account.account_number}, ${pending.proposed_account.account_name}`}
    expiresOn={preview?.expires_on ?? undefined}
    preview={preview}
    error={error}
    onStartAccount={() => setSigning('account')}
    onStartEscrow={() => setSigning('escrow')}
    renderAccountSigning={pending && signing === 'account' ? (note) => <StepUp
      actionHash={core.verificationActionHash(pending.verification_id)}
      summary={`ghi nhận ${pending.proposed_account.bank_name} ${pending.proposed_account.account_number} chỉ để nhận cọc`}
      onCancel={() => setSigning(null)}
      onProof={(proof) => run(() => core.approveVerification(pending.verification_id, proof, note)) ?? setSigning(null)}
    /> : undefined}
    renderEscrowSigning={account && preview && signing === 'escrow' ? () => <StepUp
      actionHash={preview.action_hash}
      summary={`đặt cọc ${vnd(preview.amount_vnd)} vào ${account.bank_name} ${account.account_number}`}
      onCancel={() => setSigning(null)}
      onProof={(proof) => run(() => core.createEscrow({ purchase_order_id: po.purchase_order_id, vendor_account_id: account.vendor_account_id, source_invoice_id: invoice.invoice_id, auth_proof: proof })) ?? setSigning(null)}
    /> : undefined}
  />
}

function RealEscrowSetup({ invoice }: { invoice: InvoiceView }) {
  const qc = useQueryClient()
  const owner = readSession()?.user.role === 'owner'
  const { vendor_id: vendorId, purchase_order_id: poId } = invoice
  const known = !!vendorId && !invoice.reason_codes.includes('UNKNOWN_VENDOR')
  const businessClock = useBusinessClock()
  const today = businessClock.data?.today
  const [expiresOn, setExpiresOn] = useState('')
  const [accountSigning, setAccountSigning] = useState<{ id: string; note: string; actionHash: string } | null>(null)
  const [escrowSigning, setEscrowSigning] = useState(false)
  const po = useQuery({ queryKey: ['purchase-order', poId], queryFn: () => getPurchaseOrder(poId!), enabled: known && !!poId, retry: false })
  const vendor = useQuery({ queryKey: ['vendor', vendorId], queryFn: () => getVendor(vendorId!), enabled: known, retry: false })
  const pending = useQuery({ queryKey: ['vendor-verifications', vendorId, 'escrow_only'], queryFn: () => getPendingEscrowAccount(vendorId!), enabled: known, retry: false })
  const account = vendor.data?.accounts.find((a) => a.kind === 'bank_account' && (a.status === 'escrow_only' || a.status === 'verified'))
  const amount = po.data?.total_vnd
  const preview = useQuery({
    queryKey: ['escrow-preview', poId, account?.vendor_account_id, amount],
    queryFn: () => getEscrowPreview(poId!, account!.vendor_account_id, amount!),
    enabled: owner && !!account && amount !== undefined,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  })
  const write = useMutation({
    mutationFn: (execute: () => Promise<unknown>) => execute(),
    onSettled: () => Promise.all([
      qc.invalidateQueries({ queryKey: ['vendor', vendorId] }),
      qc.invalidateQueries({ queryKey: ['vendor-verifications', vendorId] }),
      qc.invalidateQueries({ queryKey: ['purchase-order', poId] }),
      qc.invalidateQueries({ queryKey: ['escrow-preview'] }),
      qc.invalidateQueries({ queryKey: ['escrow'] }),
      invalidateInvoice(qc, invoice.invoice_id),
    ]),
  })
  const previewAccount = useMutation({
    mutationFn: ({ id, note }: { id: string; note: string }) => previewVendorVerification(id, note),
    onSuccess: ({ action_hash }, { id, note }) => setAccountSigning({ id, note, actionHash: action_hash }),
  })
  if (!today) return <div><ErrorLine error={businessClock.error ? operationMessage(businessClock.error, 'read') : null} /><p role="status">Đang tải ngày nghiệp vụ…</p><Button onClick={() => businessClock.refetch()}>Tải lại ngày nghiệp vụ</Button></div>
  if (!known) return <p className="text-[13px] text-muted">{NO_VENDOR_TEXT}</p>
  if (!poId) return <p className="text-[13px] text-muted">{NO_PO_TEXT}</p>
  const message = feedbackOf(write.error, previewAccount.error ?? po.error ?? vendor.error ?? pending.error ?? preview.error)
  if (!po.data || !vendor.data || pending.data === undefined) return <ErrorLine error={message} />

  const label = (a: VendorAccount) => `${a.bank_name ?? a.bank_code ?? ''} ${a.account_number_masked ?? ''}, ${a.account_name}`.trim()
  const p = pending.data
  const busy = write.isPending || previewAccount.isPending
  return <EscrowSetup
    po={{ total_vnd: po.data.total_vnd }}
    account={account && label(account)}
    pending={p ? `${p.proposed_account.bank_code} ${p.proposed_account.account_number}, ${p.proposed_account.account_name}` : undefined}
    expiresOn={expiresOn || undefined}
    preview={preview.data && { ...preview.data, amount_vnd: po.data.total_vnd }}
    busy={busy}
    error={message}
    accountForm={<ProposedAccountForm busy={busy} submitLabel="Ghi nhận tài khoản công ty (chỉ nhận cọc)" onSubmit={(proposed) => write.mutate(() => createAccountChange(vendorId!, invoice.invoice_id, proposed, 'escrow_only'))} />}
    expiryField={<label className="block">
      <span className="text-xs text-muted">Ngày hết hạn cọc, quá hạn tự hoàn về ví</span>
      <input type="date" min={today} value={expiresOn} onChange={(e) => setExpiresOn(e.target.value)} className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
    </label>}
    onStartAccount={p && owner ? (note) => {
      write.reset()
      previewAccount.mutate({ id: p.verification_id, note })
    } : undefined}
    onStartEscrow={owner && expiresOn && preview.data ? () => {
      write.reset()
      setEscrowSigning(true)
    } : undefined}
    renderAccountSigning={p && accountSigning?.id === p.verification_id ? () => <RealStepUp
      actionHash={accountSigning.actionHash}
      summary={`ghi nhận ${p.proposed_account.bank_code} ${p.proposed_account.account_number} chỉ để nhận cọc`}
      onCancel={() => setAccountSigning(null)}
      onProof={async (proof) => {
        try {
          await write.mutateAsync(() => approveVendorVerification(accountSigning.id, proof, accountSigning.note))
        } finally {
          setAccountSigning(null)
        }
      }}
    /> : undefined}
    renderEscrowSigning={account && preview.data && escrowSigning ? () => <RealStepUp
      actionHash={preview.data.action_hash}
      summary={`đặt cọc ${vnd(po.data.total_vnd)} vào ${label(account)}`}
      onCancel={() => setEscrowSigning(false)}
      onProof={async (proof) => {
        try {
          await write.mutateAsync(() => createEscrow({
            purchase_order_id: po.data.purchase_order_id, vendor_account_id: account.vendor_account_id, amount_vnd: po.data.total_vnd,
            expires_on: expiresOn, source_invoice_id: invoice.invoice_id, auth_proof: proof,
          }))
        } finally {
          setEscrowSigning(false)
        }
      }}
    /> : undefined}
  />
}

function EscrowSetup({ po, account, pending, expiresOn, preview, busy, error, accountForm, expiryField, onStartAccount, onStartEscrow, renderAccountSigning, renderEscrowSigning }: {
  po: { total_vnd: number; item?: string }
  account?: string
  pending?: string
  expiresOn?: string
  preview?: { amount_vnd: number; gate_decision: string; gate_reasons: { code: string; detail: string }[] } | null
  busy?: boolean
  error: string | null
  accountForm?: ReactNode
  expiryField?: ReactNode
  onStartAccount?: (note: string) => void
  onStartEscrow?: () => void
  renderAccountSigning?: (note: string) => ReactNode
  renderEscrowSigning?: () => ReactNode
}) {
  const [note, setNote] = useState('')
  return (
    <div className="space-y-3 text-[13px]">
      <p className="leading-relaxed text-muted">Cọc nằm ở MoMo, không tới tay người bán. Chỉ giải ngân khi quán xác nhận nhận đủ hàng và bạn duyệt; quá hạn thì tự hoàn về ví.</p>
      <Steps
        steps={[
          { label: 'Ghi nhận tài khoản công ty của người bán (chỉ nhận cọc)', meta: account ?? pending ?? 'Chưa có, xin người bán tài khoản đứng tên công ty', state: account ? 'done' : 'running' },
          { label: `Đặt cọc ${vnd(po.total_vnd)} cho đơn đặt ${po.item ?? 'hàng'}`, meta: expiresOn ? `Hết hạn ${dayLabel(expiresOn)}` : undefined, state: account ? 'running' : 'todo' },
          { label: 'Quán xác nhận nhận hàng, bạn duyệt giải ngân', state: 'todo' },
        ]}
      />
      {!account && !pending && accountForm}
      {!account && pending && (renderAccountSigning?.(note) ?? (
        <div className="space-y-2">
          <label className="block">
            <span className="text-xs text-muted">Bằng chứng tài khoản đứng tên công ty</span>
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Ví dụ: đã đối chiếu giấy phép kinh doanh và sao kê" className="mt-1 h-10 w-full rounded-xl border border-line bg-surface px-3" />
          </label>
          <Button variant="primary" className="w-full" disabled={!note.trim() || busy || !onStartAccount} onClick={() => onStartAccount?.(note.trim())}>Xác thực ghi nhận tài khoản</Button>
        </div>
      ))}
      {account && preview && (renderEscrowSigning?.() ?? (
        <>
          {preview.gate_decision === 'DENY' && <Notice tone="red">{preview.gate_reasons.map((r) => displayText(r.detail)).join(' ')}</Notice>}
          {expiryField}
          <Button variant="primary" className="w-full" disabled={preview.gate_decision === 'DENY' || busy || !onStartEscrow} onClick={onStartEscrow}>
            <Landmark size={15} aria-hidden /> Đặt cọc tạm giữ {vnd(preview.amount_vnd)}
          </Button>
        </>
      ))}
      <ErrorLine error={error} />
    </div>
  )
}

function SandboxEscrowHeld({ invoice }: { invoice: Invoice }) {
  const s = useSandbox()
  const { error, run } = useRun()
  const escrow = s.escrows.find((e) => e.purchase_order_id === invoice.purchase_order_id && e.status === 'held')
  const po = s.purchaseOrders.find((p) => p.purchase_order_id === invoice.purchase_order_id)
  const gr = s.receipts.find((r) => r.purchase_order_id === invoice.purchase_order_id)
  const approved = s.approvals.some((a) => a.invoice_id === invoice.invoice_id && a.status === 'active' && a.channel === 'escrow')
  const store = s.stores.find((x) => x.store_id === po?.store_id)?.name
  if (!escrow || !po) return null
  return <EscrowHeld
    amount_vnd={escrow.amount_vnd}
    expiresOn={escrow.expires_on}
    store={store}
    receipt={gr && { meta: `${gr.confirmed_by}, ${shortTime(gr.confirmed_at)}` }}
    approved={approved}
    goods={po.lines.map((l) => `${l.quantity} ${l.name.toLowerCase()}`).join(', ')}
    error={error}
    onConfirm={() => run(() => core.confirmGoodsReceipt(po.purchase_order_id, po.lines.map((l) => ({ sku: l.sku, quantity_received: l.quantity })), `Quản lý ${store}`))}
    renderApprove={(onCancel) => <ApproveFlow invoice={invoice} onCancel={onCancel} />}
  />
}

function RealEscrowHeld({ invoice }: { invoice: MerchantInvoiceView }) {
  const qc = useQueryClient()
  const user = readSession()?.user
  const owner = user?.role === 'owner'
  const storeManager = user?.role === 'store_manager'
  const id = invoice.invoice_id
  const poId = invoice.purchase_order_id
  const escrowId = invoice.escrow?.escrow_id
  const [staleError, setStaleError] = useState<string | null>(null)
  const escrow = useQuery({ queryKey: ['escrow', escrowId], queryFn: () => getEscrow(escrowId!), enabled: !!escrowId && !storeManager, retry: false })
  const po = useQuery({ queryKey: ['purchase-order', poId], queryFn: () => getPurchaseOrder(poId!), enabled: !!poId, retry: false })
  const stores = useQuery({ queryKey: ['stores'], queryFn: listStores, staleTime: Infinity })
  // ApprovalSummary may not carry the channel; an escrow_held invoice can only be approved on the escrow channel.
  const approved = invoice.approval?.status === 'active' && (invoice.approval.channel ?? 'escrow') === 'escrow'
  const preview = useQuery({
    queryKey: ['approval-preview', id],
    queryFn: () => getApprovalPreview(id),
    enabled: owner && !approved,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  })
  const receive = useConfirmGoodsReceipt(poId ?? '', () => Promise.all([qc.invalidateQueries({ queryKey: ['escrow'] }), invalidateInvoice(qc, id)]))
  const order = po.data
  const receipt = order?.goods_receipts[0]
  useEffect(() => { if (receipt && poId) forgetReceiptKey(poId) }, [receipt, poId])
  // A refetch that shows the receipt settles an earlier unknown outcome.
  const receiveError = receipt ? null : receive.error
  const store = stores.data?.find((x) => x.store_id === order?.store_id)?.name
  const goods = order?.lines.map((l) => `${quantity(l.quantity)} ${l.name}`).join(', ') ?? ''
  if (po.isLoading || (!storeManager && escrow.isLoading)) return (
    <div role="status" className="space-y-3 motion-safe:animate-pulse">
      <span className="sr-only">Đang tải cọc tạm giữ</span>
      <div aria-hidden className="h-4 w-1/2 rounded bg-ground" />
      <div aria-hidden className="h-28 rounded-xl bg-ground" />
    </div>
  )
  if (storeManager) {
    if (!order) return <ErrorLine error={po.error ? loadError(po.error) : 'Không tải được đơn đặt hàng. Vui lòng thử lại.'} />
    if (!user.store_ids.includes(order.store_id)) return null
    return (
      <div className="space-y-3 text-[13px]">
        {receipt
          ? <Steps steps={[{ label: 'Đã xác nhận nhận hàng', meta: shortTime(receipt.confirmed_at), state: 'done' }]} />
          : <GoodsReceiptConfirm goods={goods} busy={receive.isPending} onConfirm={() => receive.mutate(order)} />}
        <ErrorLine error={receiveError ? actionError(receiveError) : null} />
      </div>
    )
  }
  const message = feedbackOf(receiveError, escrow.error ?? po.error ?? preview.error)
  if (!escrow.data || !order) return <ErrorLine error={message ?? 'Không tải được cọc tạm giữ. Vui lòng thử lại.'} />

  return <EscrowHeld
    amount_vnd={escrow.data.amount_vnd}
    expiresOn={escrow.data.expires_on}
    store={store}
    // confirmed_by is a user id with no name to show.
    receipt={receipt && { meta: shortTime(receipt.confirmed_at) }}
    approved={approved}
    goods={goods}
    busy={receive.isPending}
    approveLoading={preview.isFetching || preview.isError}
    error={staleError ?? message}
    onConfirm={owner ? () => receive.mutate(order) : undefined}
    renderApprove={owner ? (onCancel) => preview.data && <RealApproveFlow
      invoice={invoice}
      preview={preview.data}
      onCancel={onCancel}
      onStale={(stale) => {
        setStaleError(stale.message)
        onCancel()
        void preview.refetch()
      }}
    /> : undefined}
  />
}

function GoodsReceiptConfirm({ goods, busy, onConfirm, demoStore }: {
  goods: string; busy?: boolean; onConfirm: () => void; demoStore?: string
}) {
  return (
    <div className="rounded-xl border border-dashed border-line px-3 py-2.5">
      {demoStore && <p className="mb-2 text-xs text-muted">Môi trường thử: đóng vai quản lý {demoStore}</p>}
      <Button variant="outline" size="sm" className="w-full" disabled={busy} onClick={onConfirm}>
        <PackageCheck size={15} aria-hidden /> Xác nhận đã nhận đủ {goods}
      </Button>
    </div>
  )
}

function EscrowHeld({ amount_vnd, expiresOn, store, receipt, approved, goods, busy, approveLoading, error, onConfirm, renderApprove }: {
  amount_vnd: number
  expiresOn: string
  store?: string
  receipt?: { meta: string } | null
  approved: boolean
  goods: string
  busy?: boolean
  approveLoading?: boolean
  error: string | null
  onConfirm?: () => void
  renderApprove?: RenderFlow
}) {
  const [approving, setApproving] = useState(false)
  return (
    <div className="space-y-3 text-[13px]">
      <Steps
        steps={[
          { label: `Đang giữ cọc ${vnd(amount_vnd)} tại MoMo`, meta: `Hết hạn ${dayLabel(expiresOn)}, quá hạn tự hoàn về ví`, state: 'done' },
          { label: `${store} xác nhận nhận hàng`, meta: receipt?.meta, state: receipt ? 'done' : 'running' },
          { label: 'Bạn duyệt giải ngân', state: approved ? 'done' : receipt ? 'running' : 'todo' },
        ]}
      />
      {!receipt && onConfirm && (
        <GoodsReceiptConfirm goods={goods} busy={busy} onConfirm={onConfirm} demoStore={store} />
      )}
      {!approved && renderApprove && (approving ? renderApprove(() => setApproving(false)) : <Button variant="primary" className="w-full" disabled={approveLoading} onClick={() => setApproving(true)}>Duyệt giải ngân {vnd(amount_vnd)}</Button>)}
      {approved && !receipt && <Notice tone="muted">Đã duyệt. MoMo tự giải ngân ngay khi quán xác nhận nhận hàng.</Notice>}
      <ErrorLine error={error} />
    </div>
  )
}
