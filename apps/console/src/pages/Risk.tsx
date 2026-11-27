import { useState } from 'react'
import { cn } from '../lib/cn'
import { when } from '../lib/format'
import { NEXT_STEP, nextStep, type NextStep } from '../lib/guide'
import { ALERT_STATUS, alertTitle, INDICATOR, reasonLabel, SOURCE } from '../lib/labels'
import { Button, Card, Dialog, Empty, PageHead, Pill, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import {
  activeKillSwitch, addCaseAction, approveCaseAction, assignAlert, can, closeCase, dismissAlert, openCase, publishCrossAlert, rejectCaseAction, staffName,
} from '../sandbox/core'
import type { Alert, AlertStatus, CaseAction } from '../sandbox/model'
import { useConsole } from '../sandbox/view'
import { useNav, useStaff } from '../Shell'
import { EngageDialog } from './KillSwitches'

// ---------- alerts: a short queue on the left, one alert explained on the right ----------
const FILTERS: { id: string; label: string; match: (s: AlertStatus) => boolean }[] = [
  { id: 'todo', label: 'Cần xử lý', match: (s) => s === 'open' || s === 'assigned' },
  { id: 'escalated', label: 'Đã chuyển xử lý', match: (s) => s === 'escalated' },
  { id: 'dismissed', label: 'Đã bỏ qua', match: (s) => s === 'dismissed' },
]

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; n?: number }[]; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="mb-3 flex gap-4 border-b border-line text-[13.5px]">
      {items.map((f) => (
        <button key={f.id} role="tab" aria-selected={value === f.id} onClick={() => onChange(f.id)} className={cn('-mb-px border-b-2 pb-2', value === f.id ? 'border-momo font-medium text-ink' : 'border-transparent text-muted hover:text-ink')}>
          {f.label}{f.n !== undefined && <span className="ml-1 text-muted">{f.n}</span>}
        </button>
      ))}
    </div>
  )
}

export function Alerts({ id }: { id?: string }) {
  const s = useConsole()
  const [filter, setFilter] = useState(id ? (FILTERS.find((f) => f.match(s.alerts.find((a) => a.alert_id === id)?.status ?? 'open'))?.id ?? 'todo') : 'todo')
  const list = s.alerts.filter((a) => FILTERS.find((f) => f.id === filter)!.match(a.status))
  const [picked, setPicked] = useState<string | undefined>(id)
  const current = list.find((a) => a.alert_id === picked) ?? list[0]
  return (
    <div>
      <PageHead title="Cảnh báo" sub="Dấu hiệu gian lận từ bot, kênh thanh toán và SIMO trên toàn mạng. Cửa hàng chỉ hiện bằng mã ẩn danh." />
      <Tabs label="Lọc cảnh báo" value={filter} onChange={(v) => { setFilter(v); setPicked(undefined) }} items={FILTERS.map((f) => ({ id: f.id, label: f.label, n: s.alerts.filter((a) => f.match(a.status)).length }))} />
      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <Card className="divide-y divide-line self-start">
          {list.map((a) => (
            <button key={a.alert_id} onClick={() => setPicked(a.alert_id)} aria-current={current?.alert_id === a.alert_id} className={cn('block w-full px-3 py-2.5 text-left', current?.alert_id === a.alert_id ? 'bg-soft' : 'hover:bg-hover')}>
              <span className="flex items-center gap-2 text-[12.5px] text-muted">
                <span className={cn('font-medium', `text-${ALERT_STATUS[a.status].tone === 'muted' ? 'muted' : ALERT_STATUS[a.status].tone}`)}>{ALERT_STATUS[a.status].label}</span>
                <span className="ml-auto">{when(a.created_at)}</span>
              </span>
              <span className="mt-0.5 block text-[13.5px] font-medium">{alertTitle(a)}</span>
              <span className="block text-[12.5px] text-muted">{SOURCE[a.source]} · {a.source_tenant_count} cửa hàng{a.assignee ? ` · ${staffName(a.assignee)}` : ''}</span>
            </button>
          ))}
          {!list.length && <Empty title="Hết việc ở đây" />}
        </Card>
        {current ? <AlertDetail key={current.alert_id} alert={current} /> : <span />}
      </div>
    </div>
  )
}

type AlertDialog = NextStep | 'dismiss' | null

function AlertDetail({ alert }: { alert: Alert }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const go = useNav()
  const [dialog, setDialog] = useState<AlertDialog>(null)
  const killed = alert.indicator_ids.every((i) => activeKillSwitch('indicator', i))
  const step = nextStep(alert, killed)
  const closed = alert.status === 'dismissed' || alert.status === 'escalated'
  const occurrences = s.occurrences[alert.alert_id] ?? []
  const caseOf = s.cases.find((c) => c.alert_ids.includes(alert.alert_id))
  const crossOf = s.cross_alerts.find((x) => x.status === 'published' && x.indicator_ids.some((i) => alert.indicator_ids.includes(i)))
  const open = (d: AlertDialog) => (d === 'review' ? act(() => assignAlert(me, alert.alert_id, me.staff_id), 'Bạn đang xử lý cảnh báo này') : setDialog(d))
  const others = (['review', 'cross_alert', 'case_hard_block', 'kill_indicator'] as NextStep[]).filter((x) => x !== step && !(x === 'review' && alert.assignee === me.staff_id) && !(x === 'kill_indicator' && killed))
  const shortLabel = (x: NextStep) => (x === 'review' ? 'Nhận xử lý' : x === 'case_hard_block' ? 'Mở case' : x === 'kill_indicator' ? 'Ngắt khẩn cấp' : 'Cảnh báo chéo')

  return (
    <Card className="p-4">
      <p className="text-[12.5px] text-muted"><span className="font-mono">{alert.alert_id}</span> · {ALERT_STATUS[alert.status].label} · người xử lý: {staffName(alert.assignee)}</p>
      <h2 className="mt-1 text-[17px] font-semibold">{alertTitle(alert)}</h2>
      <p className="text-[13.5px] text-muted">{SOURCE[alert.source]} · thấy ở {alert.source_tenant_count} cửa hàng</p>

      {!closed && (
        <div className="mt-4 rounded-md border border-line p-3">
          <p className="text-[13.5px]"><span className="font-semibold">Nên làm:</span> {NEXT_STEP[step].title}. <span className="text-muted">{NEXT_STEP[step].why}</span></p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant={step === 'kill_indicator' ? 'danger' : 'primary'} onClick={() => open(step)}>{NEXT_STEP[step].title}</Button>
            {others.map((x) => <Button key={x} onClick={() => open(x)}>{shortLabel(x)}</Button>)}
            <Button variant="ghost" onClick={() => setDialog('dismiss')}>Bỏ qua</Button>
          </div>
        </div>
      )}
      {killed && !closed && <p className="mt-3 text-[13.5px] text-red">Dấu hiệu này đang bị ngắt khẩn cấp: Gate đã chặn mọi khoản chi tới nó. Việc còn lại là xác minh rồi bỏ qua hoặc mở case.</p>}
      {crossOf && <p className="mt-3 text-[13.5px]">Đã phát cảnh báo chéo <span className="font-mono">{crossOf.cross_alert_id}</span> ({staffName(crossOf.published_by)}, {when(crossOf.published_at)}): {crossOf.affected_invoice_count} hóa đơn bị kéo về vàng.</p>}
      {caseOf && <p className="mt-3 text-[13.5px]">Thuộc <button className="font-medium text-momo hover:underline" onClick={() => go({ page: 'cases', id: caseOf.case_id })}>{caseOf.case_id}</button>.</p>}

      <Section title="Dấu hiệu">
        <Table head={['Loại', 'Giá trị (đã băm)', 'Số lần bị báo', '']}>
          {alert.indicator_ids.map((id) => {
            const ind = s.indicators.find((x) => x.indicator_id === id)!
            return (
              <tr key={id}>
                <Td>{INDICATOR[ind.kind]}</Td>
                <Td className="font-mono text-[12.5px] text-muted">{ind.value_hash}</Td>
                <Td>{ind.flags_count}</Td>
                <Td>{s.official_list[id] && <Pill tone="red">DS chính thức {s.official_list[id]}</Pill>}</Td>
              </tr>
            )
          })}
        </Table>
      </Section>

      <Section title="Đã thấy ở">
        <Table head={['Cửa hàng (ẩn danh)', 'Lúc', 'Lý do']}>
          {occurrences.map((o, i) => (
            <tr key={i}>
              <Td className="font-mono text-[12.5px]">{o.tenant_ref}</Td>
              <Td className="whitespace-nowrap text-muted">{when(o.at)}</Td>
              <Td>{o.reason_codes.map(reasonLabel).join(', ') || '—'}</Td>
            </tr>
          ))}
        </Table>
      </Section>

      {dialog === 'cross_alert' && <CrossAlertDialog alert={alert} onClose={() => setDialog(null)} />}
      {dialog === 'case_hard_block' && (
        <ReasonDialog title="Mở case" label="Tóm tắt case" confirm="Mở case" effect="Cảnh báo chuyển sang case để ghi chú, đề xuất chặn cứng hoặc gỡ cảnh báo chéo." onClose={() => setDialog(null)}
          onConfirm={(sum) => act(() => go({ page: 'cases', id: openCase(me, [alert.alert_id], sum).case_id }), 'Đã mở case')} />
      )}
      {dialog === 'dismiss' && (
        <ReasonDialog title="Bỏ qua cảnh báo" label="Vì sao bỏ qua?" confirm="Bỏ qua" onClose={() => setDialog(null)} onConfirm={(n) => act(() => dismissAlert(me, alert.alert_id, n), 'Đã bỏ qua cảnh báo')} />
      )}
      {dialog === 'kill_indicator' && <PickIndicatorKill alert={alert} onClose={() => setDialog(null)} />}
    </Card>
  )
}

function PickIndicatorKill({ alert, onClose }: { alert: Alert; onClose: () => void }) {
  const [id, setId] = useState(alert.indicator_ids.length === 1 ? alert.indicator_ids[0] : null)
  const s = useConsole()
  if (id) return <EngageDialog preset={{ scope: 'indicator', target_id: id }} onClose={onClose} />
  return (
    <Dialog title="Ngắt dấu hiệu nào?" onClose={onClose}>
      <div className="mt-3 space-y-2">
        {alert.indicator_ids.map((x) => {
          const ind = s.indicators.find((i) => i.indicator_id === x)!
          return <Button key={x} className="w-full justify-start" onClick={() => setId(x)}>{INDICATOR[ind.kind]} · <span className="font-mono text-[12.5px]">{ind.value_hash}</span></Button>
        })}
      </div>
    </Dialog>
  )
}

function CrossAlertDialog({ alert, onClose }: { alert: Alert; onClose: () => void }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const [picked, setPicked] = useState<string[]>(alert.indicator_ids)
  return (
    <ReasonDialog
      title="Phát cảnh báo chéo"
      effect="Hóa đơn chưa chi ở mọi cửa hàng khác khớp dấu hiệu sẽ chuyển vàng, bắt buộc gọi xác minh trước khi trả. Không chặn tiền. Gỡ cần hai người."
      label="Ghi chú cho đồng nghiệp"
      confirm="Phát cảnh báo"
      ready={picked.length > 0}
      onClose={onClose}
      onConfirm={(note) => act(() => publishCrossAlert(me, alert.alert_id, picked, alert.reason_codes, note), 'Đã phát cảnh báo chéo')}
    >
      <fieldset className="mt-4">
        <legend className="text-[13px] font-medium">Dấu hiệu đưa vào cảnh báo</legend>
        {alert.indicator_ids.map((id) => {
          const ind = s.indicators.find((x) => x.indicator_id === id)!
          return (
            <label key={id} className="mt-1.5 flex items-center gap-2 text-[13.5px]">
              <input type="checkbox" checked={picked.includes(id)} onChange={(e) => setPicked((p) => (e.target.checked ? [...p, id] : p.filter((x) => x !== id)))} className="accent-momo" />
              {INDICATOR[ind.kind]} <span className="font-mono text-[12.5px] text-muted">{ind.value_hash}</span>
            </label>
          )
        })}
      </fieldset>
    </ReasonDialog>
  )
}

// ---------- cases ----------
export function Cases({ id }: { id?: string }) {
  const s = useConsole()
  const [picked, setPicked] = useState(id ?? s.cases.find((c) => c.status === 'open')?.case_id)
  return (
    <div>
      <PageHead title="Case" sub="Gom cảnh báo, ghi chú, và các đề xuất cần người thứ hai duyệt (chặn cứng, gỡ cảnh báo chéo)." />
      <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
        <Card className="divide-y divide-line self-start">
          {s.cases.map((c) => {
            const waiting = s.case_actions.filter((a) => a.case_id === c.case_id && a.status === 'proposed').length
            return (
              <button key={c.case_id} onClick={() => setPicked(c.case_id)} className={cn('block w-full px-3 py-2.5 text-left', picked === c.case_id ? 'bg-soft' : 'hover:bg-hover')}>
                <span className="flex gap-2 text-[12.5px] text-muted">
                  <span className="font-mono">{c.case_id}</span>
                  <span>{c.status === 'open' ? 'Đang mở' : 'Đã đóng'}</span>
                  {waiting > 0 && <span className="ml-auto font-medium text-amber">{waiting} chờ duyệt</span>}
                </span>
                <span className="mt-0.5 line-clamp-2 block text-[13.5px]">{c.summary}</span>
              </button>
            )
          })}
          {!s.cases.length && <Empty title="Chưa có case" hint="Mở case từ một cảnh báo." />}
        </Card>
        {picked && s.cases.some((c) => c.case_id === picked) ? <CaseDetail key={picked} caseId={picked} /> : <span />}
      </div>
    </div>
  )
}

function CaseDetail({ caseId }: { caseId: string }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const go = useNav()
  const c = s.cases.find((x) => x.case_id === caseId)!
  const actions = s.case_actions.filter((a) => a.case_id === caseId)
  const [dialog, setDialog] = useState<'note' | 'block' | 'close' | null>(null)
  const indicators = [...new Set(c.alert_ids.flatMap((id) => s.alerts.find((a) => a.alert_id === id)?.indicator_ids ?? []))]
  const onList = indicators.filter((i) => s.official_list[i])
  const open = c.status === 'open'
  return (
    <Card className="p-4">
      <p className="text-[12.5px] text-muted"><span className="font-mono">{c.case_id}</span> · {open ? 'Đang mở' : 'Đã đóng'} · {staffName(c.created_by)} mở {when(c.created_at)}</p>
      <h2 className="mt-1 text-[17px] font-semibold">{c.summary}</h2>
      {c.alert_ids.length > 0 && (
        <p className="mt-1 text-[13px] text-muted">Cảnh báo: {c.alert_ids.map((id, i) => <span key={id}>{i > 0 && ', '}<button className="font-mono text-momo hover:underline" onClick={() => go({ page: 'alerts', id })}>{id}</button></span>)}</p>
      )}
      {open && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={() => setDialog('note')}>Ghi chú</Button>
          <Button onClick={() => setDialog('block')} disabled={!onList.length}>Đề xuất chặn cứng</Button>
          <Button variant="ghost" className="ml-auto" onClick={() => setDialog('close')}>Đóng case</Button>
        </div>
      )}
      {open && !onList.length && <p className="mt-2 text-[12.5px] text-muted">Không dấu hiệu nào nằm trong danh sách chính thức, nên không chặn cứng được; dùng cảnh báo chéo hoặc ngắt khẩn cấp.</p>}

      <Section title="Diễn biến">
        <Table head={['Lúc', 'Người', 'Nội dung', 'Trạng thái', '']}>
          {actions.map((a) => <ActionRow key={a.action_id} a={a} />)}
        </Table>
      </Section>

      {dialog === 'note' && <ReasonDialog title="Ghi chú" label="Nội dung" confirm="Lưu" onClose={() => setDialog(null)} onConfirm={(t) => act(() => addCaseAction(me, caseId, 'note', { text: t }), 'Đã ghi chú')} />}
      {dialog === 'block' && (
        <ReasonDialog title="Đề xuất chặn cứng" label="Ghi chú cho người duyệt" confirm="Gửi đề xuất" onClose={() => setDialog(null)}
          effect={<>Chặn cứng {onList.length} dấu hiệu theo {s.official_list[onList[0]]}. Gate từ chối mọi khoản chi khớp. Chỉ áp dụng sau khi một trưởng nhóm khác duyệt.</>}
          onConfirm={(t) => act(() => { addCaseAction(me, caseId, 'propose_hard_block', { indicator_ids: onList, list_ref: s.official_list[onList[0]] }); addCaseAction(me, caseId, 'note', { text: t }) }, 'Đã gửi đề xuất chặn cứng')} />
      )}
      {dialog === 'close' && <ReasonDialog title="Đóng case" label="Kết luận" confirm="Đóng case" onClose={() => setDialog(null)} onConfirm={(t) => act(() => closeCase(me, caseId, t), 'Đã đóng case')} />}
    </Card>
  )
}

const ACTION_STATUS = { proposed: 'Chờ duyệt', approved: 'Đã duyệt', applied: 'Đã áp dụng', rejected: 'Bị từ chối' } as const

function ActionRow({ a }: { a: CaseAction }) {
  const me = useStaff()
  const act = useAct()
  const [rejecting, setRejecting] = useState(false)
  const canCheck = a.status === 'proposed' && can(me, ['risk_lead']) && a.maker !== me.staff_id
  const text = a.type === 'note' ? (a.payload as { text: string }).text
    : a.type === 'propose_hard_block' ? `Đề xuất chặn cứng theo ${(a.payload as { list_ref: string }).list_ref}`
    : `Đề xuất gỡ cảnh báo chéo ${(a.payload as { cross_alert_id: string }).cross_alert_id}`
  return (
    <tr className={cn(canCheck && 'bg-violet-soft/60')}>
      <Td className="whitespace-nowrap text-muted">{when(a.created_at)}</Td>
      <Td className="whitespace-nowrap">{staffName(a.maker)}</Td>
      <Td className={cn(a.type !== 'note' && 'font-medium')}>
        {text}
        {a.checker && <span className="block text-[12.5px] font-normal text-muted">{staffName(a.checker)} {a.status === 'rejected' ? 'từ chối' : 'duyệt'} {a.decided_at && when(a.decided_at)}</span>}
        {a.status === 'proposed' && !canCheck && <span className="block text-[12.5px] font-normal text-muted">{a.maker === me.staff_id ? 'Chờ một trưởng nhóm khác duyệt' : 'Chờ trưởng nhóm rủi ro duyệt'}</span>}
      </Td>
      <Td className={cn('whitespace-nowrap', a.status === 'proposed' ? 'text-amber' : 'text-muted')}>{a.type === 'note' ? '' : ACTION_STATUS[a.status]}</Td>
      <Td className="text-right whitespace-nowrap">
        {canCheck && (
          <span className="inline-flex gap-1.5">
            <Button variant="ghost" onClick={() => setRejecting(true)}>Từ chối</Button>
            <Button variant="primary" onClick={() => act(() => approveCaseAction(me, a.action_id), 'Đã duyệt và áp dụng')}>Duyệt</Button>
          </span>
        )}
        {rejecting && <ReasonDialog title="Từ chối đề xuất" label="Vì sao?" confirm="Từ chối" onClose={() => setRejecting(false)} onConfirm={(n) => act(() => rejectCaseAction(me, a.action_id, n), 'Đã từ chối đề xuất')} />}
      </Td>
    </tr>
  )
}

// ---------- cross-alerts ----------
export function CrossAlerts() {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const go = useNav()
  const [withdrawing, setWithdrawing] = useState<string | null>(null)
  const pendingWithdrawal = (id: string) => s.case_actions.some((a) => a.type === 'propose_cross_alert_withdrawal' && a.status === 'proposed' && (a.payload as { cross_alert_id: string }).cross_alert_id === id)
  return (
    <div>
      <PageHead title="Cảnh báo chéo" sub="Một người phát được ngay. Gỡ (nới lỏng) đi qua case và cần trưởng nhóm thứ hai duyệt." />
      <Table head={['Mã', 'Lý do', 'Dấu hiệu', 'Hóa đơn bị kéo về vàng', 'Phát bởi', 'Trạng thái', '']}>
        {s.cross_alerts.map((x) => (
          <tr key={x.cross_alert_id}>
            <Td className="font-mono text-[12.5px]">{x.cross_alert_id}</Td>
            <Td>{x.reason_codes.map(reasonLabel).join(', ') || '—'}</Td>
            <Td className="text-muted">{x.indicator_ids.map((id) => { const i = s.indicators.find((y) => y.indicator_id === id); return i ? INDICATOR[i.kind] : id }).join(', ')}</Td>
            <Td className="tabular-nums">{x.affected_invoice_count}</Td>
            <Td className="whitespace-nowrap text-muted">{staffName(x.published_by)} · {when(x.published_at)}</Td>
            <Td className={x.status === 'withdrawn' ? 'text-muted' : pendingWithdrawal(x.cross_alert_id) ? 'text-amber' : 'text-momo'}>{x.status === 'withdrawn' ? 'Đã gỡ' : pendingWithdrawal(x.cross_alert_id) ? 'Chờ duyệt gỡ' : 'Hiệu lực'}</Td>
            <Td className="text-right">{x.status === 'published' && !pendingWithdrawal(x.cross_alert_id) && <Button onClick={() => setWithdrawing(x.cross_alert_id)}>Đề xuất gỡ</Button>}</Td>
          </tr>
        ))}
      </Table>
      {!s.cross_alerts.length && <Empty title="Chưa có cảnh báo chéo" />}
      {withdrawing && (
        <ReasonDialog title="Đề xuất gỡ cảnh báo chéo" label="Vì sao gỡ?" confirm="Mở case và gửi đề xuất" onClose={() => setWithdrawing(null)}
          effect="Mở một case mới với đề xuất gỡ. Cảnh báo vẫn hiệu lực cho tới khi một trưởng nhóm khác duyệt."
          onConfirm={(why) => act(() => {
            const x = s.cross_alerts.find((c) => c.cross_alert_id === withdrawing)!
            const alerts = s.alerts.filter((a) => a.indicator_ids.some((i) => x.indicator_ids.includes(i))).map((a) => a.alert_id)
            const c = openCase(me, alerts, `Gỡ cảnh báo chéo ${withdrawing}: ${why}`)
            addCaseAction(me, c.case_id, 'propose_cross_alert_withdrawal', { cross_alert_id: withdrawing })
            go({ page: 'cases', id: c.case_id })
          }, 'Đã gửi đề xuất gỡ')} />
      )}
    </div>
  )
}
