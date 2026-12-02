import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { getMe } from '../api/auth'
import { activeManifest, useBotDisplay, useBots } from '../api/bots'
import { ApiError } from '../api/http'
import { listStores } from '../api/invoices'
import {
  approveMemoryProposal,
  createBotMemory,
  createMemoryProposal,
  getBotMemory,
  listBotMemories,
  listMemoryProposals,
  rejectMemoryProposal,
  revokeBotMemory,
  updateBotMemory,
  type BotMemory,
  type BotMemoryRevisionAction,
  type BotMemorySourceKind,
  type BotMemoryStatus,
  type MemoryProposal,
  type MemoryProposalStatus,
  type MemoryProvenance,
  type MemorySubjectType,
} from '../api/memory'
import { operationMessage, uncertainWrite } from '../api/operation-errors'
import { listVendors } from '../api/purchase-orders'
import { cn } from '../lib/cn'
import { readSession } from '../lib/session'
import { BotAvatar } from './BotAvatar'
import { OperationError } from './Operations'
import { ActionFeedback } from './ui/action-feedback'
import { Button } from './ui/button'

const MEMORY_STATUS_LABEL: Record<BotMemoryStatus, { label: string; cls: string }> = {
  active: { label: 'Đang hiệu lực', cls: 'bg-green-soft text-green' },
  expired: { label: 'Hết hạn', cls: 'bg-ground text-muted' },
  superseded: { label: 'Đã thay thế', cls: 'bg-ground text-muted' },
  revoked: { label: 'Đã thu hồi', cls: 'bg-red-soft text-red' },
}

const PROPOSAL_STATUS_LABEL: Record<MemoryProposalStatus, { label: string; cls: string }> = {
  pending: { label: 'Chờ duyệt', cls: 'bg-amber-soft text-amber' },
  approved: { label: 'Đã duyệt', cls: 'bg-green-soft text-green' },
  rejected: { label: 'Đã từ chối', cls: 'bg-red-soft text-red' },
  expired: { label: 'Hết hạn chờ', cls: 'bg-ground text-muted' },
}

const PROVENANCE_LABEL: Record<MemoryProvenance, { label: string; cls: string }> = {
  trusted: { label: 'Nguồn tin cậy', cls: 'bg-ground text-ink' },
  untrusted: { label: 'Nguồn cần kiểm chứng', cls: 'bg-amber-soft text-amber' },
}

const SOURCE_KIND_LABEL: Record<BotMemorySourceKind, string> = {
  merchant_note: 'Ghi chú chủ chuỗi',
  merchant_proposal: 'Đề xuất kế toán',
  finding_proposal: 'Đề xuất từ kết quả điều tra',
}

const REVISION_ACTION_LABEL: Record<BotMemoryRevisionAction, string> = {
  created: 'Tạo mới',
  edited: 'Chỉnh sửa',
  superseded: 'Đã thay thế',
  revoked: 'Thu hồi',
}

const MAX_CONTENT = 500
const DEFAULT_TTL_DAYS = 180

function formatVnDate(iso: string) {
  return new Date(iso).toLocaleDateString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })
}

function formatVnDateTime(iso: string) {
  return new Date(iso).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })
}

function StaleBanner({ onRetry, busy }: { onRetry: () => unknown; busy: boolean }) {
  return (
    <p role="alert" className="rounded-lg bg-red-soft/60 px-3 py-2 text-xs text-red">
      Không tải lại được danh sách; đang hiện dữ liệu lần trước.{' '}
      <button type="button" className="underline" disabled={busy} onClick={() => void onRetry()}>
        Thử lại
      </button>
    </p>
  )
}

export function BotMemoryPane({ botId, onSelectBot }: { botId: string; onSelectBot: (nextBotId: string) => void }) {
  const session = readSession()
  const role = session?.user.role
  const me = useQuery({
    queryKey: ['me'],
    queryFn: () => getMe(session!),
    enabled: !!session,
    retry: false,
  })
  const bots = useBots()
  const botDisplay = useBotDisplay(botId)
  const specialistBots = (bots.data ?? []).filter((b) => b.bot_id !== 'chief-accountant')
  const currentBot = specialistBots.find((b) => b.bot_id === botId)
  const botArchived = !!currentBot?.archived

  const [tab, setTab] = useState<'memories' | 'proposals'>('memories')
  const [memoryStatus, setMemoryStatus] = useState<BotMemoryStatus | 'all'>('active')
  const [proposalStatus, setProposalStatus] = useState<MemoryProposalStatus | 'all'>('pending')
  const [showCreateForm, setShowCreateForm] = useState(false)

  if (role !== 'owner' && role !== 'accountant') return null

  const permissions = Array.isArray(me.data?.permissions) ? me.data.permissions : []
  const canRead = permissions.includes('bot_memories:read')
  const canWrite = role === 'owner' && permissions.includes('bot_memories:write')
  const canApprove = role === 'owner' && permissions.includes('bot_memories:approve')
  const canPropose = (role === 'owner' || role === 'accountant') && permissions.includes('bot_memories:propose')

  if (me.isPending && !me.data) {
    return <p role="status" className="p-5 text-sm text-muted">Đang kiểm tra quyền quản trị ghi nhớ…</p>
  }
  if (me.error && !me.data) {
    return <OperationError error={me.error} retry={me.refetch} />
  }
  if (!canRead) {
    return (
      <div className="p-5 text-sm text-muted">
        Tính năng quản trị ghi nhớ của bot hiện đang tắt.
      </div>
    )
  }

  return (
    <div className="space-y-4 px-5 py-4">
      <div className="flex items-start gap-3">
        <BotAvatar id={botId} size={36} animated={false} />
        <div className="min-w-0 flex-1">
          <label className="block text-xs font-medium text-muted" htmlFor="bot-memory-select">
            Bot chuyên môn
          </label>
          {specialistBots.length > 0 ? (
            <select
              id="bot-memory-select"
              value={botId}
              onChange={(e) => {
                setShowCreateForm(false)
                onSelectBot(e.target.value)
              }}
              className="mt-1 w-full rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-sm font-medium text-ink"
            >
              {specialistBots.map((b) => (
                <option key={b.bot_id} value={b.bot_id}>
                  {activeManifest(b)?.name ?? b.bot_id}
                  {b.archived ? ' (Đã lưu trữ)' : ''}
                </option>
              ))}
            </select>
          ) : (
            <p className="mt-0.5 text-sm font-semibold">{botDisplay.name}</p>
          )}
          {botArchived && (
            <p role="note" className="mt-1.5 text-xs text-amber">
              Bot đã lưu trữ: chỉ tra cứu và thu hồi ghi nhớ hiện có, không tạo hoặc duyệt thêm.
            </p>
          )}
        </div>
      </div>

      <p className="rounded-xl bg-ground px-3 py-2 text-xs leading-relaxed text-muted">
        Ghi nhớ chỉ làm ngữ cảnh tham khảo cho bot, không tự động đổi màu hóa đơn hay thay thế dữ liệu hợp đồng và danh bạ.
      </p>

      {!botArchived && (canWrite || canPropose) && (
        <div>
          <Button
            variant={showCreateForm ? 'outline' : 'primary'}
            className="w-full"
            onClick={() => setShowCreateForm((v) => !v)}
          >
            {showCreateForm
              ? 'Đóng biểu mẫu'
              : canWrite
                ? 'Thêm ghi nhớ trực tiếp'
                : 'Tạo đề xuất ghi nhớ'}
          </Button>
          {showCreateForm && (
            <CreateMemoryForm
              botId={botId}
              mode={canWrite ? 'direct' : 'proposal'}
              onDone={(createdMode) => {
                setShowCreateForm(false)
                setTab(createdMode === 'direct' ? 'memories' : 'proposals')
                if (createdMode === 'direct') setMemoryStatus('active')
                else setProposalStatus('pending')
              }}
            />
          )}
        </div>
      )}

      <div role="tablist" aria-label="Nhóm ghi nhớ của bot" className="grid grid-cols-2 gap-1 rounded-xl bg-ground p-1">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'memories'}
          onClick={() => setTab('memories')}
          className={cn(
            'rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors',
            tab === 'memories' ? 'bg-surface text-ink shadow-xs' : 'text-muted hover:text-ink',
          )}
        >
          Ghi nhớ đã duyệt
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'proposals'}
          onClick={() => setTab('proposals')}
          className={cn(
            'rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors',
            tab === 'proposals' ? 'bg-surface text-ink shadow-xs' : 'text-muted hover:text-ink',
          )}
        >
          Đề xuất chờ duyệt
        </button>
      </div>

      {tab === 'memories' ? (
        <MemoriesTab
          botId={botId}
          statusFilter={memoryStatus}
          onStatusFilter={setMemoryStatus}
          canWrite={canWrite}
          botArchived={botArchived}
        />
      ) : (
        <ProposalsTab
          botId={botId}
          statusFilter={proposalStatus}
          onStatusFilter={setProposalStatus}
          canApprove={canApprove}
          botArchived={botArchived}
        />
      )}
    </div>
  )
}

function CreateMemoryForm({
  botId,
  mode,
  onDone,
}: {
  botId: string
  mode: 'direct' | 'proposal'
  onDone: (mode: 'direct' | 'proposal') => void
}) {
  const qc = useQueryClient()
  const [subjectType, setSubjectType] = useState<MemorySubjectType>('vendor')
  const [subjectId, setSubjectId] = useState('')
  const [content, setContent] = useState('')
  const [ttlDays, setTtlDays] = useState(String(DEFAULT_TTL_DAYS))
  const [formError, setFormError] = useState<string | null>(null)
  const [idemState, setIdemState] = useState<{ sig: string; key: string } | null>(null)

  const vendors = useQuery({ queryKey: ['vendors'], queryFn: listVendors, enabled: subjectType === 'vendor', retry: false })
  const stores = useQuery({ queryKey: ['stores'], queryFn: listStores, enabled: subjectType === 'store', retry: false })

  const subjects = subjectType === 'vendor'
    ? (vendors.data ?? []).map((v) => ({ id: v.vendor_id, name: v.name }))
    : (stores.data ?? []).map((s) => ({ id: s.store_id, name: s.name }))
  const subjectLoading = subjectType === 'vendor' ? vendors.isPending : stores.isPending
  const subjectError = subjectType === 'vendor' ? vendors.error : stores.error
  const retrySubjects = subjectType === 'vendor' ? vendors.refetch : stores.refetch

  const submit = useMutation({
    mutationFn: async (payload: { subject_type: MemorySubjectType; subject_id: string; content: string; ttl_days: number; key: string }) => {
      const body = {
        subject_type: payload.subject_type,
        subject_id: payload.subject_id,
        content: payload.content,
        ttl_days: payload.ttl_days,
      }
      return mode === 'direct'
        ? createBotMemory(botId, body, payload.key)
        : createMemoryProposal(botId, body, payload.key)
    },
    onSuccess: async () => {
      setIdemState(null)
      setContent('')
      setFormError(null)
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['bot-memories', botId] }),
        qc.invalidateQueries({ queryKey: ['memory-proposals', botId] }),
      ])
      onDone(mode)
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (submit.isPending) return
    const trimmed = content.trim()
    const parsedTtl = Number(ttlDays)
    if (!subjectId) {
      setFormError('Vui lòng chọn nhà cung cấp hoặc cửa hàng.')
      return
    }
    if (!trimmed) {
      setFormError('Nội dung ghi nhớ không được để trống.')
      return
    }
    if (trimmed.length > MAX_CONTENT) {
      setFormError(`Nội dung ghi nhớ tối đa ${MAX_CONTENT} ký tự.`)
      return
    }
    if (!Number.isInteger(parsedTtl) || parsedTtl < 1 || parsedTtl > 365) {
      setFormError('Thời hạn ghi nhớ phải là số nguyên từ 1 đến 365 ngày.')
      return
    }
    setFormError(null)
    const sig = JSON.stringify([mode, botId, subjectType, subjectId, trimmed, parsedTtl])
    const key = idemState?.sig === sig ? idemState.key : crypto.randomUUID()
    if (idemState?.sig !== sig) setIdemState({ sig, key })
    submit.mutate({ subject_type: subjectType, subject_id: subjectId, content: trimmed, ttl_days: parsedTtl, key })
  }

  return (
    <form onSubmit={handleSubmit} className="mt-3 space-y-3 rounded-xl border border-line bg-canvas p-3">
      <p className="text-xs font-medium text-ink">
        {mode === 'direct'
          ? 'Ghi chú trực tiếp (hiệu lực ngay với bot đã chọn)'
          : 'Đề xuất ghi nhớ (gửi chủ chuỗi duyệt trước khi áp dụng)'}
      </p>

      <div className="grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={() => {
            setSubjectType('vendor')
            setSubjectId('')
          }}
          className={cn(
            'rounded-lg border px-2.5 py-1.5 text-xs font-medium',
            subjectType === 'vendor' ? 'border-ink bg-surface text-ink' : 'border-line text-muted',
          )}
        >
          Nhà cung cấp
        </button>
        <button
          type="button"
          onClick={() => {
            setSubjectType('store')
            setSubjectId('')
          }}
          className={cn(
            'rounded-lg border px-2.5 py-1.5 text-xs font-medium',
            subjectType === 'store' ? 'border-ink bg-surface text-ink' : 'border-line text-muted',
          )}
        >
          Cửa hàng
        </button>
      </div>

      <div>
        <label className="block text-xs text-muted" htmlFor="memory-subject-select">
          {subjectType === 'vendor' ? 'Chọn nhà cung cấp' : 'Chọn cửa hàng'}
        </label>
        {subjectError ? (
          <OperationError error={subjectError} retry={retrySubjects} />
        ) : subjectLoading ? (
          <p role="status" className="mt-1 text-xs text-muted">Đang tải danh sách…</p>
        ) : (
          <select
            id="memory-subject-select"
            value={subjectId}
            onChange={(e) => setSubjectId(e.target.value)}
            className="mt-1 w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
          >
            <option value="">-- Chọn đối tượng --</option>
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        )}
      </div>

      <div>
        <div className="flex items-center justify-between">
          <label className="text-xs text-muted" htmlFor="memory-content-input">
            Nội dung ghi nhớ
          </label>
          <span className="text-[11px] text-muted tabular-nums">{content.trim().length}/{MAX_CONTENT}</span>
        </div>
        <textarea
          id="memory-content-input"
          rows={3}
          maxLength={MAX_CONTENT}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="Ví dụ: Nhà cung cấp thường giao tách hai đợt vào cuối tuần, cần đối chiếu đủ phiếu nhập."
          className="mt-1 w-full rounded-lg border border-line bg-surface px-2.5 py-2 text-sm text-ink outline-none focus:border-ink"
        />
      </div>

      <div>
        <label className="block text-xs text-muted" htmlFor="memory-ttl-input">
          Thời hạn hiệu lực (ngày, tối đa 365)
        </label>
        <input
          id="memory-ttl-input"
          type="number"
          min={1}
          max={365}
          value={ttlDays}
          onChange={(e) => setTtlDays(e.target.value)}
          className="mt-1 w-28 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm text-ink tabular-nums"
        />
      </div>

      {formError && <ActionFeedback message={formError} />}
      {submit.error && (
        <ActionFeedback
          message={
            uncertainWrite(submit.error)
              ? 'Chưa rõ máy chủ đã lưu hay chưa. Hãy tải lại danh sách hoặc bấm gửi lại (dùng cùng mã yêu cầu, không tạo trùng).'
              : operationMessage(submit.error)
          }
        />
      )}

      <Button type="submit" variant="primary" disabled={submit.isPending || subjectLoading} className="w-full">
        {submit.isPending
          ? 'Đang gửi…'
          : mode === 'direct'
            ? 'Lưu ghi nhớ'
            : 'Gửi đề xuất chờ duyệt'}
      </Button>
    </form>
  )
}

function MemoriesTab({
  botId,
  statusFilter,
  onStatusFilter,
  canWrite,
  botArchived,
}: {
  botId: string
  statusFilter: BotMemoryStatus | 'all'
  onStatusFilter: (s: BotMemoryStatus | 'all') => void
  canWrite: boolean
  botArchived: boolean
}) {
  const [cursor, setCursor] = useState<string | undefined>(undefined)
  const query = useQuery({
    queryKey: ['bot-memories', botId, statusFilter, cursor ?? 'first'],
    queryFn: () =>
      listBotMemories(botId, {
        status: statusFilter === 'all' ? undefined : statusFilter,
        limit: 50,
        cursor,
      }),
    retry: false,
  })

  const filters: { id: BotMemoryStatus | 'all'; label: string }[] = [
    { id: 'active', label: 'Đang hiệu lực' },
    { id: 'expired', label: 'Hết hạn' },
    { id: 'superseded', label: 'Đã thay thế' },
    { id: 'revoked', label: 'Đã thu hồi' },
    { id: 'all', label: 'Tất cả' },
  ]

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {filters.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => {
              setCursor(undefined)
              onStatusFilter(f.id)
            }}
            className={cn(
              'rounded-full px-2.5 py-1 text-xs font-medium',
              statusFilter === f.id ? 'bg-ink text-surface' : 'bg-ground text-muted hover:text-ink',
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      {query.error && !query.data && <OperationError error={query.error} retry={query.refetch} />}
      {query.isPending && !query.data && <p role="status" className="py-3 text-sm text-muted">Đang tải ghi nhớ…</p>}
      {query.error && query.data && <StaleBanner onRetry={query.refetch} busy={query.isFetching} />}

      {query.data && query.data.items.length === 0 && !query.error && (
        <p className="py-3 text-sm text-muted">Chưa có ghi nhớ nào trong mục này.</p>
      )}

      {query.data && query.data.items.length > 0 && (
        <ul className="space-y-3">
          {query.data.items.map((memory) => (
            <MemoryCard
              key={memory.memory_id}
              botId={botId}
              memory={memory}
              canWrite={canWrite}
              botArchived={botArchived}
            />
          ))}
        </ul>
      )}

      {query.data?.next_cursor && (
        <Button variant="outline" className="w-full" onClick={() => setCursor(query.data!.next_cursor!)}>
          Xem trang tiếp theo
        </Button>
      )}
    </div>
  )
}

function MemoryCard({
  botId,
  memory,
  canWrite,
  botArchived,
}: {
  botId: string
  memory: BotMemory
  canWrite: boolean
  botArchived: boolean
}) {
  const qc = useQueryClient()
  const [showRevisions, setShowRevisions] = useState(false)
  const [editing, setEditing] = useState(false)
  const [editContent, setEditContent] = useState(memory.content)
  const [editTtl, setEditTtl] = useState('')
  const [editNote, setEditNote] = useState('')
  const [revoking, setRevoking] = useState(false)
  const [revokeReason, setRevokeReason] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [editIdem, setEditIdem] = useState<{ sig: string; key: string } | null>(null)
  const [revokeIdem, setRevokeIdem] = useState<{ sig: string; key: string } | null>(null)

  const detail = useQuery({
    queryKey: ['bot-memory-detail', botId, memory.memory_id, memory.version],
    queryFn: () => getBotMemory(botId, memory.memory_id),
    enabled: showRevisions,
    retry: false,
  })

  const invalidate = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['bot-memories', botId] }),
      qc.invalidateQueries({ queryKey: ['bot-memory-detail', botId, memory.memory_id] }),
    ])

  const editMutation = useMutation({
    mutationFn: (payload: { content: string; ttl_days: number | null; note: string | null; key: string }) =>
      updateBotMemory(
        botId,
        memory.memory_id,
        { content: payload.content, ttl_days: payload.ttl_days, note: payload.note },
        memory.etag,
        payload.key,
      ),
    onSuccess: async () => {
      setEditIdem(null)
      setEditing(false)
      setActionError(null)
      await invalidate()
    },
    onError: async (err) => {
      if (err instanceof ApiError && (err.status === 412 || err.status === 409)) {
        setEditIdem(null)
        await invalidate()
      }
    },
  })

  const revokeMutation = useMutation({
    mutationFn: (payload: { reason: string | null; key: string }) =>
      revokeBotMemory(botId, memory.memory_id, payload.reason, memory.etag, payload.key),
    onSuccess: async () => {
      setRevokeIdem(null)
      setRevoking(false)
      setActionError(null)
      await invalidate()
    },
    onError: async (err) => {
      if (err instanceof ApiError && (err.status === 412 || err.status === 409)) {
        setRevokeIdem(null)
        await invalidate()
      }
    },
  })

  const statusMeta = MEMORY_STATUS_LABEL[memory.status]
  const provMeta = PROVENANCE_LABEL[memory.provenance]

  const submitEdit = (e: React.FormEvent) => {
    e.preventDefault()
    if (editMutation.isPending) return
    const trimmed = editContent.trim()
    if (!trimmed) {
      setActionError('Nội dung ghi nhớ không được để trống.')
      return
    }
    let parsedTtl: number | null = null
    if (editTtl.trim()) {
      const n = Number(editTtl)
      if (!Number.isInteger(n) || n < 1 || n > 365) {
        setActionError('Thời hạn gia hạn phải từ 1 đến 365 ngày.')
        return
      }
      parsedTtl = n
    }
    setActionError(null)
    const cleanNote = editNote.trim() || null
    const sig = JSON.stringify([memory.memory_id, memory.etag, trimmed, parsedTtl, cleanNote])
    const key = editIdem?.sig === sig ? editIdem.key : crypto.randomUUID()
    if (editIdem?.sig !== sig) setEditIdem({ sig, key })
    editMutation.mutate({ content: trimmed, ttl_days: parsedTtl, note: cleanNote, key })
  }

  const submitRevoke = () => {
    if (revokeMutation.isPending) return
    const reason = revokeReason.trim() || null
    const sig = JSON.stringify([memory.memory_id, memory.etag, reason])
    const key = revokeIdem?.sig === sig ? revokeIdem.key : crypto.randomUUID()
    if (revokeIdem?.sig !== sig) setRevokeIdem({ sig, key })
    revokeMutation.mutate({ reason, key })
  }

  return (
    <li className="rounded-xl border border-line bg-canvas p-3 text-sm">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-semibold', statusMeta.cls)}>
          {statusMeta.label}
        </span>
        <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-medium', provMeta.cls)}>
          {provMeta.label}
        </span>
        <span className="text-[11px] text-muted">{SOURCE_KIND_LABEL[memory.source_kind]}</span>
        <span className="ml-auto text-[11px] text-muted tabular-nums">Phiên bản {memory.version}</span>
      </div>

      <p className="mt-2 text-xs font-medium text-muted">
        {memory.subject_type === 'vendor' ? 'Nhà cung cấp' : 'Cửa hàng'}:{' '}
        <span className="text-ink">{memory.subject_name}</span>
      </p>

      <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-ink [overflow-wrap:anywhere]">
        {memory.content}
      </p>

      {memory.source_evidence_refs.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-lg bg-ground px-2.5 py-2 text-xs text-muted">
          {memory.source_evidence_refs.map((ref, idx) => (
            <li key={idx}>
              Bằng chứng: {ref.label}
              {ref.where ? ` (${ref.where})` : ''}
            </li>
          ))}
        </ul>
      )}

      <dl className="mt-2 space-y-0.5 text-xs text-muted">
        <div>Người tạo: {memory.created_by_name} · Người duyệt: {memory.approved_by_name}</div>
        <div>Hết hạn: {formatVnDate(memory.expires_at)}</div>
        {memory.status === 'revoked' && (
          <div className="text-red">
            Đã thu hồi bởi {memory.revoked_by_name ?? 'Chủ chuỗi'}
            {memory.revoke_reason ? ` · Lý do: ${memory.revoke_reason}` : ''}
          </div>
        )}
      </dl>

      <div className="mt-2.5 flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" onClick={() => setShowRevisions((v) => !v)}>
          {showRevisions ? 'Ẩn lịch sử' : 'Lịch sử phiên bản'}
        </Button>
        {canWrite && memory.status === 'active' && !botArchived && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setRevoking(false)
              setEditContent(memory.content)
              setEditTtl('')
              setEditNote('')
              setEditing((v) => !v)
            }}
          >
            Sửa
          </Button>
        )}
        {canWrite && memory.status === 'active' && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setEditing(false)
              setRevoking((v) => !v)
            }}
          >
            Thu hồi
          </Button>
        )}
      </div>

      {editing && (
        <form onSubmit={submitEdit} className="mt-3 space-y-2 border-t border-line pt-3">
          <textarea
            aria-label="Nội dung chỉnh sửa"
            rows={3}
            maxLength={MAX_CONTENT}
            value={editContent}
            onChange={(e) => setEditContent(e.target.value)}
            className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-sm text-ink"
          />
          <div className="flex gap-2">
            <input
              aria-label="Gia hạn số ngày (tùy chọn)"
              type="number"
              min={1}
              max={365}
              placeholder="Giữ nguyên hạn cũ"
              value={editTtl}
              onChange={(e) => setEditTtl(e.target.value)}
              className="w-36 rounded-lg border border-line bg-surface px-2.5 py-1 text-xs"
            />
            <input
              aria-label="Ghi chú sửa đổi (tùy chọn)"
              type="text"
              maxLength={300}
              placeholder="Lý do chỉnh sửa (tùy chọn)"
              value={editNote}
              onChange={(e) => setEditNote(e.target.value)}
              className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-2.5 py-1 text-xs"
            />
          </div>
          {actionError && <ActionFeedback message={actionError} />}
          {editMutation.error && (
            <ActionFeedback
              message={
                uncertainWrite(editMutation.error)
                  ? 'Chưa rõ máy chủ đã lưu chỉnh sửa hay chưa. Hãy tải lại hoặc bấm Lưu lại (không ghi trùng).'
                  : operationMessage(editMutation.error)
              }
            />
          )}
          <div className="flex gap-2">
            <Button size="sm" type="submit" disabled={editMutation.isPending}>
              {editMutation.isPending ? 'Đang lưu…' : 'Lưu chỉnh sửa'}
            </Button>
            <Button size="sm" type="button" variant="ghost" disabled={editMutation.isPending} onClick={() => setEditing(false)}>
              Hủy
            </Button>
          </div>
        </form>
      )}

      {revoking && (
        <div className="mt-3 space-y-2 border-t border-line pt-3">
          <p className="text-xs text-muted">Thu hồi sẽ ngừng dùng ghi nhớ này nhưng vẫn giữ lịch sử kiểm tra.</p>
          <input
            aria-label="Lý do thu hồi (tùy chọn)"
            type="text"
            maxLength={300}
            placeholder="Lý do thu hồi (tùy chọn)"
            value={revokeReason}
            onChange={(e) => setRevokeReason(e.target.value)}
            className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs"
          />
          {revokeMutation.error && (
            <ActionFeedback
              message={
                uncertainWrite(revokeMutation.error)
                  ? 'Chưa rõ máy chủ đã thu hồi hay chưa. Hãy tải lại hoặc xác nhận lại.'
                  : operationMessage(revokeMutation.error)
              }
            />
          )}
          <div className="flex gap-2">
            <Button size="sm" type="button" disabled={revokeMutation.isPending} onClick={submitRevoke}>
              {revokeMutation.isPending ? 'Đang thu hồi…' : 'Xác nhận thu hồi'}
            </Button>
            <Button size="sm" type="button" variant="ghost" disabled={revokeMutation.isPending} onClick={() => setRevoking(false)}>
              Hủy
            </Button>
          </div>
        </div>
      )}

      {showRevisions && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-xs font-medium text-muted">Lịch sử phiên bản</p>
          {detail.isPending && !detail.data && <p role="status" className="mt-1 text-xs text-muted">Đang tải lịch sử…</p>}
          {detail.error && <OperationError error={detail.error} retry={detail.refetch} />}
          {detail.data && (
            <ul className="mt-1.5 space-y-2">
              {detail.data.revisions.map((rev) => (
                <li key={rev.revision_id} className="rounded-lg bg-ground px-2.5 py-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-ink">
                      Phiên bản {rev.version} · {REVISION_ACTION_LABEL[rev.action]}
                    </span>
                    <span className="text-[11px] text-muted">{formatVnDateTime(rev.created_at)}</span>
                  </div>
                  <p className="mt-1 whitespace-pre-wrap text-ink [overflow-wrap:anywhere]">{rev.content}</p>
                  <p className="mt-0.5 text-[11px] text-muted">
                    Thực hiện: {rev.actor_name}
                    {rev.note ? ` · ${rev.note}` : ''}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </li>
  )
}

function ProposalsTab({
  botId,
  statusFilter,
  onStatusFilter,
  canApprove,
  botArchived,
}: {
  botId: string
  statusFilter: MemoryProposalStatus | 'all'
  onStatusFilter: (s: MemoryProposalStatus | 'all') => void
  canApprove: boolean
  botArchived: boolean
}) {
  const [cursor, setCursor] = useState<string | undefined>(undefined)
  const query = useQuery({
    queryKey: ['memory-proposals', botId, statusFilter, cursor ?? 'first'],
    queryFn: () =>
      listMemoryProposals(botId, {
        status: statusFilter === 'all' ? undefined : statusFilter,
        limit: 50,
        cursor,
      }),
    retry: false,
  })

  const filters: { id: MemoryProposalStatus | 'all'; label: string }[] = [
    { id: 'pending', label: 'Chờ duyệt' },
    { id: 'approved', label: 'Đã duyệt' },
    { id: 'rejected', label: 'Đã từ chối' },
    { id: 'expired', label: 'Hết hạn chờ' },
    { id: 'all', label: 'Tất cả' },
  ]

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {filters.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => {
              setCursor(undefined)
              onStatusFilter(f.id)
            }}
            className={cn(
              'rounded-full px-2.5 py-1 text-xs font-medium',
              statusFilter === f.id ? 'bg-ink text-surface' : 'bg-ground text-muted hover:text-ink',
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      {query.error && !query.data && <OperationError error={query.error} retry={query.refetch} />}
      {query.isPending && !query.data && <p role="status" className="py-3 text-sm text-muted">Đang tải đề xuất…</p>}
      {query.error && query.data && <StaleBanner onRetry={query.refetch} busy={query.isFetching} />}

      {query.data && query.data.items.length === 0 && !query.error && (
        <p className="py-3 text-sm text-muted">Chưa có đề xuất nào trong mục này.</p>
      )}

      {query.data && query.data.items.length > 0 && (
        <ul className="space-y-3">
          {query.data.items.map((proposal) => (
            <ProposalCard
              key={proposal.proposal_id}
              botId={botId}
              proposal={proposal}
              canApprove={canApprove}
              botArchived={botArchived}
            />
          ))}
        </ul>
      )}

      {query.data?.next_cursor && (
        <Button variant="outline" className="w-full" onClick={() => setCursor(query.data!.next_cursor!)}>
          Xem trang tiếp theo
        </Button>
      )}
    </div>
  )
}

function ProposalCard({
  botId,
  proposal,
  canApprove,
  botArchived,
}: {
  botId: string
  proposal: MemoryProposal
  canApprove: boolean
  botArchived: boolean
}) {
  const qc = useQueryClient()
  const [note, setNote] = useState('')
  const [decideIdem, setDecideIdem] = useState<{ sig: string; key: string } | null>(null)

  const invalidate = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['memory-proposals', botId] }),
      qc.invalidateQueries({ queryKey: ['bot-memories', botId] }),
    ])

  const decide = useMutation({
    mutationFn: (payload: { action: 'approve' | 'reject'; note: string | null; key: string }) =>
      payload.action === 'approve'
        ? approveMemoryProposal(botId, proposal.proposal_id, payload.note ? { note: payload.note } : {}, proposal.etag, payload.key)
        : rejectMemoryProposal(botId, proposal.proposal_id, payload.note, proposal.etag, payload.key),
    onSuccess: async () => {
      setDecideIdem(null)
      setNote('')
      await invalidate()
    },
    onError: async (err) => {
      if (err instanceof ApiError && (err.status === 412 || err.status === 409)) {
        setDecideIdem(null)
        await invalidate()
      }
    },
  })

  const statusMeta = PROPOSAL_STATUS_LABEL[proposal.status]
  const provMeta = PROVENANCE_LABEL[proposal.provenance]

  const runDecision = (action: 'approve' | 'reject') => {
    if (decide.isPending) return
    const cleanNote = note.trim() || null
    const sig = JSON.stringify([proposal.proposal_id, proposal.etag, action, cleanNote])
    const key = decideIdem?.sig === sig ? decideIdem.key : crypto.randomUUID()
    if (decideIdem?.sig !== sig) setDecideIdem({ sig, key })
    decide.mutate({ action, note: cleanNote, key })
  }

  return (
    <li className="rounded-xl border border-line bg-canvas p-3 text-sm">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-semibold', statusMeta.cls)}>
          {statusMeta.label}
        </span>
        <span className={cn('rounded-full px-2 py-0.5 text-[11px] font-medium', provMeta.cls)}>
          {provMeta.label}
        </span>
        <span className="text-[11px] text-muted">{SOURCE_KIND_LABEL[proposal.source_kind]}</span>
      </div>

      <p className="mt-2 text-xs font-medium text-muted">
        {proposal.subject_type === 'vendor' ? 'Nhà cung cấp' : 'Cửa hàng'}:{' '}
        <span className="text-ink">{proposal.subject_name}</span>
      </p>

      <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-ink [overflow-wrap:anywhere]">
        {proposal.content}
      </p>

      {proposal.source_evidence_refs.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-lg bg-ground px-2.5 py-2 text-xs text-muted">
          {proposal.source_evidence_refs.map((ref, idx) => (
            <li key={idx}>
              Bằng chứng: {ref.label}
              {ref.where ? ` (${ref.where})` : ''}
            </li>
          ))}
        </ul>
      )}

      <dl className="mt-2 space-y-0.5 text-xs text-muted">
        <div>Đề xuất bởi: {proposal.proposed_by_name}</div>
        <div>Hạn chờ duyệt: {formatVnDate(proposal.expires_at)}</div>
        {proposal.proposed_ttl_days && <div>Thời hạn ghi nhớ đề nghị: {proposal.proposed_ttl_days} ngày</div>}
        {proposal.reviewed_by_name && (
          <div>
            Xử lý bởi: {proposal.reviewed_by_name}
            {proposal.decision_note ? ` · Ghi chú: ${proposal.decision_note}` : ''}
          </div>
        )}
      </dl>

      {canApprove && proposal.status === 'pending' && (
        <div className="mt-3 space-y-2 border-t border-line pt-3">
          <input
            aria-label="Ghi chú quyết định (tùy chọn)"
            type="text"
            maxLength={300}
            placeholder="Ghi chú khi duyệt hoặc từ chối (tùy chọn)"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs"
          />
          {decide.error && (
            <ActionFeedback
              message={
                uncertainWrite(decide.error)
                  ? 'Chưa rõ máy chủ đã xử lý đề xuất hay chưa. Hãy tải lại hoặc bấm lại để kiểm tra.'
                  : operationMessage(decide.error)
              }
            />
          )}
          <div className="flex gap-2">
            {!botArchived && (
              <Button size="sm" variant="primary" disabled={decide.isPending} onClick={() => runDecision('approve')}>
                {decide.isPending ? 'Đang xử lý…' : 'Duyệt đề xuất'}
              </Button>
            )}
            <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => runDecision('reject')}>
              Từ chối
            </Button>
          </div>
        </div>
      )}
    </li>
  )
}
