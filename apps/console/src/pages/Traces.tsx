import { AlertTriangle, ArrowLeft, Copy, RefreshCw, Search, ShieldOff } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  ConsoleApiError,
  getConsoleJobTrace,
  JOB_ID_FORMAT,
  listConsoleJobs,
  TENANT_REF_FORMAT,
} from '../api/client'
import type {
  ConsoleJobAttemptTrace,
  ConsoleJobsFilter,
  ConsoleJobSummary,
  ConsoleJobTrace,
  ConsoleTraceSpan,
  JobStatus,
  TaskType,
} from '../api/types'
import { cn } from '../lib/cn'
import { durationMs, when, whenFull } from '../lib/format'
import {
  BOT_COLOR,
  botLabel,
  toolLabel,
  TRACE_ATTEMPT_STATUS,
  TRACE_JOB_STATUS,
  TRACE_MISSING_REASON_LABEL,
  TRACE_SOURCE_LABEL,
  TRACE_SPAN_STATUS,
  traceErrorLabel,
  traceSpanNameLabel,
  traceTaskTypeLabel,
} from '../lib/labels'
import { BotDot, Button, Card, Empty, HashChip, LoadError, PageHead, Pill, Section, Table, Td, useToast } from '../lib/ui'
import type { BotId } from '../sandbox/model'
import { useNav, useSession } from '../Shell'

const BOT_FILTER_OPTIONS: string[] = [
  'chief-accountant',
  'procurement',
  'accounts-payable',
  'fraud-control',
  'tax',
  'branch-operations',
  'treasury',
]

const TIMELINE_PAGE_SIZE = 100

const isKnownBotColor = (id: string): id is BotId => Object.prototype.hasOwnProperty.call(BOT_COLOR, id)

const fieldCls =
  'mt-1 block h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13.5px] outline-none focus:border-ink/40'

function CopyIdChip({ label, value }: { label: string; value: string }) {
  const push = useToast()
  const short = value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-4)}` : value
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-md border border-line bg-ground/60 px-2 py-0.5 text-[12px]"
      title={value}
    >
      <span className="text-muted">{label}:</span>
      <span className="font-mono text-ink">{short}</span>
      <button
        type="button"
        aria-label={`Sao chép ${label.toLowerCase()}`}
        onClick={(e) => {
          e.stopPropagation()
          void navigator.clipboard?.writeText(value).then(() => push({ tone: 'ok', text: `Đã sao chép ${label.toLowerCase()}` }))
        }}
        className="inline-flex items-center gap-0.5 text-momo hover:underline"
      >
        <Copy size={11} aria-hidden />
        <span>Sao chép</span>
      </button>
    </span>
  )
}

function buildSpanTreeOrder(spans: ConsoleTraceSpan[]): { span: ConsoleTraceSpan; depth: number }[] {
  const byId = new Map<string, ConsoleTraceSpan>()
  for (const s of spans) byId.set(s.span_id, s)

  const children = new Map<string | null, ConsoleTraceSpan[]>()
  for (const s of spans) {
    const parentKey = s.parent_span_id && byId.has(s.parent_span_id) ? s.parent_span_id : null
    const list = children.get(parentKey)
    if (list) list.push(s)
    else children.set(parentKey, [s])
  }

  const out: { span: ConsoleTraceSpan; depth: number }[] = []
  const visited = new Set<string>()
  const walk = (parentKey: string | null, depth: number) => {
    for (const s of children.get(parentKey) ?? []) {
      if (visited.has(s.span_id)) continue
      visited.add(s.span_id)
      out.push({ span: s, depth })
      walk(s.span_id, Math.min(depth + 1, 5))
    }
  }
  walk(null, 0)
  for (const s of spans) {
    if (!visited.has(s.span_id)) {
      visited.add(s.span_id)
      out.push({ span: s, depth: 0 })
    }
  }
  return out
}

export function Traces({ id }: { id?: string }) {
  const go = useNav()
  if (id) {
    return <JobTraceDetail jobId={id} onBack={() => go({ page: 'traces' })} />
  }
  return <JobTraceList onOpenJob={(jobId) => go({ page: 'traces', id: jobId })} />
}

function JobTraceList({ onOpenJob }: { onOpenJob: (jobId: string) => void }) {
  const session = useSession()
  const [lookupId, setLookupId] = useState('')
  const [lookupError, setLookupError] = useState<string | null>(null)

  const [taskType, setTaskType] = useState<TaskType | ''>('')
  const [status, setStatus] = useState<JobStatus | ''>('')
  const [botId, setBotId] = useState('')
  const [tenantRef, setTenantRef] = useState('')
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')

  const [items, setItems] = useState<ConsoleJobSummary[] | null>(null)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const reqSeqRef = useRef(0)
  const abortRef = useRef<AbortController | null>(null)

  const cleanTenantRef = tenantRef.trim()
  const tenantRefInvalid = Boolean(cleanTenantRef && !TENANT_REF_FORMAT.test(cleanTenantRef))

  const buildFilter = useCallback(
    (cursor?: string | null): ConsoleJobsFilter => {
      const f: ConsoleJobsFilter = { limit: 30 }
      if (taskType) f.task_type = taskType
      if (status) f.status = status
      if (botId) f.bot_id = botId
      if (cleanTenantRef && !tenantRefInvalid) f.tenant_ref = cleanTenantRef
      if (fromDate) f.from = `${fromDate}T00:00:00+07:00`
      if (toDate) f.to = `${toDate}T23:59:59+07:00`
      if (cursor) f.cursor = cursor
      return f
    },
    [taskType, status, botId, cleanTenantRef, tenantRefInvalid, fromDate, toDate],
  )

  const fetchList = useCallback(
    async (opts: { append?: boolean; cursor?: string | null } = {}) => {
      if (tenantRefInvalid) return
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller
      const seq = ++reqSeqRef.current

      if (opts.append) setLoadingMore(true)
      else setLoading(true)
      setError(null)

      try {
        const page = await listConsoleJobs(
          session.staff_jwt,
          buildFilter(opts.append ? opts.cursor : null),
          controller.signal,
        )
        if (controller.signal.aborted || seq !== reqSeqRef.current) return
        setItems((prev) => (opts.append && prev ? [...prev, ...page.items] : page.items))
        setNextCursor(page.next_cursor)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (controller.signal.aborted || seq !== reqSeqRef.current) return
        // Keep currently displayed rows when refresh fails so operator does not lose context.
        setError(err instanceof ConsoleApiError ? err.message : 'Không tải được danh sách job truy vết.')
      } finally {
        if (!controller.signal.aborted && seq === reqSeqRef.current) {
          setLoading(false)
          setLoadingMore(false)
        }
      }
    },
    [session.staff_jwt, buildFilter, tenantRefInvalid],
  )

  useEffect(() => {
    void fetchList({ append: false })
    return () => abortRef.current?.abort()
  }, [fetchList])

  const submitLookup = (e: FormEvent) => {
    e.preventDefault()
    const trimmed = lookupId.trim()
    if (!JOB_ID_FORMAT.test(trimmed)) {
      setLookupError('Mã job phải đúng định dạng job_<26 ký tự>.')
      return
    }
    setLookupError(null)
    onOpenJob(trimmed)
  }

  const hasFilters = Boolean(taskType || status || botId || cleanTenantRef || fromDate || toDate)
  const resetFilters = () => {
    setTaskType('')
    setStatus('')
    setBotId('')
    setTenantRef('')
    setFromDate('')
    setToDate('')
  }

  return (
    <div>
      <PageHead
        title="Truy vết agent"
        sub="Chế độ chỉ đọc: tra từng lượt chạy, bot, phiên bản, công cụ được gọi và các lượt bị từ chối. Chỉ hiển thị metadata vận hành, không lộ nội dung chứng từ hay dữ liệu khách hàng."
        right={
          <Button onClick={() => void fetchList({ append: false })} disabled={loading}>
            <RefreshCw size={14} aria-hidden className={cn(loading && 'animate-spin')} />
            {loading ? 'Đang tải…' : 'Làm mới'}
          </Button>
        }
      />

      <Card className="p-4">
        <form onSubmit={submitLookup} className="flex flex-wrap items-end gap-3">
          <label className="min-w-[260px] flex-1 text-[13px] font-medium">
            Tra nhanh theo mã job
            <div className="mt-1 flex items-center gap-2 rounded-md border border-line bg-surface px-2.5 focus-within:border-ink/40">
              <Search size={15} aria-hidden className="shrink-0 text-muted" />
              <input
                value={lookupId}
                onChange={(e) => {
                  setLookupId(e.target.value)
                  if (lookupError) setLookupError(null)
                }}
                placeholder="Nhập mã job (ví dụ: job_01M88…)"
                className="h-9 min-w-0 flex-1 bg-transparent font-mono text-[13.5px] outline-none"
              />
            </div>
          </label>
          <Button type="submit" variant="primary" className="h-9" disabled={!lookupId.trim()}>
            Mở truy vết
          </Button>
        </form>
        {lookupError && (
          <p role="alert" className="mt-2 text-[12.5px] text-red">
            {lookupError}
          </p>
        )}

        <div className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-2 lg:grid-cols-6">
          <label className="text-[12.5px] font-medium text-muted">
            Loại việc
            <select
              aria-label="Lọc loại việc"
              value={taskType}
              onChange={(e) => setTaskType(e.target.value as TaskType | '')}
              className={fieldCls}
            >
              <option value="">Tất cả loại việc</option>
              <option value="investigate_invoice">Điều tra hóa đơn</option>
              <option value="question">Hỏi đáp trợ lý</option>
              <option value="report">Báo cáo tổng hợp</option>
            </select>
          </label>
          <label className="text-[12.5px] font-medium text-muted">
            Trạng thái
            <select
              aria-label="Lọc trạng thái job"
              value={status}
              onChange={(e) => setStatus(e.target.value as JobStatus | '')}
              className={fieldCls}
            >
              <option value="">Tất cả trạng thái</option>
              <option value="running">Đang chạy</option>
              <option value="completed">Hoàn tất</option>
              <option value="failed">Thất bại</option>
              <option value="queued">Đang chờ xử lý</option>
            </select>
          </label>
          <label className="text-[12.5px] font-medium text-muted">
            Bot tham gia
            <select
              aria-label="Lọc theo bot"
              value={botId}
              onChange={(e) => setBotId(e.target.value)}
              className={fieldCls}
            >
              <option value="">Tất cả bot</option>
              {BOT_FILTER_OPTIONS.map((b) => (
                <option key={b} value={b}>
                  {botLabel(b)}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[12.5px] font-medium text-muted">
            Mã chuỗi ẩn danh
            <input
              aria-label="Lọc mã chuỗi ẩn danh"
              value={tenantRef}
              onChange={(e) => setTenantRef(e.target.value)}
              placeholder="tref_…"
              className={cn(fieldCls, 'font-mono', tenantRefInvalid && 'border-red')}
            />
          </label>
          <label className="text-[12.5px] font-medium text-muted">
            Từ ngày
            <input
              aria-label="Từ ngày"
              type="date"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              className={fieldCls}
            />
          </label>
          <label className="text-[12.5px] font-medium text-muted">
            Đến ngày
            <input
              aria-label="Đến ngày"
              type="date"
              value={toDate}
              onChange={(e) => setToDate(e.target.value)}
              className={fieldCls}
            />
          </label>
        </div>
        {(tenantRefInvalid || hasFilters) && (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            {tenantRefInvalid ? (
              <span className="text-red">Mã chuỗi ẩn danh phải có dạng tref_&lt;16 ký tự hex&gt;.</span>
            ) : (
              <span className="text-muted">Đang lọc danh sách theo điều kiện đã chọn.</span>
            )}
            {hasFilters && (
              <Button type="button" variant="ghost" onClick={resetFilters}>
                Xóa bộ lọc
              </Button>
            )}
          </div>
        )}
      </Card>

      {error && (
        <div className="mt-4">
          <LoadError message={error} onRetry={() => void fetchList({ append: false })} />
        </div>
      )}

      <div className="mt-4">
        {loading && items === null ? (
          <Card className="px-4 py-8 text-[13.5px] text-muted">Đang tải danh sách job vận hành…</Card>
        ) : items !== null ? (
          items.length ? (
            <>
              <Table head={['Tạo lúc', 'Loại việc', 'Trạng thái', 'Chuỗi ẩn danh', 'Lượt', 'Bot', 'Từ chối', 'Thời lượng', 'Ghi chú']}>
                {items.map((job) => {
                  const st = TRACE_JOB_STATUS[job.status] ?? { label: 'Đã ghi nhận', tone: 'muted' as const }
                  return (
                    <tr
                      key={job.job_id}
                      onClick={() => onOpenJob(job.job_id)}
                      className="cursor-pointer hover:bg-hover/60"
                    >
                      <Td className="whitespace-nowrap text-muted">
                        <span className="block">{when(job.created_at)}</span>
                        <span className="mt-0.5 block font-mono text-[11.5px] text-muted/80" title={job.job_id}>
                          {job.job_id.slice(0, 12)}…
                        </span>
                      </Td>
                      <Td className="font-medium whitespace-nowrap">{traceTaskTypeLabel(job.task_type)}</Td>
                      <Td>
                        <Pill tone={st.tone}>{st.label}</Pill>
                        {job.error_code && (
                          <span className="mt-1 block max-w-[200px] truncate text-[12px] text-red" title={traceErrorLabel(job.error_code)}>
                            {traceErrorLabel(job.error_code)}
                          </span>
                        )}
                      </Td>
                      <Td className="whitespace-nowrap">
                        <CopyIdChip label="Chuỗi" value={job.tenant_ref} />
                      </Td>
                      <Td className="tabular-nums whitespace-nowrap">{job.attempt_count}</Td>
                      <Td>
                        {job.bot_ids.length ? (
                          <div className="flex max-w-[220px] flex-wrap gap-1">
                            {job.bot_ids.slice(0, 3).map((b) => (
                              <Pill key={b} tone="muted">
                                {isKnownBotColor(b) && <BotDot id={b} />}
                                {botLabel(b)}
                              </Pill>
                            ))}
                            {job.bot_ids.length > 3 && <Pill tone="muted">+{job.bot_ids.length - 3}</Pill>}
                          </div>
                        ) : (
                          <span className="text-muted">—</span>
                        )}
                      </Td>
                      <Td className="whitespace-nowrap">
                        {job.denied_count > 0 ? (
                          <Pill tone="red">{job.denied_count} lượt chặn</Pill>
                        ) : (
                          <span className="text-muted">0</span>
                        )}
                      </Td>
                      <Td className="tabular-nums whitespace-nowrap text-muted">{durationMs(job.duration_ms)}</Td>
                      <Td className="whitespace-nowrap">
                        <div className="flex flex-wrap gap-1">
                          {job.legacy_data && <Pill tone="muted">Dữ liệu cũ</Pill>}
                          {job.has_missing_logs && !job.legacy_data && <Pill tone="amber">Thiếu log</Pill>}
                          <Button
                            type="button"
                            variant="ghost"
                            onClick={(e) => {
                              e.stopPropagation()
                              onOpenJob(job.job_id)
                            }}
                          >
                            Xem trace
                          </Button>
                        </div>
                      </Td>
                    </tr>
                  )
                })}
              </Table>
              {nextCursor && (
                <div className="mt-3 flex justify-center">
                  <Button
                    type="button"
                    disabled={loadingMore}
                    onClick={() => void fetchList({ append: true, cursor: nextCursor })}
                  >
                    {loadingMore ? 'Đang tải thêm…' : 'Tải thêm job'}
                  </Button>
                </div>
              )}
            </>
          ) : (
            <Card>
              <Empty
                title="Không có job nào khớp điều kiện"
                hint="Thử xóa bớt bộ lọc hoặc nhập trực tiếp mã job vào ô tra cứu ở trên."
              />
            </Card>
          )
        ) : null}
      </div>
    </div>
  )
}

function JobTraceDetail({ jobId, onBack }: { jobId: string; onBack: () => void }) {
  const session = useSession()
  const [trace, setTrace] = useState<ConsoleJobTrace | null>(null)
  const [selectedAttempt, setSelectedAttempt] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const reqSeqRef = useRef(0)
  const abortRef = useRef<AbortController | null>(null)

  const loadTrace = useCallback(async () => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const seq = ++reqSeqRef.current

    setLoading(true)
    setError(null)
    try {
      const data = await getConsoleJobTrace(
        session.staff_jwt,
        jobId,
        { timeline_limit: TIMELINE_PAGE_SIZE, timeline_offset: 0 },
        controller.signal,
      )
      if (controller.signal.aborted || seq !== reqSeqRef.current) return
      setTrace(data)
      setSelectedAttempt((prev) => {
        if (prev !== null && data.attempts.some((a) => a.attempt === prev)) return prev
        return data.attempts.length ? data.attempts[data.attempts.length - 1].attempt : null
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (controller.signal.aborted || seq !== reqSeqRef.current) return
      // Keep currently displayed trace when a refresh fails; allow immediate retry.
      setError(err instanceof ConsoleApiError ? err.message : 'Không tải được truy vết của job này.')
    } finally {
      if (!controller.signal.aborted && seq === reqSeqRef.current) {
        setLoading(false)
      }
    }
  }, [session.staff_jwt, jobId])

  useEffect(() => {
    setTrace(null)
    setSelectedAttempt(null)
    void loadTrace()
    return () => abortRef.current?.abort()
  }, [loadTrace])

  const loadMoreTimeline = async (att: ConsoleJobAttemptTrace) => {
    if (loadingMore || !att.has_more_timeline) return
    setLoadingMore(true)
    setError(null)
    try {
      const nextOffset = att.timeline_offset + att.timeline_limit
      const page = await getConsoleJobTrace(session.staff_jwt, jobId, {
        attempt: att.attempt,
        timeline_limit: att.timeline_limit,
        timeline_offset: nextOffset,
      })
      const nextAtt = page.attempts.find((a) => a.attempt === att.attempt)
      if (!nextAtt) return
      setTrace((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          attempts: prev.attempts.map((a) => {
            if (a.attempt !== att.attempt) return a
            const seenSpans = new Set(a.spans.map((s) => s.span_id))
            const seenTcs = new Set(a.tool_calls.map((t) => t.tool_call_id))
            const seenDenied = new Set(a.denied_tool_calls.map((d) => d.event_id))
            return {
              ...a,
              spans: [...a.spans, ...nextAtt.spans.filter((s) => !seenSpans.has(s.span_id))],
              tool_calls: [...a.tool_calls, ...nextAtt.tool_calls.filter((t) => !seenTcs.has(t.tool_call_id))],
              denied_tool_calls: [
                ...a.denied_tool_calls,
                ...nextAtt.denied_tool_calls.filter((d) => !seenDenied.has(d.event_id)),
              ],
              timeline_offset: nextAtt.timeline_offset,
              timeline_limit: nextAtt.timeline_limit,
              timeline_total: nextAtt.timeline_total,
              has_more_timeline: nextAtt.has_more_timeline,
            }
          }),
        }
      })
    } catch (err) {
      setError(err instanceof ConsoleApiError ? err.message : 'Không tải thêm được dòng thời gian.')
    } finally {
      setLoadingMore(false)
    }
  }

  const activeAttempt = useMemo(() => {
    if (!trace || !trace.attempts.length) return null
    return trace.attempts.find((a) => a.attempt === selectedAttempt) ?? trace.attempts[trace.attempts.length - 1]
  }, [trace, selectedAttempt])

  const orderedSpans = useMemo(
    () => (activeAttempt ? buildSpanTreeOrder(activeAttempt.spans) : []),
    [activeAttempt],
  )

  const jobStatusMeta = trace
    ? TRACE_JOB_STATUS[trace.status] ?? { label: 'Đã ghi nhận', tone: 'muted' as const }
    : null

  return (
    <div>
      <PageHead
        title="Chi tiết truy vết job"
        sub="Metadata vận hành chỉ đọc theo từng lượt chạy (không chứa nội dung chứng từ, prompt hay dữ liệu cá nhân)."
        right={
          <>
            <Button type="button" onClick={onBack}>
              <ArrowLeft size={14} aria-hidden />
              Danh sách job
            </Button>
            <Button type="button" onClick={() => void loadTrace()} disabled={loading}>
              <RefreshCw size={14} aria-hidden className={cn(loading && 'animate-spin')} />
              {loading ? 'Đang tải…' : 'Làm mới'}
            </Button>
          </>
        }
      />

      {error && (
        <div className="mb-4">
          <LoadError message={error} onRetry={() => void loadTrace()} />
        </div>
      )}

      {loading && trace === null ? (
        <Card className="px-4 py-8 text-[13.5px] text-muted">Đang tải dữ liệu truy vết…</Card>
      ) : trace ? (
        <div className="space-y-6">
          <Card className="p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[15px] font-semibold">{traceTaskTypeLabel(trace.task_type)}</span>
              {jobStatusMeta && <Pill tone={jobStatusMeta.tone}>{jobStatusMeta.label}</Pill>}
              <Pill tone="muted">Lượt hiện tại: {trace.current_attempt}</Pill>
              {trace.legacy_data && <Pill tone="muted">Dữ liệu cũ</Pill>}
              {trace.has_missing_logs && !trace.legacy_data && <Pill tone="amber">Dữ liệu chưa đầy đủ</Pill>}
            </div>

            <div className="mt-3 flex flex-wrap gap-2">
              <CopyIdChip label="Mã job" value={trace.job_id} />
              <CopyIdChip label="Mã trace" value={trace.trace_id} />
              <CopyIdChip label="Chuỗi ẩn danh" value={trace.tenant_ref} />
            </div>

            <div className="mt-3 grid gap-2 border-t border-line pt-3 text-[13px] sm:grid-cols-3">
              <div>
                <span className="text-muted">Tạo lúc: </span>
                <span className="font-medium">{whenFull(trace.created_at)}</span>
              </div>
              <div>
                <span className="text-muted">Bắt đầu: </span>
                <span className="font-medium">{whenFull(trace.started_at)}</span>
              </div>
              <div>
                <span className="text-muted">Hoàn tất: </span>
                <span className="font-medium">{whenFull(trace.completed_at)}</span>
              </div>
            </div>
          </Card>

          {(trace.legacy_data || trace.has_missing_logs) && (
            <Card className="border-amber/40 bg-amber-soft/35 p-4 text-[13.5px]">
              <div className="flex items-start gap-2.5">
                <AlertTriangle size={17} aria-hidden className="mt-0.5 shrink-0 text-amber" />
                <div>
                  <p className="font-semibold text-ink">
                    {trace.legacy_data
                      ? 'Dữ liệu cũ (trước Phase 2)'
                      : 'Dữ liệu truy vết có đoạn bị thiếu hoặc chưa kết thúc'}
                  </p>
                  <p className="mt-0.5 text-[13px] text-muted">
                    {trace.legacy_data
                      ? 'Job này chạy trước khi bật bảng nhật ký lượt chạy; Console vẫn hiển thị bằng chứng gọi công cụ gốc (nếu có) và đánh dấu rõ phần thiếu.'
                      : 'Một số bước chạy chưa có mốc kết thúc, bị mất quyền giữ việc hoặc chưa nhận đủ log từ runtime.'}
                  </p>
                </div>
              </div>
            </Card>
          )}

          {trace.attempts.length === 0 ? (
            <Card>
              <Empty
                title="Chưa có lượt chạy nào cho job này"
                hint="Job đang ở hàng chờ hoặc chưa được worker nhận xử lý."
              />
            </Card>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Các lượt chạy của job">
                {trace.attempts.map((att) => {
                  const st = TRACE_ATTEMPT_STATUS[att.status] ?? { label: 'Đã ghi nhận', tone: 'muted' as const }
                  const isActive = activeAttempt?.attempt === att.attempt
                  return (
                    <button
                      key={att.attempt}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      onClick={() => setSelectedAttempt(att.attempt)}
                      className={cn(
                        'inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-[13px] font-medium transition-colors',
                        isActive
                          ? 'border-momo bg-soft text-momo'
                          : 'border-line bg-surface text-ink/85 hover:bg-hover',
                      )}
                    >
                      <span>Lượt {att.attempt}</span>
                      <Pill tone={st.tone}>{st.label}</Pill>
                      {att.denied_tool_calls.length > 0 && (
                        <Pill tone="red">{att.denied_tool_calls.length} chặn</Pill>
                      )}
                    </button>
                  )
                })}
              </div>

              {activeAttempt && (
                <div className="space-y-6">
                  <Card className="p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-[15px] font-semibold">Tóm tắt lượt {activeAttempt.attempt}</h2>
                      <Pill tone={(TRACE_ATTEMPT_STATUS[activeAttempt.status] ?? { tone: 'muted' }).tone}>
                        {(TRACE_ATTEMPT_STATUS[activeAttempt.status] ?? { label: 'Đã ghi nhận' }).label}
                      </Pill>
                      {activeAttempt.model && <Pill tone="violet">Mô hình: {activeAttempt.model}</Pill>}
                      {activeAttempt.worker_id && <CopyIdChip label="Worker" value={activeAttempt.worker_id} />}
                    </div>

                    <div className="mt-3 grid gap-2 text-[13px] sm:grid-cols-4">
                      <div>
                        <span className="text-muted">Bắt đầu: </span>
                        <span>{whenFull(activeAttempt.started_at)}</span>
                      </div>
                      <div>
                        <span className="text-muted">Kết thúc: </span>
                        <span>{whenFull(activeAttempt.ended_at)}</span>
                      </div>
                      <div>
                        <span className="text-muted">Thời lượng: </span>
                        <span className="tabular-nums font-medium">{durationMs(activeAttempt.duration_ms)}</span>
                      </div>
                      <div>
                        <span className="text-muted">Hạn giữ việc: </span>
                        <span>{whenFull(activeAttempt.lease_expires_at)}</span>
                      </div>
                    </div>

                    {activeAttempt.error_code && (
                      <p className="mt-2 text-[13px] text-red">
                        Lý do lỗi lượt chạy: <span className="font-medium">{traceErrorLabel(activeAttempt.error_code)}</span>
                      </p>
                    )}

                    {activeAttempt.skipped_bots.length > 0 && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[12.5px]">
                        <span className="text-muted">Bot bị bỏ qua:</span>
                        {activeAttempt.skipped_bots.map((sb) => (
                          <Pill key={sb.bot_id} tone="amber">
                            {botLabel(sb.bot_id)} ({sb.reason === 'KILL_SWITCH' ? 'Ngắt khẩn cấp' : 'Đang tắt'})
                          </Pill>
                        ))}
                      </div>
                    )}

                    {activeAttempt.missing_reasons.length > 0 && (
                      <ul className="mt-3 space-y-1 rounded-lg border border-amber/35 bg-amber-soft/30 px-3 py-2 text-[12.5px] text-ink">
                        {activeAttempt.missing_reasons.map((r) => (
                          <li key={r}>• {TRACE_MISSING_REASON_LABEL[r] ?? 'Thiếu một phần dữ liệu truy vết'}</li>
                        ))}
                      </ul>
                    )}
                  </Card>

                  <Section title={`Định danh & phiên bản bot trong lượt ${activeAttempt.attempt}`}>
                    {activeAttempt.bots.length ? (
                      <Table head={['Bot', 'Phiên bản', 'Mô hình', 'Mã băm prompt', 'Kỹ năng sử dụng', 'Trạng thái', 'Thời lượng']}>
                        {activeAttempt.bots.map((b) => {
                          const st = TRACE_SPAN_STATUS[b.status] ?? { label: 'Đã ghi nhận', tone: 'muted' as const }
                          return (
                            <tr key={b.bot_id}>
                              <Td className="font-medium whitespace-nowrap">
                                <span className="inline-flex items-center gap-2">
                                  {isKnownBotColor(b.bot_id) && <BotDot id={b.bot_id} />}
                                  {botLabel(b.bot_id)}
                                </span>
                              </Td>
                              <Td className="tabular-nums whitespace-nowrap">
                                {b.bot_version ? `v${b.bot_version}` : '—'}
                              </Td>
                              <Td className="text-[12.5px] text-muted whitespace-nowrap">{b.model ?? '—'}</Td>
                              <Td className="whitespace-nowrap">
                                {b.prompt_hash ? <HashChip value={b.prompt_hash} /> : <span className="text-muted">—</span>}
                              </Td>
                              <Td>
                                {b.skills_used.length ? (
                                  <div className="flex flex-wrap gap-1">
                                    {b.skills_used.map((sk) => (
                                      <Pill key={`${sk.skill_id}@${sk.version}`} tone="muted">
                                        {sk.skill_id} v{sk.version}
                                      </Pill>
                                    ))}
                                  </div>
                                ) : (
                                  <span className="text-muted">—</span>
                                )}
                              </Td>
                              <Td>
                                <Pill tone={st.tone}>{st.label}</Pill>
                                {b.error_code && (
                                  <span className="mt-1 block text-[12px] text-red">{traceErrorLabel(b.error_code)}</span>
                                )}
                              </Td>
                              <Td className="tabular-nums whitespace-nowrap text-muted">{durationMs(b.duration_ms)}</Td>
                            </tr>
                          )
                        })}
                      </Table>
                    ) : (
                      <Card>
                        <Empty title="Chưa ghi nhận định danh bot trong lượt này" />
                      </Card>
                    )}
                  </Section>

                  <Section title="Dòng thời gian bước chạy (cây cha – con)">
                    {orderedSpans.length ? (
                      <Table head={['Bước thực thi', 'Bot / Công cụ', 'Nguồn', 'Trạng thái', 'Bắt đầu', 'Thời lượng']}>
                        {orderedSpans.map(({ span, depth }) => {
                          const st = TRACE_SPAN_STATUS[span.status] ?? { label: 'Đã ghi nhận', tone: 'muted' as const }
                          return (
                            <tr key={span.span_id} className={cn(span.missing_end && 'bg-amber-soft/20')}>
                              <Td>
                                <div className="flex items-center gap-2" style={{ paddingLeft: `${depth * 18}px` }}>
                                  {depth > 0 && <span aria-hidden className="text-muted">└</span>}
                                  <span className="font-medium">{traceSpanNameLabel(span.name)}</span>
                                  {span.missing_end && <Pill tone="amber">Thiếu mốc kết thúc</Pill>}
                                </div>
                                {span.error_code && (
                                  <p
                                    className="mt-0.5 text-[12px] text-red"
                                    style={{ paddingLeft: `${depth * 18}px` }}
                                  >
                                    {traceErrorLabel(span.error_code)}
                                  </p>
                                )}
                              </Td>
                              <Td className="whitespace-nowrap">
                                {span.bot_id && (
                                  <span className="inline-flex items-center gap-1.5">
                                    {isKnownBotColor(span.bot_id) && <BotDot id={span.bot_id} />}
                                    <span>{botLabel(span.bot_id)}</span>
                                    {span.bot_version && <span className="text-[12px] text-muted">v{span.bot_version}</span>}
                                  </span>
                                )}
                                {span.tool_id && (
                                  <span className="block text-[12.5px] text-muted">
                                    Công cụ: {toolLabel(span.tool_id)}
                                  </span>
                                )}
                                {!span.bot_id && !span.tool_id && <span className="text-muted">—</span>}
                              </Td>
                              <Td className="whitespace-nowrap text-[12.5px] text-muted">
                                {TRACE_SOURCE_LABEL[span.source] ?? 'Runtime'}
                              </Td>
                              <Td className="whitespace-nowrap">
                                <Pill tone={st.tone}>{st.label}</Pill>
                              </Td>
                              <Td className="whitespace-nowrap text-[12.5px] text-muted">{whenFull(span.started_at)}</Td>
                              <Td className="tabular-nums whitespace-nowrap text-muted">{durationMs(span.duration_ms)}</Td>
                            </tr>
                          )
                        })}
                      </Table>
                    ) : (
                      <Card>
                        <Empty
                          title="Chưa có dòng thời gian từ runtime cho lượt này"
                          hint="Có thể lượt chạy thuộc dữ liệu cũ hoặc log phụ trợ chưa được gửi về."
                        />
                      </Card>
                    )}
                  </Section>

                  <Section title="Lượt gọi công cụ có bằng chứng (Core)">
                    {activeAttempt.tool_calls.length ? (
                      <Table head={['Công cụ', 'Bot', 'Nguồn dữ liệu', 'Kết quả', 'Thời điểm', 'Thời lượng', 'Mã bằng chứng']}>
                        {activeAttempt.tool_calls.map((tc) => (
                          <tr key={tc.tool_call_id}>
                            <Td className="font-medium whitespace-nowrap">{toolLabel(tc.tool_id)}</Td>
                            <Td className="whitespace-nowrap">
                              <span className="inline-flex items-center gap-1.5">
                                {isKnownBotColor(tc.bot_id) && <BotDot id={tc.bot_id} />}
                                {botLabel(tc.bot_id)}
                                {tc.bot_version && <span className="text-[12px] text-muted">v{tc.bot_version}</span>}
                              </span>
                            </Td>
                            <Td className="whitespace-nowrap">
                              <Pill tone={tc.provenance === 'untrusted' ? 'amber' : 'muted'}>
                                {tc.provenance === 'untrusted' ? 'Nguồn không tin cậy' : 'Nguồn tin cậy'}
                              </Pill>
                            </Td>
                            <Td>
                              <Pill tone={tc.status === 'ok' ? 'green' : 'red'}>
                                {tc.status === 'ok' ? 'Thành công' : 'Lỗi'}
                              </Pill>
                              {tc.error_code && (
                                <span className="mt-1 block text-[12px] text-red">{traceErrorLabel(tc.error_code)}</span>
                              )}
                            </Td>
                            <Td className="whitespace-nowrap text-[12.5px] text-muted">{whenFull(tc.started_at)}</Td>
                            <Td className="tabular-nums whitespace-nowrap text-muted">{durationMs(tc.duration_ms)}</Td>
                            <Td className="whitespace-nowrap">
                              <CopyIdChip label="Mã" value={tc.tool_call_id} />
                            </Td>
                          </tr>
                        ))}
                      </Table>
                    ) : (
                      <Card>
                        <Empty title="Không có lượt gọi công cụ có bằng chứng trong lượt này" />
                      </Card>
                    )}
                  </Section>

                  <Section
                    title="Lượt gọi công cụ bị từ chối (tách khỏi bằng chứng)"
                    right={
                      activeAttempt.denied_tool_calls.length > 0 ? (
                        <Pill tone="red">
                          <ShieldOff size={12} aria-hidden />
                          {activeAttempt.denied_tool_calls.length} lượt bị từ chối
                        </Pill>
                      ) : undefined
                    }
                  >
                    {activeAttempt.denied_tool_calls.length ? (
                      <Table head={['Thời điểm', 'Nguồn chặn', 'Bot', 'Công cụ', 'Lý do từ chối', 'Thời lượng']}>
                        {activeAttempt.denied_tool_calls.map((dn) => (
                          <tr key={dn.event_id} className="bg-red-soft/20">
                            <Td className="whitespace-nowrap text-[12.5px] text-muted">{whenFull(dn.at)}</Td>
                            <Td className="whitespace-nowrap">
                              <Pill tone={dn.source === 'runtime_local' ? 'violet' : 'red'}>
                                {TRACE_SOURCE_LABEL[dn.source] ?? 'Cổng công cụ Core'}
                              </Pill>
                            </Td>
                            <Td className="whitespace-nowrap">
                              <span className="inline-flex items-center gap-1.5">
                                {isKnownBotColor(dn.bot_id) && <BotDot id={dn.bot_id} />}
                                {botLabel(dn.bot_id)}
                                {dn.bot_version && <span className="text-[12px] text-muted">v{dn.bot_version}</span>}
                              </span>
                            </Td>
                            <Td className="font-medium whitespace-nowrap">{toolLabel(dn.tool_id)}</Td>
                            <Td className="text-[13px] text-red">{traceErrorLabel(dn.error_code)}</Td>
                            <Td className="tabular-nums whitespace-nowrap text-muted">{durationMs(dn.duration_ms)}</Td>
                          </tr>
                        ))}
                      </Table>
                    ) : (
                      <Card>
                        <Empty title="Không có lượt gọi công cụ nào bị từ chối trong lượt này" />
                      </Card>
                    )}
                  </Section>

                  {activeAttempt.has_more_timeline && (
                    <div className="flex justify-center">
                      <Button
                        type="button"
                        disabled={loadingMore}
                        onClick={() => void loadMoreTimeline(activeAttempt)}
                      >
                        {loadingMore ? 'Đang tải thêm…' : 'Tải thêm dòng thời gian'}
                      </Button>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      ) : null}
    </div>
  )
}
