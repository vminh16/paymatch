import { useCallback, useEffect, useRef, useState } from 'react'
import {
  approveCaseAction,
  assignAlert,
  closeCase,
  ConsoleApiError,
  createCase,
  createCaseAction,
  createCrossAlert,
  dismissAlert,
  getAlert,
  getCase,
  newIdempotencyKey,
  rejectCaseAction,
  withdrawCaseAction,
} from '../api/client'
import { useConsoleData } from '../api/store'
import {
  ENFORCED_INDICATOR_KINDS,
  hasRole,
  type Alert,
  type AlertDetail,
  type AlertStatus,
  type Case,
  type CaseAction,
  type CaseDetail,
  type CaseStatus,
  type CrossAlert,
  type Indicator,
} from '../api/types'
import { cn } from '../lib/cn'
import { when } from '../lib/format'
import { ALERT_STATUS, alertTitle, INDICATOR, reasonLabel, SOURCE } from '../lib/labels'
import { Button, Card, Dialog, Empty, HashChip, LoadError, PageHead, Pill, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import { useNav, useSession } from '../Shell'
import { EngageDialog } from './KillSwitches'

const FILTERS: { id: string; label: string; match: (s: AlertStatus) => boolean }[] = [
  { id: 'todo', label: 'Cần xử lý', match: (s) => s === 'open' || s === 'assigned' },
  { id: 'escalated', label: 'Đã chuyển xử lý', match: (s) => s === 'escalated' },
  { id: 'dismissed', label: 'Đã bỏ qua', match: (s) => s === 'dismissed' },
]

export function Tabs<T extends string>({
  value,
  onChange,
  items,
  label,
}: {
  value: T
  onChange: (v: T) => void
  items: { id: T; label: string; n?: number }[]
  label: string
}) {
  return (
    <div role="tablist" aria-label={label} className="mb-3 flex gap-4 border-b border-line text-[13.5px]">
      {items.map((f) => (
        <button
          type="button"
          key={f.id}
          role="tab"
          aria-selected={value === f.id}
          onClick={() => onChange(f.id)}
          className={cn('-mb-px border-b-2 pb-2', value === f.id ? 'border-momo font-medium text-ink' : 'border-transparent text-muted hover:text-ink')}
        >
          {f.label}{f.n !== undefined && <span className="ml-1 text-muted">{f.n}</span>}
        </button>
      ))}
    </div>
  )
}

export function Alerts({ id }: { id?: string }) {
  const { alerts, refreshAlerts } = useConsoleData()
  const all = alerts.data ?? []
  const initialFilter = id
    ? (FILTERS.find((f) => f.match(all.find((a) => a.alert_id === id)?.status ?? 'open'))?.id ?? 'todo')
    : 'todo'
  const [filter, setFilter] = useState(initialFilter)
  const [picked, setPicked] = useState<string | undefined>(id)

  const list = all.filter((a) => FILTERS.find((f) => f.id === filter)!.match(a.status))
  const current = list.find((a) => a.alert_id === picked) ?? list[0]

  return (
    <div>
      <PageHead
        title="Cảnh báo"
        sub="Dấu hiệu gian lận từ bot, kênh thanh toán và SIMO trên toàn mạng. Cửa hàng chỉ hiện bằng mã ẩn danh."
      />

      {alerts.error && (
        <div className="mb-4">
          <LoadError message={alerts.error} onRetry={() => void refreshAlerts()} />
        </div>
      )}

      {alerts.loading && alerts.data === null ? (
        <Card className="px-4 py-6 text-[13.5px] text-muted">Đang tải danh sách cảnh báo…</Card>
      ) : alerts.data !== null ? (
        <>
          <Tabs
            label="Lọc cảnh báo"
            value={filter}
            onChange={(v) => {
              setFilter(v)
              setPicked(undefined)
            }}
            items={FILTERS.map((f) => ({
              id: f.id,
              label: f.label,
              n: all.filter((a) => f.match(a.status)).length,
            }))}
          />
          <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
            <Card className="divide-y divide-line self-start">
              {list.map((a) => (
                <button
                  type="button"
                  key={a.alert_id}
                  onClick={() => setPicked(a.alert_id)}
                  aria-current={current?.alert_id === a.alert_id}
                  className={cn('block w-full px-3 py-2.5 text-left', current?.alert_id === a.alert_id ? 'bg-soft' : 'hover:bg-hover')}
                >
                  <span className="flex items-center gap-2 text-[12.5px] text-muted">
                    <span className={cn('font-medium', ALERT_STATUS[a.status].tone === 'red' ? 'text-red' : ALERT_STATUS[a.status].tone === 'amber' ? 'text-amber' : ALERT_STATUS[a.status].tone === 'violet' ? 'text-violet' : 'text-muted')}>
                      {ALERT_STATUS[a.status].label}
                    </span>
                    <span className="ml-auto">{when(a.created_at)}</span>
                  </span>
                  <span className="mt-0.5 block text-[13.5px] font-medium">{alertTitle(a)}</span>
                  <span className="block text-[12.5px] text-muted">
                    {SOURCE[a.source]} · {a.source_tenant_count} cửa hàng
                    {a.assignee_name ? ` · ${a.assignee_name}` : ''}
                  </span>
                </button>
              ))}
              {!list.length && <Empty title="Hết việc ở đây" />}
            </Card>
            {current ? <AlertDetailPane key={current.alert_id} summary={current} /> : <span />}
          </div>
        </>
      ) : null}
    </div>
  )
}

type AlertDialog = 'cross_alert' | 'kill_indicator' | 'open_case' | 'dismiss' | null

function AlertDetailPane({ summary }: { summary: Alert }) {
  const { crossAlerts, killSwitches, refreshAlerts, refreshCases, refreshCrossAlerts } = useConsoleData()
  const session = useSession()
  const go = useNav()
  const me = session.staff
  const act = useAct()

  const [detail, setDetail] = useState<AlertDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [assigning, setAssigning] = useState(false)
  const [dialog, setDialog] = useState<AlertDialog>(null)
  const assignIdemRef = useRef<{ alertId: string; key: string } | null>(null)

  const loadDetail = useCallback(
    async (signal?: AbortSignal) => {
      setLoading((prev) => (detail === null ? true : prev))
      setError(null)
      try {
        const d = await getAlert(session.staff_jwt, summary.alert_id, signal)
        if (!signal?.aborted) {
          setDetail(d)
          setLoading(false)
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!signal?.aborted) {
          setError(err instanceof ConsoleApiError ? err.message : 'Không tải được chi tiết cảnh báo.')
          setLoading(false)
        }
      }
    },
    [session.staff_jwt, summary.alert_id, detail],
  )

  useEffect(() => {
    const controller = new AbortController()
    setDetail(null)
    setLoading(true)
    setError(null)
    void getAlert(session.staff_jwt, summary.alert_id, controller.signal)
      .then((d) => {
        if (!controller.signal.aborted) {
          setDetail(d)
          setLoading(false)
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!controller.signal.aborted) {
          setError(err instanceof ConsoleApiError ? err.message : 'Không tải được chi tiết cảnh báo.')
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [session.staff_jwt, summary.alert_id, summary.status, summary.assignee, summary.source_tenant_count])

  const alert = detail ?? summary
  const closed = alert.status === 'dismissed' || alert.status === 'escalated'
  const ksList = killSwitches.data ?? []
  const killedIndicatorIds = new Set(
    ksList
      .filter((k) => k.status === 'engaged' && k.scope === 'indicator' && k.target_id)
      .map((k) => k.target_id!),
  )
  const anyKilled = alert.indicator_ids.some((iid) => killedIndicatorIds.has(iid))
  const allKilled =
    alert.indicator_ids.length > 0 && alert.indicator_ids.every((iid) => killedIndicatorIds.has(iid))
  const crossOf = (crossAlerts.data ?? []).find(
    (x) => x.status === 'published' && x.indicator_ids.some((iid) => alert.indicator_ids.includes(iid)),
  )

  const enforceableIndicators = (detail?.indicators ?? []).filter((ind) => ENFORCED_INDICATOR_KINDS.has(ind.kind))
  const killableIndicators = enforceableIndicators.filter((ind) => !killedIndicatorIds.has(ind.indicator_id))

  const handleAssignToMe = async () => {
    if (assigning) return
    if (!assignIdemRef.current || assignIdemRef.current.alertId !== alert.alert_id) {
      assignIdemRef.current = { alertId: alert.alert_id, key: newIdempotencyKey() }
    }
    setAssigning(true)
    try {
      const res = await act(async () => {
        await assignAlert(session.staff_jwt, alert.alert_id, me.staff_id, assignIdemRef.current!.key)
        await refreshAlerts()
      }, 'Bạn đang xử lý cảnh báo này')
      if (res.ok) assignIdemRef.current = null
    } finally {
      setAssigning(false)
    }
  }

  return (
    <Card className="p-4">
      <p className="text-[12.5px] text-muted">
        {ALERT_STATUS[alert.status].label} · người xử lý: {alert.assignee_name ?? 'Chưa giao'}
      </p>
      <h2 className="mt-1 text-[17px] font-semibold">{alertTitle(alert)}</h2>
      <p className="text-[13.5px] text-muted">
        {SOURCE[alert.source]} · thấy ở {alert.source_tenant_count} cửa hàng
      </p>

      {!closed && (
        <div className="mt-4 rounded-md border border-line p-3">
          <p className="text-[13.5px]">
            <span className="font-semibold">Thao tác nhanh:</span>{' '}
            {alert.source === 'rail' && !allKilled
              ? 'Dấu hiệu từ kênh thanh toán nên ngắt khẩn cấp ngay; gỡ cần Trưởng nhóm Rủi ro khác duyệt.'
              : 'Phát cảnh báo chéo kéo hóa đơn chưa chi ở cửa hàng khác về vàng để bắt buộc xác minh.'}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button
              variant="primary"
              disabled={!detail || detail.indicators.length === 0}
              onClick={() => setDialog('cross_alert')}
            >
              Phát cảnh báo chéo
            </Button>
            {alert.assignee !== me.staff_id && (
              <Button disabled={assigning} onClick={() => void handleAssignToMe()}>
                {assigning ? 'Đang nhận…' : 'Nhận xử lý'}
              </Button>
            )}
            {!allKilled && (
              <Button
                variant={alert.source === 'rail' ? 'danger' : 'outline'}
                disabled={!detail || killableIndicators.length === 0}
                title={
                  detail && killableIndicators.length === 0
                    ? enforceableIndicators.length === 0
                      ? 'Loại dấu hiệu này chưa được cổng thanh toán hỗ trợ ngắt khẩn cấp'
                      : 'Mọi dấu hiệu hỗ trợ đều đã bị ngắt khẩn cấp'
                    : undefined
                }
                onClick={() => setDialog('kill_indicator')}
              >
                Ngắt khẩn cấp
              </Button>
            )}
            <Button onClick={() => setDialog('open_case')}>Mở hồ sơ</Button>
            <Button variant="ghost" onClick={() => setDialog('dismiss')}>Bỏ qua</Button>
          </div>
        </div>
      )}

      {anyKilled && !closed && (
        <p className="mt-3 text-[13.5px] text-red">
          Dấu hiệu này đang bị ngắt khẩn cấp: cổng thanh toán đã chặn mọi khoản chi tới nó.
        </p>
      )}
      {crossOf && (
        <p className="mt-3 text-[13.5px]">
          Đã phát cảnh báo chéo ({crossOf.published_by_name ?? 'Nhân viên rủi ro'}, {when(crossOf.published_at)}):{' '}
          <span className="font-medium tabular-nums">{crossOf.affected_invoice_count}</span> hóa đơn bị kéo về vàng.
        </p>
      )}
      {alert.status === 'dismissed' && alert.dismiss_note && (
        <p className="mt-3 text-[13.5px] text-muted">Ghi chú bỏ qua: “{alert.dismiss_note}”</p>
      )}

      {error && (
        <div className="mt-4">
          <LoadError message={error} onRetry={() => void loadDetail()} />
        </div>
      )}

      {loading && !detail ? (
        <p className="mt-6 text-[13.5px] text-muted">Đang tải chi tiết dấu hiệu và lịch sử xuất hiện…</p>
      ) : detail ? (
        <>
          <Section title="Dấu hiệu">
            <Table head={['Loại', 'Giá trị (đã băm)', 'Số lần bị báo', 'Trạng thái']}>
              {detail.indicators.map((ind) => {
                const isKilled = killedIndicatorIds.has(ind.indicator_id)
                return (
                  <tr key={ind.indicator_id}>
                    <Td className="whitespace-nowrap">{INDICATOR[ind.kind]}</Td>
                    <Td className="whitespace-nowrap"><HashChip value={ind.value_hash} /></Td>
                    <Td className="tabular-nums">{ind.flags_count}</Td>
                    <Td className="whitespace-nowrap">
                      {isKilled ? (
                        <Pill tone="red">Dấu hiệu này đang bị ngắt khẩn cấp</Pill>
                      ) : (
                        <span className="text-[12.5px] text-muted">Bình thường</span>
                      )}
                    </Td>
                  </tr>
                )
              })}
            </Table>
          </Section>

          <Section title="Đã thấy ở (ẩn danh cửa hàng)">
            {detail.occurrences.length ? (
              <Table head={['Mã cửa hàng ẩn danh', 'Lúc', 'Lý do']}>
                {detail.occurrences.map((o, i) => (
                  <tr key={`${o.tenant_ref}-${i}`}>
                    <Td className="font-mono text-[12.5px]">{o.tenant_ref}</Td>
                    <Td className="whitespace-nowrap text-muted">{when(o.at)}</Td>
                    <Td>{o.reason_codes.map(reasonLabel).join(', ') || '—'}</Td>
                  </tr>
                ))}
              </Table>
            ) : (
              <Card className="px-4 py-3 text-[13.5px] text-muted">Chưa ghi nhận chi tiết lượt xuất hiện.</Card>
            )}
          </Section>
        </>
      ) : null}

      {dialog === 'cross_alert' && detail && (
        <CrossAlertDialog
          alert={detail}
          onClose={() => setDialog(null)}
          onDone={async () => {
            await Promise.all([refreshAlerts(), refreshCrossAlerts()])
          }}
        />
      )}
      {dialog === 'dismiss' && (
        <ReasonDialog
          title="Bỏ qua cảnh báo"
          label="Vì sao bỏ qua?"
          confirm="Bỏ qua"
          onClose={() => setDialog(null)}
          onConfirm={async (note, idemKey) => {
            const res = await act(async () => {
              await dismissAlert(session.staff_jwt, alert.alert_id, note, idemKey)
              await refreshAlerts()
            }, 'Đã bỏ qua cảnh báo')
            return res.ok
          }}
        />
      )}
      {dialog === 'open_case' && (
        <ReasonDialog
          title="Mở hồ sơ xử lý rủi ro"
          effect="Tạo hồ sơ điều tra gắn với cảnh báo này để ghi chú hoặc gửi đề xuất chặn cứng theo danh sách SIMO (cần Trưởng nhóm Rủi ro khác duyệt)."
          label="Tóm tắt hồ sơ"
          confirm="Mở hồ sơ"
          onClose={() => setDialog(null)}
          onConfirm={async (summaryText, idemKey) => {
            let createdId: string | null = null
            const res = await act(async () => {
              const c = await createCase(
                session.staff_jwt,
                { alert_ids: [alert.alert_id], summary: summaryText },
                idemKey,
              )
              createdId = c.case_id
              await Promise.all([refreshAlerts(), refreshCases()])
            }, 'Đã mở hồ sơ rủi ro mới')
            if (res.ok && createdId) go({ page: 'cases', id: createdId })
            return res.ok
          }}
        />
      )}
      {dialog === 'kill_indicator' && detail && (
        <PickIndicatorKill indicators={killableIndicators} onClose={() => setDialog(null)} />
      )}
    </Card>
  )
}

function PickIndicatorKill({ indicators, onClose }: { indicators: Indicator[]; onClose: () => void }) {
  const [picked, setPicked] = useState<Indicator | null>(indicators.length === 1 ? indicators[0] : null)
  if (picked) {
    return (
      <EngageDialog
        preset={{
          scope: 'indicator',
          target_id: picked.indicator_id,
          target_label: `${INDICATOR[picked.kind]} · ${picked.value_hash.slice(0, 12)}…`,
        }}
        onClose={onClose}
      />
    )
  }
  return (
    <Dialog title="Ngắt dấu hiệu nào?" onClose={onClose}>
      <div className="mt-3 space-y-2">
        {indicators.map((ind) => (
          <Button key={ind.indicator_id} className="w-full justify-start" onClick={() => setPicked(ind)}>
            {INDICATOR[ind.kind]} · <HashChip value={ind.value_hash} />
          </Button>
        ))}
      </div>
    </Dialog>
  )
}

function CrossAlertDialog({
  alert,
  onClose,
  onDone,
}: {
  alert: AlertDetail
  onClose: () => void
  onDone: () => Promise<void>
}) {
  const session = useSession()
  const act = useAct()
  const [picked, setPicked] = useState<string[]>(alert.indicators.map((i) => i.indicator_id))
  const reasons = alert.reason_codes.length ? alert.reason_codes : ['CROSS_ALERT_HIT']

  return (
    <ReasonDialog
      title="Phát cảnh báo chéo"
      effect="Hóa đơn chưa chi ở mọi cửa hàng khác khớp dấu hiệu sẽ chuyển vàng, bắt buộc gọi xác minh trước khi trả. Không chặn tiền."
      label="Ghi chú cho đồng nghiệp"
      confirm="Phát cảnh báo"
      ready={picked.length > 0}
      payloadKey={picked.join(',')}
      onClose={onClose}
      onConfirm={async (note, idemKey) => {
        const res = await act(async () => {
          await createCrossAlert(
            session.staff_jwt,
            {
              alert_id: alert.alert_id,
              indicator_ids: picked,
              reason_codes: reasons,
              note,
            },
            idemKey,
          )
          await onDone()
        }, 'Đã phát cảnh báo chéo toàn mạng')
        return res.ok
      }}
    >
      <fieldset className="mt-4">
        <legend className="text-[13px] font-medium">Dấu hiệu đưa vào cảnh báo</legend>
        {alert.indicators.map((ind) => (
          <label key={ind.indicator_id} className="mt-1.5 flex items-center gap-2 text-[13.5px]">
            <input
              type="checkbox"
              checked={picked.includes(ind.indicator_id)}
              onChange={(e) =>
                setPicked((p) => (e.target.checked ? [...p, ind.indicator_id] : p.filter((x) => x !== ind.indicator_id)))
              }
              className="accent-momo"
            />
            <span>{INDICATOR[ind.kind]}</span>
            <HashChip value={ind.value_hash} />
          </label>
        ))}
      </fieldset>
    </ReasonDialog>
  )
}

const CASE_FILTERS: { id: CaseStatus; label: string }[] = [
  { id: 'open', label: 'Đang mở' },
  { id: 'closed', label: 'Đã đóng' },
]

const CASE_ACTION_STATUS: Record<CaseAction['status'], { label: string; tone: 'amber' | 'green' | 'red' | 'muted' }> = {
  proposed: { label: 'Chờ duyệt', tone: 'amber' },
  approved: { label: 'Đã duyệt', tone: 'green' },
  applied: { label: 'Đã áp dụng', tone: 'green' },
  rejected: { label: 'Bị từ chối', tone: 'red' },
  withdrawn: { label: 'Đã rút', tone: 'muted' },
}

export function Cases({ id }: { id?: string }) {
  const { cases, refreshCases } = useConsoleData()
  const session = useSession()
  const act = useAct()
  const all = cases.data ?? []
  const initialFilter: CaseStatus = id
    ? (all.find((c) => c.case_id === id)?.status ?? 'open')
    : 'open'
  const [filter, setFilter] = useState<CaseStatus>(initialFilter)
  const [picked, setPicked] = useState<string | undefined>(id)
  const [creating, setCreating] = useState(false)

  const list = all.filter((c) => c.status === filter)
  const current = list.find((c) => c.case_id === picked) ?? list[0]

  return (
    <div>
      <PageHead
        title="Hồ sơ rủi ro"
        sub="Theo dõi điều tra rủi ro, đề xuất chặn cứng theo danh sách chính thức SIMO và gỡ cảnh báo chéo (bắt buộc 2 người duyệt)."
        right={
          <Button variant="primary" onClick={() => setCreating(true)}>
            Mở hồ sơ mới
          </Button>
        }
      />

      {cases.error && (
        <div className="mb-4">
          <LoadError message={cases.error} onRetry={() => void refreshCases()} />
        </div>
      )}

      {cases.loading && cases.data === null ? (
        <Card className="px-4 py-6 text-[13.5px] text-muted">Đang tải danh sách hồ sơ rủi ro…</Card>
      ) : cases.data !== null ? (
        <>
          <Tabs
            label="Lọc hồ sơ"
            value={filter}
            onChange={(v) => {
              setFilter(v)
              setPicked(undefined)
            }}
            items={CASE_FILTERS.map((f) => ({
              id: f.id,
              label: f.label,
              n: all.filter((c) => c.status === f.id).length,
            }))}
          />
          <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
            <Card className="divide-y divide-line self-start">
              {list.map((c) => (
                <button
                  type="button"
                  key={c.case_id}
                  onClick={() => setPicked(c.case_id)}
                  aria-current={current?.case_id === c.case_id}
                  className={cn(
                    'block w-full px-3 py-2.5 text-left',
                    current?.case_id === c.case_id ? 'bg-soft' : 'hover:bg-hover',
                  )}
                >
                  <span className="flex items-center gap-2 text-[12.5px] text-muted">
                    <span className={c.status === 'open' ? 'font-medium text-momo' : 'text-muted'}>
                      {c.status === 'open' ? 'Đang mở' : 'Đã đóng'}
                    </span>
                    {(c.pending_action_count ?? 0) > 0 && (
                      <Pill tone="amber">{c.pending_action_count} chờ duyệt</Pill>
                    )}
                    <span className="ml-auto">{when(c.created_at)}</span>
                  </span>
                  <span className="mt-0.5 block text-[13.5px] font-medium">{c.summary}</span>
                  <span className="block text-[12.5px] text-muted">
                    {c.created_by_name ?? 'Nhân viên rủi ro'} · {c.alert_ids.length} cảnh báo
                  </span>
                </button>
              ))}
              {!list.length && <Empty title="Không có hồ sơ nào" />}
            </Card>
            {current ? <CaseDetailPane key={current.case_id} summary={current} /> : <span />}
          </div>
        </>
      ) : null}

      {creating && (
        <ReasonDialog
          title="Mở hồ sơ rủi ro mới"
          label="Tóm tắt nội dung điều tra"
          confirm="Mở hồ sơ"
          onClose={() => setCreating(false)}
          onConfirm={async (summaryText, idemKey) => {
            let newId: string | null = null
            const res = await act(async () => {
              const c = await createCase(session.staff_jwt, { alert_ids: [], summary: summaryText }, idemKey)
              newId = c.case_id
              await refreshCases()
            }, 'Đã mở hồ sơ rủi ro mới')
            if (res.ok && newId) {
              setFilter('open')
              setPicked(newId)
            }
            return res.ok
          }}
        />
      )}
    </div>
  )
}

const caseAlertTitle = (a: Alert | undefined) => (a ? `${alertTitle(a)} (${when(a.created_at)})` : 'Cảnh báo đã gắn')

function CaseDetailPane({ summary }: { summary: Case }) {
  const { refreshCases, refreshCrossAlerts, alerts } = useConsoleData()
  const alertsById = new Map((alerts.data ?? []).map((a) => [a.alert_id, a]))
  const session = useSession()
  const go = useNav()
  const act = useAct()

  const [detail, setDetail] = useState<CaseDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [dialog, setDialog] = useState<'note' | 'hard_block' | 'close' | null>(null)

  const reloadDetail = useCallback(
    async (signal?: AbortSignal) => {
      setError(null)
      try {
        const d = await getCase(session.staff_jwt, summary.case_id, signal)
        if (!signal?.aborted) {
          setDetail(d)
          setLoading(false)
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!signal?.aborted) {
          setError(err instanceof ConsoleApiError ? err.message : 'Không tải được chi tiết hồ sơ.')
          setLoading(false)
        }
      }
    },
    [session.staff_jwt, summary.case_id],
  )

  useEffect(() => {
    const controller = new AbortController()
    setDetail(null)
    setLoading(true)
    setError(null)
    void reloadDetail(controller.signal)
    return () => controller.abort()
  }, [reloadDetail])

  const c = detail ?? summary
  const isOpen = c.status === 'open'
  const hasPendingProposals = detail
    ? detail.actions.some((a) => a.status === 'proposed')
    : (c.pending_action_count ?? 0) > 0

  return (
    <Card className="p-4">
      <p className="text-[12.5px] text-muted">
        {isOpen ? 'Đang mở' : 'Đã đóng'} · {c.created_by_name ?? 'Nhân viên rủi ro'} mở lúc {when(c.created_at)}
      </p>
      <h2 className="mt-1 text-[17px] font-semibold">{c.summary}</h2>
      {c.alert_ids.length > 0 && (
        <p className="mt-1 text-[13px] text-muted">
          Gắn với {c.alert_ids.length} cảnh báo:{' '}
          {c.alert_ids.map((aid, idx) => (
            <span key={aid}>
              {idx > 0 && ', '}
              <button
                type="button"
                className="text-momo hover:underline"
                onClick={() => go({ page: 'alerts', id: aid })}
              >
                {caseAlertTitle(alertsById.get(aid))}
              </button>
            </span>
          ))}
        </p>
      )}
      {!isOpen && c.close_note && (
        <p className="mt-2 text-[13px] text-muted">
          Kết luận đóng hồ sơ ({c.closed_by_name ?? 'Nhân viên rủi ro'}): “{c.close_note}”
        </p>
      )}

      {isOpen && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={() => setDialog('note')}>Thêm ghi chú</Button>
          <Button
            variant="primary"
            disabled={!detail || detail.indicators.length === 0}
            title={
              detail && detail.indicators.length === 0
                ? 'Hồ sơ chưa gắn cảnh báo có dấu hiệu để chặn cứng'
                : undefined
            }
            onClick={() => setDialog('hard_block')}
          >
            Đề xuất chặn cứng
          </Button>
          <Button
            variant="ghost"
            className="ml-auto"
            disabled={hasPendingProposals}
            title={
              hasPendingProposals
                ? 'Cần duyệt hoặc từ chối hết đề xuất đang chờ trước khi đóng hồ sơ.'
                : undefined
            }
            onClick={() => setDialog('close')}
          >
            Đóng hồ sơ
          </Button>
        </div>
      )}

      {error && (
        <div className="mt-4">
          <LoadError message={error} onRetry={() => void reloadDetail()} />
        </div>
      )}

      {loading && !detail ? (
        <p className="mt-6 text-[13.5px] text-muted">Đang tải diễn biến hồ sơ…</p>
      ) : detail ? (
        <Section title="Diễn biến & phê duyệt">
          {detail.actions.length ? (
            <Table head={['Lúc', 'Người tạo', 'Nội dung', 'Trạng thái', '']}>
              {detail.actions.map((a) => (
                <CaseActionRow
                  key={a.action_id}
                  action={a}
                  caseOpen={isOpen}
                  onUpdated={async () => {
                    await Promise.all([reloadDetail(), refreshCases(), refreshCrossAlerts()])
                  }}
                />
              ))}
            </Table>
          ) : (
            <Card className="px-4 py-4 text-[13.5px] text-muted">Chưa có ghi chú hay đề xuất nào trong hồ sơ này.</Card>
          )}
        </Section>
      ) : null}

      {dialog === 'note' && (
        <ReasonDialog
          title="Thêm ghi chú"
          label="Nội dung ghi chú"
          confirm="Lưu ghi chú"
          onClose={() => setDialog(null)}
          onConfirm={async (text, idemKey) => {
            const res = await act(async () => {
              await createCaseAction(
                session.staff_jwt,
                c.case_id,
                { type: 'note', payload: { text } },
                idemKey,
              )
              await reloadDetail()
            }, 'Đã lưu ghi chú')
            return res.ok
          }}
        />
      )}

      {dialog === 'hard_block' && detail && (
        <ProposeHardBlockDialog
          caseId={c.case_id}
          indicators={detail.indicators}
          onClose={() => setDialog(null)}
          onDone={async () => {
            await Promise.all([reloadDetail(), refreshCases()])
          }}
        />
      )}

      {dialog === 'close' && (
        <ReasonDialog
          title="Đóng hồ sơ rủi ro"
          label="Kết luận"
          confirm="Đóng hồ sơ"
          onClose={() => setDialog(null)}
          onConfirm={async (note, idemKey) => {
            const res = await act(async () => {
              await closeCase(session.staff_jwt, c.case_id, note, idemKey)
              await Promise.all([reloadDetail(), refreshCases()])
            }, 'Đã đóng hồ sơ rủi ro')
            return res.ok
          }}
        />
      )}
    </Card>
  )
}

function ProposeHardBlockDialog({
  caseId,
  indicators,
  onClose,
  onDone,
}: {
  caseId: string
  indicators: Indicator[]
  onClose: () => void
  onDone: () => Promise<void>
}) {
  const session = useSession()
  const act = useAct()
  const [picked, setPicked] = useState<string[]>(indicators.map((i) => i.indicator_id))

  return (
    <ReasonDialog
      title="Đề xuất chặn cứng theo danh sách chính thức"
      effect="Hệ thống kiểm tra dấu hiệu trên danh sách chính thức (SIMO). Nếu hợp lệ và được Trưởng nhóm Rủi ro khác phê duyệt, cổng thanh toán sẽ từ chối mọi khoản chi khớp dấu hiệu."
      label="Mã tham chiếu danh sách chính thức (ví dụ SIMO-2026-001)"
      confirm="Gửi đề xuất chặn cứng"
      danger
      ready={picked.length > 0}
      payloadKey={picked.join(',')}
      onClose={onClose}
      onConfirm={async (listRef, idemKey) => {
        const res = await act(async () => {
          await createCaseAction(
            session.staff_jwt,
            caseId,
            { type: 'propose_hard_block', payload: { indicator_ids: picked, list_ref: listRef } },
            idemKey,
          )
          await onDone()
        }, 'Đã gửi đề xuất chặn cứng (chờ Trưởng nhóm Rủi ro khác duyệt)')
        return res.ok
      }}
    >
      <fieldset className="mt-4">
        <legend className="text-[13px] font-medium">Dấu hiệu áp dụng chặn cứng</legend>
        {indicators.map((ind) => (
          <label key={ind.indicator_id} className="mt-1.5 flex items-center gap-2 text-[13.5px]">
            <input
              type="checkbox"
              checked={picked.includes(ind.indicator_id)}
              onChange={(e) =>
                setPicked((prev) =>
                  e.target.checked ? [...prev, ind.indicator_id] : prev.filter((x) => x !== ind.indicator_id),
                )
              }
              className="accent-momo"
            />
            <span>{INDICATOR[ind.kind]}</span>
            <HashChip value={ind.value_hash} />
          </label>
        ))}
      </fieldset>
    </ReasonDialog>
  )
}

function CaseActionRow({
  action: a,
  caseOpen,
  onUpdated,
}: {
  action: CaseAction
  caseOpen: boolean
  onUpdated: () => Promise<void>
}) {
  const session = useSession()
  const me = session.staff
  const act = useAct()
  const [approving, setApproving] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const [withdrawing, setWithdrawing] = useState(false)
  const approveIdemRef = useRef<{ actionId: string; key: string } | null>(null)
  const withdrawIdemRef = useRef<{ actionId: string; key: string } | null>(null)

  const isLead = hasRole(me, ['risk_lead'])
  const isMaker = a.maker === me.staff_id
  const canDecide = caseOpen && a.status === 'proposed' && isLead && !isMaker
  const disabledReason = !isLead
    ? 'Chỉ Trưởng nhóm Rủi ro mới có quyền phê duyệt.'
    : isMaker
      ? 'Bạn là người đề xuất; cần Trưởng nhóm Rủi ro khác phê duyệt.'
      : undefined

  const text =
    a.type === 'note'
      ? String(a.payload.text ?? '')
      : a.type === 'propose_hard_block'
        ? `Đề xuất chặn cứng theo ${String(a.payload.list_ref ?? 'danh sách chính thức')}`
        : 'Đề xuất gỡ cảnh báo chéo toàn mạng'

  const handleApprove = async () => {
    if (approving || !canDecide) return
    if (!approveIdemRef.current || approveIdemRef.current.actionId !== a.action_id) {
      approveIdemRef.current = { actionId: a.action_id, key: newIdempotencyKey() }
    }
    setApproving(true)
    try {
      const res = await act(async () => {
        await approveCaseAction(session.staff_jwt, a.action_id, approveIdemRef.current!.key)
        await onUpdated()
      }, 'Đã duyệt và áp dụng đề xuất')
      if (res.ok) approveIdemRef.current = null
    } finally {
      setApproving(false)
    }
  }

  const handleWithdraw = async () => {
    if (withdrawing || !isMaker || !caseOpen || a.status !== 'proposed') return
    if (!withdrawIdemRef.current || withdrawIdemRef.current.actionId !== a.action_id) {
      withdrawIdemRef.current = { actionId: a.action_id, key: newIdempotencyKey() }
    }
    setWithdrawing(true)
    try {
      const res = await act(async () => {
        await withdrawCaseAction(session.staff_jwt, a.action_id, withdrawIdemRef.current!.key)
        await onUpdated()
      }, 'Đã rút đề xuất')
      if (res.ok) withdrawIdemRef.current = null
    } finally {
      setWithdrawing(false)
    }
  }

  const st = CASE_ACTION_STATUS[a.status]

  return (
    <tr className={cn(canDecide && 'bg-violet-soft/40')}>
      <Td className="whitespace-nowrap text-muted">{when(a.created_at)}</Td>
      <Td className="whitespace-nowrap">{a.maker_name ?? 'Nhân viên rủi ro'}</Td>
      <Td className={cn(a.type !== 'note' && 'font-medium')}>
        {text}
        {a.checker && (
          <span className="block text-[12.5px] font-normal text-muted">
            {a.checker_name ?? 'Trưởng nhóm rủi ro'} {a.status === 'rejected' ? 'từ chối' : 'duyệt'}
            {a.decided_at ? ` · ${when(a.decided_at)}` : ''}
            {a.decision_note ? ` — “${a.decision_note}”` : ''}
          </span>
        )}
        {a.status === 'proposed' && disabledReason && (
          <span className="block text-[12.5px] font-normal text-muted">{disabledReason}</span>
        )}
      </Td>
      <Td className="whitespace-nowrap">
        {a.type !== 'note' && <Pill tone={st.tone}>{st.label}</Pill>}
      </Td>
      <Td className="text-right whitespace-nowrap">
        {caseOpen && a.status === 'proposed' && (
          <span className="inline-flex gap-1.5">
            {isMaker && (
              <Button
                variant="ghost"
                disabled={withdrawing}
                onClick={() => void handleWithdraw()}
              >
                {withdrawing ? 'Đang rút…' : 'Rút đề xuất'}
              </Button>
            )}
            <Button
              variant="ghost"
              disabled={!canDecide}
              title={disabledReason}
              onClick={() => setRejecting(true)}
            >
              Từ chối
            </Button>
            <Button
              variant="primary"
              disabled={!canDecide || approving}
              title={disabledReason}
              onClick={() => void handleApprove()}
            >
              {approving ? 'Đang duyệt…' : 'Duyệt'}
            </Button>
          </span>
        )}
        {rejecting && (
          <ReasonDialog
            title="Từ chối đề xuất"
            label="Lý do từ chối"
            confirm="Từ chối"
            onClose={() => setRejecting(false)}
            onConfirm={async (note, idemKey) => {
              const res = await act(async () => {
                await rejectCaseAction(session.staff_jwt, a.action_id, note, idemKey)
                await onUpdated()
              }, 'Đã từ chối đề xuất')
              return res.ok
            }}
          />
        )}
      </Td>
    </tr>
  )
}

export function CrossAlerts() {
  const { crossAlerts, refreshCrossAlerts, refreshCases } = useConsoleData()
  const session = useSession()
  const go = useNav()
  const act = useAct()
  const list = crossAlerts.data ?? []
  const [withdrawing, setWithdrawing] = useState<CrossAlert | null>(null)

  return (
    <div>
      <PageHead
        title="Cảnh báo chéo"
        sub="Một người (Chuyên viên/Trưởng nhóm Rủi ro) phát được ngay từ màn Cảnh báo. Gỡ cảnh báo chéo đi qua hồ sơ và cần Trưởng nhóm Rủi ro khác phê duyệt."
      />

      {crossAlerts.error && (
        <div className="mb-4">
          <LoadError message={crossAlerts.error} onRetry={() => void refreshCrossAlerts()} />
        </div>
      )}

      {crossAlerts.loading && crossAlerts.data === null ? (
        <Card className="px-4 py-6 text-[13.5px] text-muted">Đang tải danh sách cảnh báo chéo…</Card>
      ) : crossAlerts.data !== null ? (
        list.length ? (
          <Table head={['Lý do', 'Dấu hiệu', 'Ghi chú', 'Hóa đơn bị kéo về vàng', 'Phát bởi', 'Trạng thái', '']}>
            {list.map((x) => (
              <tr key={x.cross_alert_id}>
                <Td className="min-w-[160px] font-medium">{x.reason_codes.map(reasonLabel).join(', ') || '—'}</Td>
                <Td className="min-w-[160px] text-muted">
                  {(x.indicators ?? []).length
                    ? x.indicators!.map((ind) => `${INDICATOR[ind.kind]} (${ind.value_hash.slice(0, 8)}…)`).join(', ')
                    : `${x.indicator_ids.length} dấu hiệu`}
                </Td>
                <Td className="min-w-[180px] max-w-[280px] text-muted">{x.note || '—'}</Td>
                <Td className="whitespace-nowrap tabular-nums">{x.affected_invoice_count}</Td>
                <Td className="whitespace-nowrap text-muted">
                  {x.published_by_name ?? 'Nhân viên rủi ro'} · {when(x.published_at)}
                </Td>
                <Td className={cn('whitespace-nowrap', x.status === 'withdrawn' ? 'text-muted' : 'font-medium text-momo')}>
                  {x.status === 'withdrawn' ? 'Đã gỡ' : 'Hiệu lực'}
                </Td>
                <Td className="text-right whitespace-nowrap">
                  {x.status === 'published' && (
                    <Button onClick={() => setWithdrawing(x)}>Đề xuất gỡ</Button>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        ) : (
          <Card>
            <Empty title="Chưa có cảnh báo chéo" hint="Chọn một cảnh báo ở mục Cảnh báo để phát cảnh báo chéo toàn mạng." />
          </Card>
        )
      ) : null}

      {withdrawing && (
        <ReasonDialog
          title="Đề xuất gỡ cảnh báo chéo"
          effect="Mở một hồ sơ mới kèm đề xuất gỡ cảnh báo chéo. Cảnh báo vẫn hiệu lực cho tới khi Trưởng nhóm Rủi ro khác phê duyệt."
          label="Vì sao cần gỡ?"
          confirm="Mở hồ sơ và gửi đề xuất"
          onClose={() => setWithdrawing(null)}
          onConfirm={async (why, idemKey) => {
            let createdCaseId: string | null = null
            const res = await act(async () => {
              const c = await createCase(
                session.staff_jwt,
                {
                  alert_ids: withdrawing.alert_id ? [withdrawing.alert_id] : [],
                  summary: `Đề xuất gỡ cảnh báo chéo: ${why}`,
                },
                `${idemKey}-case`,
              )
              createdCaseId = c.case_id
              await createCaseAction(
                session.staff_jwt,
                c.case_id,
                {
                  type: 'propose_cross_alert_withdrawal',
                  payload: { cross_alert_id: withdrawing.cross_alert_id },
                },
                `${idemKey}-act`,
              )
              await Promise.all([refreshCases(), refreshCrossAlerts()])
            }, 'Đã gửi đề xuất gỡ cảnh báo chéo')
            if (res.ok && createdCaseId) go({ page: 'cases', id: createdCaseId })
            return res.ok
          }}
        />
      )}
    </div>
  )
}
