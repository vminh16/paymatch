import { useEffect, useRef, useState } from 'react'
import {
  approveReleaseRequest,
  ConsoleApiError,
  createReleaseRequest,
  engageKillSwitch,
  listKillSwitchTargets,
  newIdempotencyKey,
  rejectReleaseRequest,
} from '../api/client'
import { useConsoleData } from '../api/store'
import { hasRole, type KillSwitch, type KillSwitchScope, type KillSwitchTargetsResponse } from '../api/types'
import { cn } from '../lib/cn'
import { when } from '../lib/format'
import { botLabel, SCOPE, toolLabel } from '../lib/labels'
import { Button, Card, Dialog, LoadError, PageHead, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import { useSession, useStaff } from '../Shell'

export function ksTargetLabel(k: Pick<KillSwitch, 'scope' | 'target_id' | 'target_label'>): string {
  if (k.scope === 'tool' && k.target_id) return toolLabel(k.target_id)
  if (k.scope === 'bot' && k.target_id) return botLabel(k.target_id)
  if (k.target_label) return k.target_label
  if (k.scope === 'auto_pay_global' || !k.target_id) return 'toàn mạng'
  return k.target_id
}

export function KillSwitches() {
  const { killSwitches, refreshKillSwitches } = useConsoleData()
  const me = useStaff()
  const [engaging, setEngaging] = useState(false)
  const risk = hasRole(me, ['risk_analyst', 'risk_lead'])

  const list = killSwitches.data ?? []
  const engaged = list.filter((k) => k.status === 'engaged')
  const released = list.filter((k) => k.status === 'released')

  return (
    <div>
      <PageHead
        title="Ngắt khẩn cấp"
        sub="Bật: một người (Chuyên viên/Trưởng nhóm Rủi ro), có hiệu lực ngay ở cổng thanh toán. Gỡ: một người đề xuất, một Trưởng nhóm Rủi ro khác duyệt."
        right={risk && <Button variant="danger" onClick={() => setEngaging(true)}>Bật ngắt khẩn cấp</Button>}
      />

      {killSwitches.error && (
        <div className="mb-4">
          <LoadError message={killSwitches.error} onRetry={() => void refreshKillSwitches()} />
        </div>
      )}

      {killSwitches.loading && killSwitches.data === null ? (
        <Card className="px-4 py-6 text-[13.5px] text-muted">Đang tải danh sách ngắt khẩn cấp…</Card>
      ) : killSwitches.data !== null ? (
        <>
          <Section title={`Đang bật (${engaged.length})`}>
            {engaged.length ? (
              <Table head={['Phạm vi', 'Đối tượng', 'Lý do', 'Bật bởi', 'Đề xuất gỡ', '']}>
                {engaged.map((k) => <EngagedRow key={k.kill_switch_id} k={k} />)}
              </Table>
            ) : (
              <Card className="px-4 py-3 text-[13.5px] text-muted">
                Không có ngắt nào đang bật. Mọi khoản chi đi theo luật bình thường của cổng thanh toán.
              </Card>
            )}
          </Section>

          <Section title={`Đã gỡ (${released.length})`}>
            {released.length ? (
              <Table head={['Phạm vi', 'Đối tượng', 'Lý do', 'Bật lúc', 'Gỡ lúc']}>
                {released.map((k) => (
                  <tr key={k.kill_switch_id} className="text-muted">
                    <Td>{SCOPE[k.scope].label}</Td>
                    <Td className="text-ink">{ksTargetLabel(k)}</Td>
                    <Td>{k.reason}</Td>
                    <Td className="whitespace-nowrap">{when(k.engaged_at)}</Td>
                    <Td className="whitespace-nowrap">{k.released_at ? when(k.released_at) : '—'}</Td>
                  </tr>
                ))}
              </Table>
            ) : (
              <Card className="px-4 py-3 text-[13.5px] text-muted">Chưa có ngắt khẩn cấp nào đã gỡ.</Card>
            )}
          </Section>
        </>
      ) : null}

      {engaging && <EngageDialog onClose={() => setEngaging(false)} />}
    </div>
  )
}

function EngagedRow({ k }: { k: KillSwitch }) {
  const { refreshKillSwitches } = useConsoleData()
  const session = useSession()
  const me = session.staff
  const act = useAct()
  const [dialog, setDialog] = useState<'request' | 'reject' | 'approve' | null>(null)
  const [approving, setApproving] = useState(false)
  const [approveErr, setApproveErr] = useState<string | null>(null)
  const approveIdemRef = useRef<string | null>(null)

  const req = (k.release_requests ?? []).find((r) => r.status === 'proposed')
  const risk = hasRole(me, ['risk_analyst', 'risk_lead'])
  const canCheck = !!req && hasRole(me, ['risk_lead']) && req.maker !== me.staff_id

  const handleApprove = async () => {
    if (!req || approving) return
    if (!approveIdemRef.current) approveIdemRef.current = newIdempotencyKey()
    setApproving(true)
    setApproveErr(null)
    try {
      await approveReleaseRequest(session.staff_jwt, req.request_id, approveIdemRef.current)
      approveIdemRef.current = null
      await refreshKillSwitches()
      await act(() => undefined, 'Đã gỡ ngắt khẩn cấp')
      setDialog(null)
    } catch (err) {
      setApproveErr(err instanceof ConsoleApiError ? err.message : 'Không duyệt gỡ được lúc này, vui lòng thử lại.')
    } finally {
      setApproving(false)
    }
  }

  return (
    <tr className={cn(canCheck && 'bg-violet-soft/60')}>
      <Td className="font-medium text-red">{SCOPE[k.scope].label}</Td>
      <Td className="font-medium">
        {ksTargetLabel(k)}
        <span className="block text-[12px] font-normal text-muted">{SCOPE[k.scope].effect}</span>
      </Td>
      <Td>{k.reason}</Td>
      <Td className="whitespace-nowrap text-muted">
        {k.engaged_by_name ?? 'Nhân viên rủi ro'}
        <span className="block text-[12px]">{when(k.engaged_at)}</span>
      </Td>
      <Td className="text-[13px]">
        {req ? (
          <>
            <span className="block">{req.maker_name ?? 'Nhân viên rủi ro'} đề xuất: “{req.reason}”</span>
            {!canCheck && (
              <span className="block text-muted">
                {req.maker === me.staff_id ? 'Chờ một trưởng nhóm khác duyệt' : 'Chờ trưởng nhóm rủi ro duyệt'}
              </span>
            )}
          </>
        ) : (
          <span className="text-muted">Chưa có đề xuất</span>
        )}
      </Td>
      <Td className="text-right whitespace-nowrap">
        {canCheck && (
          <span className="inline-flex gap-1.5">
            <Button variant="ghost" onClick={() => setDialog('reject')}>Từ chối</Button>
            <Button
              variant="primary"
              onClick={() => {
                approveIdemRef.current = null
                setApproveErr(null)
                setDialog('approve')
              }}
            >
              Duyệt gỡ
            </Button>
          </span>
        )}
        {risk && !req && <Button onClick={() => setDialog('request')}>Đề xuất gỡ</Button>}

        {dialog === 'request' && (
          <ReasonDialog
            title="Đề xuất gỡ ngắt khẩn cấp"
            effect="Ngắt vẫn bật cho tới khi một Trưởng nhóm Rủi ro khác duyệt."
            confirm="Gửi đề xuất"
            onClose={() => setDialog(null)}
            onConfirm={async (reason, idemKey) => {
              const res = await act(async () => {
                await createReleaseRequest(session.staff_jwt, k.kill_switch_id, reason, idemKey)
                await refreshKillSwitches()
              }, 'Đã gửi đề xuất gỡ')
              return res.ok
            }}
          />
        )}

        {dialog === 'approve' && req && (
          <Dialog title="Duyệt gỡ ngắt khẩn cấp" onClose={() => setDialog(null)}>
            <div className="mt-3 border-l-2 border-red py-0.5 pl-3 text-[13.5px] text-red">
              Gỡ xong, {SCOPE[k.scope].label.toLowerCase()}{k.scope === 'auto_pay_global' ? '' : ` ${ksTargetLabel(k)}`} hoạt động lại ngay ở cổng thanh toán.
            </div>
            <p className="mt-3 text-[13.5px]">{req.maker_name ?? 'Nhân viên rủi ro'} đề xuất: “{req.reason}”</p>
            {approveErr && <p role="alert" className="mt-2 text-[13px] text-red">{approveErr}</p>}
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setDialog(null)}>Hủy</Button>
              <Button variant="primary" disabled={approving} onClick={() => void handleApprove()}>
                {approving ? 'Đang duyệt…' : 'Xác nhận gỡ'}
              </Button>
            </div>
          </Dialog>
        )}

        {dialog === 'reject' && req && (
          <ReasonDialog
            title="Từ chối gỡ"
            label="Vì sao giữ ngắt?"
            confirm="Từ chối"
            onClose={() => setDialog(null)}
            onConfirm={async (note, idemKey) => {
              const res = await act(async () => {
                await rejectReleaseRequest(session.staff_jwt, req.request_id, note, idemKey)
                await refreshKillSwitches()
              }, 'Đã từ chối, ngắt vẫn bật')
              return res.ok
            }}
          />
        )}
      </Td>
    </tr>
  )
}

const SCOPES: KillSwitchScope[] = ['auto_pay_global', 'indicator', 'tenant', 'bot', 'tool']

export function EngageDialog({
  onClose,
  preset,
}: {
  onClose: () => void
  preset?: { scope: KillSwitchScope; target_id?: string; target_label?: string }
}) {
  const { refreshKillSwitches } = useConsoleData()
  const session = useSession()
  const act = useAct()
  const [scope, setScope] = useState<KillSwitchScope>(preset?.scope ?? 'auto_pay_global')
  const [target, setTarget] = useState(preset?.target_id ?? '')
  const [targets, setTargets] = useState<KillSwitchTargetsResponse | null>(null)
  const [targetsLoading, setTargetsLoading] = useState(!preset?.target_id)
  const [targetsError, setTargetsError] = useState<string | null>(null)

  const loadTargets = (signal?: AbortSignal) => {
    setTargetsLoading(true)
    setTargetsError(null)
    void listKillSwitchTargets(session.staff_jwt, signal)
      .then((res) => {
        if (!signal?.aborted) {
          setTargets(res)
          setTargetsLoading(false)
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!signal?.aborted) {
          setTargetsError(err instanceof ConsoleApiError ? err.message : 'Không tải được danh sách đối tượng.')
          setTargetsLoading(false)
        }
      })
  }

  useEffect(() => {
    if (preset?.target_id) return
    const controller = new AbortController()
    loadTargets(controller.signal)
    return () => controller.abort()
  }, [session.staff_jwt, preset?.target_id])

  const options =
    scope === 'indicator'
      ? (targets?.indicators ?? [])
      : scope === 'tenant'
        ? (targets?.tenants ?? [])
        : scope === 'bot'
          ? (targets?.bots ?? [])
          : scope === 'tool'
            ? (targets?.tools ?? [])
            : []

  const field = 'mt-1 block h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[14px] outline-none focus:border-ink/40'

  return (
    <ReasonDialog
      title="Bật ngắt khẩn cấp"
      danger
      effect={<>{SCOPE[scope].effect}. Có hiệu lực ngay; muốn gỡ cần Trưởng nhóm Rủi ro khác duyệt.</>}
      confirm="Bật ngay"
      pendingLabel="Đang bật…"
      ready={scope === 'auto_pay_global' || !!target.trim()}
      payloadKey={`${scope}:${target.trim()}`}
      onClose={onClose}
      onConfirm={async (reason, idemKey) => {
        const res = await act(async () => {
          await engageKillSwitch(
            session.staff_jwt,
            {
              scope,
              target_id: scope === 'auto_pay_global' ? null : target.trim(),
              reason,
            },
            idemKey,
          )
          await refreshKillSwitches()
        }, 'Đã bật ngắt khẩn cấp')
        return res.ok
      }}
    >
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="text-[13px] font-medium">
          Phạm vi
          <select
            value={scope}
            disabled={!!preset}
            onChange={(e) => {
              setScope(e.target.value as KillSwitchScope)
              setTarget('')
            }}
            className={field}
          >
            {SCOPES.map((x) => (
              <option key={x} value={x}>{SCOPE[x].label}</option>
            ))}
          </select>
        </label>
        {scope !== 'auto_pay_global' && (
          <label className="text-[13px] font-medium">
            Đối tượng
            {preset?.target_label ? (
              <input value={preset.target_label} disabled className={field} />
            ) : (
              <select
                value={target}
                disabled={!!preset?.target_id || targetsLoading || options.length === 0}
                onChange={(e) => setTarget(e.target.value)}
                className={field}
              >
                <option value="">
                  {targetsLoading ? 'Đang tải…' : options.length ? 'Chọn đối tượng…' : 'Chưa có đối tượng khả dụng'}
                </option>
                {options.map((o) => (
                  <option key={o.target_id} value={o.target_id}>
                    {scope === 'tool'
                      ? toolLabel(o.target_id)
                      : scope === 'bot'
                        ? botLabel(o.target_id)
                        : o.label}
                  </option>
                ))}
              </select>
            )}
          </label>
        )}
      </div>
      {scope !== 'auto_pay_global' && !preset?.target_id && targetsError && (
        <div className="mt-2 flex items-center justify-between gap-2 text-[12.5px] text-red">
          <span>{targetsError}</span>
          <Button type="button" variant="ghost" onClick={() => loadTargets()}>Thử lại</Button>
        </div>
      )}
    </ReasonDialog>
  )
}
