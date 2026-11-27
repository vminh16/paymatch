import { useState } from 'react'
import { cn } from '../lib/cn'
import { when } from '../lib/format'
import { INDICATOR, SCOPE } from '../lib/labels'
import { Button, Card, Dialog, PageHead, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import { approveRelease, can, engageKillSwitch, getState, rejectRelease, requestRelease, staffName } from '../sandbox/core'
import type { KillSwitch, KillSwitchScope } from '../sandbox/model'
import { useConsole } from '../sandbox/view'
import { useStaff } from '../Shell'

// Human name for a kill switch target. Analysts see stores only by anonymous code, like the rest of the risk screens.
export function targetName(scope: KillSwitchScope, id: string | null): string {
  const s = getState()
  if (scope === 'auto_pay_global' || !id) return 'toàn mạng'
  if (scope === 'indicator') {
    const ind = s.indicators.find((x) => x.indicator_id === id)
    return ind ? `${INDICATOR[ind.kind].toLowerCase()} ${ind.value_hash}` : id
  }
  if (scope === 'bot') return s.bots.find((x) => x.bot_id === id)?.name ?? id
  if (scope === 'tenant') return s.tenants.find((x) => x.tenant_id === id)?.name ?? id
  return id
}

export function KillSwitches() {
  const s = useConsole()
  const me = useStaff()
  const [engaging, setEngaging] = useState(false)
  const risk = can(me, ['risk_analyst', 'risk_lead'])
  const engaged = s.kill_switches.filter((k) => k.status === 'engaged')
  const released = s.kill_switches.filter((k) => k.status === 'released')
  return (
    <div>
      <PageHead
        title="Ngắt khẩn cấp"
        sub="Bật: một người, có hiệu lực ngay ở Payment Gate. Gỡ: một người đề xuất, một trưởng nhóm rủi ro khác duyệt."
        right={risk && <Button variant="danger" onClick={() => setEngaging(true)}>Bật ngắt khẩn cấp</Button>}
      />
      <Section title={`Đang bật (${engaged.length})`}>
        {engaged.length ? (
          <Table head={['Phạm vi', 'Đối tượng', 'Lý do', 'Bật bởi', 'Gỡ', '']}>
            {engaged.map((k) => <EngagedRow key={k.kill_switch_id} k={k} />)}
          </Table>
        ) : (
          <Card className="px-4 py-3 text-[13.5px] text-muted">Không có ngắt nào đang bật. Mọi khoản chi đi theo luật bình thường của Payment Gate.</Card>
        )}
      </Section>
      <Section title="Đã gỡ">
        <Table head={['Phạm vi', 'Đối tượng', 'Lý do', 'Bật', 'Gỡ']}>
          {released.map((k) => (
            <tr key={k.kill_switch_id} className="text-muted">
              <Td>{SCOPE[k.scope].label}</Td>
              <Td className="text-ink">{targetName(k.scope, k.target_id)}</Td>
              <Td>{k.reason}</Td>
              <Td className="whitespace-nowrap">{when(k.engaged_at)}</Td>
              <Td className="whitespace-nowrap">{k.released_at && when(k.released_at)}</Td>
            </tr>
          ))}
        </Table>
      </Section>
      {engaging && <EngageDialog onClose={() => setEngaging(false)} />}
    </div>
  )
}

function EngagedRow({ k }: { k: KillSwitch }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const [dialog, setDialog] = useState<'request' | 'reject' | 'approve' | null>(null)
  const req = s.release_requests.find((r) => r.kill_switch_id === k.kill_switch_id && r.status === 'proposed')
  const risk = can(me, ['risk_analyst', 'risk_lead'])
  const canCheck = req && can(me, ['risk_lead']) && req.maker !== me.staff_id
  return (
    <tr className={cn(canCheck && 'bg-violet-soft/60')}>
      <Td className="font-medium text-red">{SCOPE[k.scope].label}</Td>
      <Td className="font-medium">{targetName(k.scope, k.target_id)}<span className="block text-[12px] font-normal text-muted">{SCOPE[k.scope].effect}</span></Td>
      <Td>{k.reason}</Td>
      <Td className="whitespace-nowrap text-muted">{staffName(k.engaged_by)}<span className="block text-[12px]">{when(k.engaged_at)}</span></Td>
      <Td className="text-[13px]">
        {req ? (
          <>
            <span className="block">{staffName(req.maker)} đề xuất: “{req.reason}”</span>
            {!canCheck && <span className="block text-muted">{req.maker === me.staff_id ? 'Chờ một trưởng nhóm khác duyệt' : 'Chờ trưởng nhóm rủi ro duyệt'}</span>}
          </>
        ) : <span className="text-muted">Chưa có đề xuất</span>}
      </Td>
      <Td className="text-right whitespace-nowrap">
        {canCheck && (
          <span className="inline-flex gap-1.5">
            <Button variant="ghost" onClick={() => setDialog('reject')}>Từ chối</Button>
            <Button variant="primary" onClick={() => setDialog('approve')}>Duyệt gỡ</Button>
          </span>
        )}
        {risk && !req && <Button onClick={() => setDialog('request')}>Đề xuất gỡ</Button>}
        {dialog === 'request' && (
          <ReasonDialog title="Đề xuất gỡ ngắt khẩn cấp" effect="Ngắt vẫn bật cho tới khi một trưởng nhóm rủi ro khác duyệt." confirm="Gửi đề xuất" onClose={() => setDialog(null)} onConfirm={(r) => act(() => requestRelease(me, k.kill_switch_id, r), 'Đã gửi đề xuất gỡ')} />
        )}
        {dialog === 'approve' && req && (
          <Dialog title="Duyệt gỡ ngắt khẩn cấp" onClose={() => setDialog(null)}>
            <div className="mt-3 border-l-2 border-red py-0.5 pl-3 text-[13.5px] text-red">Gỡ xong, {SCOPE[k.scope].label.toLowerCase()} {targetName(k.scope, k.target_id)} hoạt động lại ngay ở Payment Gate.</div>
            <p className="mt-3 text-[13.5px]">{staffName(req.maker)} đề xuất: “{req.reason}”</p>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setDialog(null)}>Hủy</Button>
              <Button variant="primary" onClick={() => act(() => approveRelease(me, req.request_id), 'Đã gỡ ngắt khẩn cấp') && setDialog(null)}>Xác nhận gỡ</Button>
            </div>
          </Dialog>
        )}
        {dialog === 'reject' && req && (
          <ReasonDialog title="Từ chối gỡ" label="Vì sao giữ ngắt?" confirm="Từ chối" onClose={() => setDialog(null)} onConfirm={(r) => act(() => rejectRelease(me, req.request_id, r), 'Đã từ chối, ngắt vẫn bật')} />
        )}
      </Td>
    </tr>
  )
}

const SCOPES: KillSwitchScope[] = ['indicator', 'tenant', 'bot', 'tool', 'auto_pay_global']

// From an incident the scope is fixed and the targets are the incident's own bots or tools.
export function EngageDialog({ onClose, preset, incidentId, targets }: { onClose: () => void; preset?: { scope: KillSwitchScope; target_id?: string }; incidentId?: string; targets?: string[] }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const [scope, setScope] = useState<KillSwitchScope>(preset?.scope ?? 'indicator')
  const [target, setTarget] = useState(preset?.target_id ?? '')
  const options: { id: string; label: string }[] =
    scope === 'indicator' ? s.indicators.map((i) => ({ id: i.indicator_id, label: `${INDICATOR[i.kind]} · ${i.value_hash}` }))
    : scope === 'tenant' ? s.tenants.map((t) => ({ id: t.tenant_id, label: t.name }))
    : scope === 'bot' ? s.bots.map((b) => ({ id: b.bot_id, label: b.name }))
    : scope === 'tool' ? s.tools.map((t) => ({ id: t.tool_id, label: `${t.tool_id} · ${t.description}` }))
    : []
  const shown = targets ? options.filter((o) => targets.includes(o.id)) : options
  const field = 'mt-1 block h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[14px] outline-none focus:border-ink/40'
  return (
    <ReasonDialog
      title="Bật ngắt khẩn cấp"
      danger
      effect={<>{SCOPE[scope].effect}. Có hiệu lực ngay; muốn gỡ cần hai người.</>}
      confirm="Bật ngay"
      ready={scope === 'auto_pay_global' || !!target}
      onClose={onClose}
      onConfirm={(r) => act(() => engageKillSwitch(me, scope, scope === 'auto_pay_global' ? null : target, r, incidentId ?? null), 'Đã bật ngắt khẩn cấp')}
    >
      <div className="mt-4 grid grid-cols-2 gap-3">
        <label className="text-[13px] font-medium">
          Phạm vi
          <select value={scope} disabled={!!preset} onChange={(e) => { setScope(e.target.value as KillSwitchScope); setTarget('') }} className={field}>
            {SCOPES.map((x) => <option key={x} value={x}>{SCOPE[x].label}</option>)}
          </select>
        </label>
        {scope !== 'auto_pay_global' && (
          <label className="text-[13px] font-medium">
            Đối tượng
            <select value={target} disabled={!!preset?.target_id} onChange={(e) => setTarget(e.target.value)} className={field}>
              <option value="">Chọn…</option>
              {shown.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          </label>
        )}
      </div>
    </ReasonDialog>
  )
}
