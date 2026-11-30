import { useCallback, useEffect, useRef, useState } from 'react'
import {
  assignAlert,
  ConsoleApiError,
  createCrossAlert,
  dismissAlert,
  getAlert,
  newIdempotencyKey,
} from '../api/client'
import { useConsoleData } from '../api/store'
import { ENFORCED_INDICATOR_KINDS, type Alert, type AlertDetail, type AlertStatus, type Indicator } from '../api/types'
import { cn } from '../lib/cn'
import { when } from '../lib/format'
import { ALERT_STATUS, alertTitle, INDICATOR, reasonLabel, SOURCE } from '../lib/labels'
import { Button, Card, Dialog, Empty, LoadError, PageHead, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import { useSession } from '../Shell'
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

type AlertDialog = 'cross_alert' | 'kill_indicator' | 'dismiss' | null

function AlertDetailPane({ summary }: { summary: Alert }) {
  const { crossAlerts, killSwitches, refreshAlerts, refreshCrossAlerts } = useConsoleData()
  const session = useSession()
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
  const killed =
    alert.indicator_ids.length > 0 &&
    alert.indicator_ids.every((iid) =>
      ksList.some((k) => k.status === 'engaged' && k.scope === 'indicator' && k.target_id === iid),
    )
  const crossOf = (crossAlerts.data ?? []).find(
    (x) => x.status === 'published' && x.indicator_ids.some((iid) => alert.indicator_ids.includes(iid)),
  )

  const enforceableIndicators = (detail?.indicators ?? []).filter((ind) => ENFORCED_INDICATOR_KINDS.has(ind.kind))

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
            {alert.source === 'rail' && !killed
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
            {!killed && (
              <Button
                variant={alert.source === 'rail' ? 'danger' : 'outline'}
                disabled={!detail || enforceableIndicators.length === 0}
                title={detail && enforceableIndicators.length === 0 ? 'Loại dấu hiệu này chưa được Payment Gate hỗ trợ ngắt khẩn cấp' : undefined}
                onClick={() => setDialog('kill_indicator')}
              >
                Ngắt khẩn cấp
              </Button>
            )}
            <Button variant="ghost" onClick={() => setDialog('dismiss')}>Bỏ qua</Button>
          </div>
        </div>
      )}

      {killed && !closed && (
        <p className="mt-3 text-[13.5px] text-red">
          Dấu hiệu này đang bị ngắt khẩn cấp: Payment Gate đã chặn mọi khoản chi tới nó.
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
            <Table head={['Loại', 'Giá trị (đã băm)', 'Số lần bị báo']}>
              {detail.indicators.map((ind) => (
                <tr key={ind.indicator_id}>
                  <Td>{INDICATOR[ind.kind]}</Td>
                  <Td className="max-w-[320px] break-all font-mono text-[12.5px] text-muted">{ind.value_hash}</Td>
                  <Td className="tabular-nums">{ind.flags_count}</Td>
                </tr>
              ))}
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
      {dialog === 'kill_indicator' && detail && (
        <PickIndicatorKill indicators={enforceableIndicators} onClose={() => setDialog(null)} />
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
            {INDICATOR[ind.kind]} · <span className="truncate font-mono text-[12.5px]">{ind.value_hash}</span>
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
            <span className="truncate font-mono text-[12.5px] text-muted">{ind.value_hash}</span>
          </label>
        ))}
      </fieldset>
    </ReasonDialog>
  )
}

export function CrossAlerts() {
  const { crossAlerts, refreshCrossAlerts } = useConsoleData()
  const list = crossAlerts.data ?? []

  return (
    <div>
      <PageHead
        title="Cảnh báo chéo"
        sub="Một người (Chuyên viên/Trưởng nhóm Rủi ro) phát được ngay từ màn Cảnh báo. Hóa đơn chưa chi khớp dấu hiệu ở cửa hàng khác sẽ chuyển vàng và yêu cầu gọi xác minh."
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
          <Table head={['Lý do', 'Dấu hiệu', 'Ghi chú', 'Hóa đơn bị kéo về vàng', 'Phát bởi', 'Trạng thái']}>
            {list.map((x) => (
              <tr key={x.cross_alert_id}>
                <Td className="font-medium">{x.reason_codes.map(reasonLabel).join(', ') || '—'}</Td>
                <Td className="text-muted">
                  {(x.indicators ?? []).length
                    ? x.indicators!.map((ind) => `${INDICATOR[ind.kind]} (${ind.value_hash.slice(0, 8)}…)`).join(', ')
                    : `${x.indicator_ids.length} dấu hiệu`}
                </Td>
                <Td className="max-w-[260px] text-muted">{x.note || '—'}</Td>
                <Td className="tabular-nums">{x.affected_invoice_count}</Td>
                <Td className="whitespace-nowrap text-muted">
                  {x.published_by_name ?? 'Nhân viên rủi ro'} · {when(x.published_at)}
                </Td>
                <Td className={x.status === 'withdrawn' ? 'text-muted' : 'font-medium text-momo'}>
                  {x.status === 'withdrawn' ? 'Đã gỡ' : 'Hiệu lực'}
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
    </div>
  )
}
