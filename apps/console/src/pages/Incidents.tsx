import { useState, type FormEvent } from 'react'
import { cn } from '../lib/cn'
import { vnd, when } from '../lib/format'
import { ERROR_TO_KIND, stepDone } from '../lib/guide'
import { BOT_ERROR, INCIDENT_KIND, INCIDENT_SEV, INCIDENT_STATUS, PLAYBOOK, SCOPE } from '../lib/labels'
import { BotDot, Button, Card, Dialog, Empty, PageHead, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import {
  addIncidentNote, ALERT_ROLES, can, closeIncident, getState, INCIDENT_ROLES, incidentImpact, openIncident, patchModelConfig, recheckIncident,
  rollbackBot, savePostmortem, setIncidentStatus, staffName,
} from '../sandbox/core'
import type { BotErrorGroup, BotId, Incident, IncidentKind, IncidentSeverity, PlaybookStep, Staff } from '../sandbox/model'
import { useConsole } from '../sandbox/view'
import { useNav, useStaff } from '../Shell'
import { TraceDialog } from './Evidence'
import { EngageDialog } from './KillSwitches'

const SEVS: IncidentSeverity[] = ['sev1', 'sev2', 'sev3']
const RANK: Record<IncidentSeverity, number> = { sev1: 3, sev2: 2, sev3: 1 }
const sevClass = (s: IncidentSeverity) => (s === 'sev1' ? 'font-semibold text-red' : s === 'sev2' ? 'font-semibold text-amber' : 'text-muted')
const botName = (id: BotId) => getState().bots.find((b) => b.bot_id === id)?.name ?? id
const field = 'mt-1 block h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13.5px] outline-none focus:border-ink/40'

export const liveIncidents = (list: Incident[]) => list.filter((x) => x.status !== 'closed').sort((a, b) => RANK[b.severity] - RANK[a.severity])

// ---------- list ----------
export function Incidents({ id }: { id?: string }) {
  const s = useConsole()
  const me = useStaff()
  const go = useNav()
  const [opening, setOpening] = useState(false)
  if (id && s.incidents.some((x) => x.incident_id === id)) return <IncidentDetail id={id} />
  const rows = [...liveIncidents(s.incidents), ...s.incidents.filter((x) => x.status === 'closed')]
  return (
    <div>
      <PageHead title="Sự cố agent" sub="Ngắt khẩn cấp chỉ chặn lỗi lan tiếp. Sự cố gom cả vòng: khoanh vùng, đo ảnh hưởng, khắc phục, kiểm tra lại những gì bot đã quyết trong lúc hỏng, rồi postmortem."
        right={can(me, INCIDENT_ROLES) && <Button variant="danger" onClick={() => setOpening(true)}>Mở sự cố</Button>} />
      <Table head={['Mức', 'Sự cố', 'Loại', 'Trạng thái', 'Chỉ huy', 'Mở lúc', '']}>
        {rows.map((x) => (
          <tr key={x.incident_id} className={cn(x.status === 'closed' && 'text-muted')}>
            <Td className={sevClass(x.severity)}>{INCIDENT_SEV[x.severity].label}</Td>
            <Td><span className="font-medium text-ink">{x.title}</span><span className="block font-mono text-[12px] text-muted">{x.incident_id}</span></Td>
            <Td>{INCIDENT_KIND[x.kind].label}</Td>
            <Td>{INCIDENT_STATUS[x.status]}</Td>
            <Td className="whitespace-nowrap">{staffName(x.commander)}</Td>
            <Td className="whitespace-nowrap">{when(x.opened_at)}</Td>
            <Td className="text-right"><Button onClick={() => go({ page: 'incidents', id: x.incident_id })}>Mở</Button></Td>
          </tr>
        ))}
      </Table>
      {!rows.length && <Empty title="Chưa có sự cố" />}
      <SeverityGuide />
      {opening && <OpenIncidentDialog onClose={() => setOpening(false)} />}
    </div>
  )
}

function SeverityGuide() {
  const s = useConsole()
  return (
    <Section title="Chọn loại và mức thế nào">
      <Table head={['Loại', 'Khi nào', 'Mức tối thiểu']}>
        {(Object.keys(INCIDENT_KIND) as IncidentKind[]).map((k) => (
          <tr key={k}>
            <Td className="font-medium">{INCIDENT_KIND[k].label}</Td>
            <Td className="text-muted">{INCIDENT_KIND[k].hint}</Td>
            <Td className={sevClass(s.incident_kinds[k].floor)}>{INCIDENT_SEV[s.incident_kinds[k].floor].label}</Td>
          </tr>
        ))}
      </Table>
      <p className="mt-2 text-[12.5px] text-muted">Phân vân giữa hai mức thì chọn mức cao hơn; hạ mức sau dễ hơn là phản ứng chậm.</p>
    </Section>
  )
}

type Preset = { kind: IncidentKind; bot_ids: BotId[]; tool_ids: string[]; window_from: string }

export function OpenIncidentDialog({ onClose, preset }: { onClose: () => void; preset?: Preset }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const go = useNav()
  const [kind, setKind] = useState<IncidentKind>(preset?.kind ?? 'wrong_payment')
  const floor = s.incident_kinds[kind].floor
  const [severity, setSeverity] = useState<IncidentSeverity>(floor)
  const [bots, setBots] = useState<BotId[]>(preset?.bot_ids ?? [])
  const [tool, setTool] = useState(preset?.tool_ids[0] ?? '')
  const [from, setFrom] = useState((preset?.window_from ?? `${s.today}T08:00:00+07:00`).slice(11, 16))
  const allowed = SEVS.filter((x) => RANK[x] >= RANK[floor])
  return (
    <ReasonDialog title="Mở sự cố" label="Tiêu đề (chuyện gì đang xảy ra)" confirm="Mở sự cố" danger ready={bots.length > 0}
      effect={<>Bạn sẽ là người chỉ huy. Mở xong làm theo các bước gợi ý; mọi thao tác tự ghi vào timeline.</>}
      onClose={onClose}
      onConfirm={(title) => act(() => {
        const inc = openIncident(me, { kind, severity, title, bot_ids: bots, tool_ids: tool ? [tool] : [], window_from: `${s.today}T${from}:00+07:00` })
        go({ page: 'incidents', id: inc.incident_id })
      }, 'Đã mở sự cố')}>
      <div className="mt-4 grid grid-cols-2 gap-3 text-[13px] font-medium">
        <label>Loại
          <select className={field} value={kind} onChange={(e) => { const k = e.target.value as IncidentKind; setKind(k); setSeverity(s.incident_kinds[k].floor) }}>
            {(Object.keys(INCIDENT_KIND) as IncidentKind[]).map((k) => <option key={k} value={k}>{INCIDENT_KIND[k].label}</option>)}
          </select>
        </label>
        <label>Mức
          <select className={field} value={severity} onChange={(e) => setSeverity(e.target.value as IncidentSeverity)}>
            {allowed.map((x) => <option key={x} value={x}>{INCIDENT_SEV[x].label} · {INCIDENT_SEV[x].means}</option>)}
          </select>
        </label>
        <p className="col-span-2 text-[12.5px] font-normal text-muted">{INCIDENT_KIND[kind].hint}. Tối thiểu {INCIDENT_SEV[floor].label}.</p>
        <label>Tool liên quan (nếu có)
          <select className={field} value={tool} onChange={(e) => setTool(e.target.value)}>
            <option value="">Không</option>
            {s.tools.map((t) => <option key={t.tool_id} value={t.tool_id}>{t.tool_id}</option>)}
          </select>
        </label>
        <label>Lỗi bắt đầu từ (hôm nay)
          <input type="time" className={field} value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <fieldset className="col-span-2">
          <legend>Bot liên quan</legend>
          <div className="mt-1 grid grid-cols-2 gap-1 font-normal">
            {s.bots.map((b) => (
              <label key={b.bot_id} className="flex items-center gap-2 text-[13.5px]">
                <input type="checkbox" className="accent-momo" checked={bots.includes(b.bot_id)} onChange={(e) => setBots((x) => (e.target.checked ? [...x, b.bot_id] : x.filter((y) => y !== b.bot_id)))} />
                {b.name}
              </label>
            ))}
          </div>
        </fieldset>
      </div>
    </ReasonDialog>
  )
}

// ---------- one incident ----------
type Who = { ok: boolean; label: string }
function whoCan(step: PlaybookStep, me: Staff, inc: Incident): Who {
  const risk = { ok: can(me, ALERT_ROLES), label: 'Nhóm rủi ro' }
  const admin = { ok: can(me, ['platform_admin']), label: 'Quản trị nền tảng' }
  const lead = { ok: inc.commander === me.staff_id, label: 'Người chỉ huy' }
  if (step === 'fallback_model' || step === 'rollback') return admin
  if (step === 'mitigate' || step === 'resolve') return lead
  if (step === 'postmortem') return { ok: lead.ok && inc.status === 'resolved', label: 'Người chỉ huy, sau khi khắc phục' }
  return risk
}

function IncidentDetail({ id }: { id: string }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const go = useNav()
  const inc = s.incidents.find((x) => x.incident_id === id)!
  const [doing, setDoing] = useState<PlaybookStep | 'note' | null>(null)
  const steps = s.incident_kinds[inc.kind].playbook
  const next = steps.find((x) => !stepDone(x, inc, s.kill_switches))
  const open = inc.status !== 'closed'
  const linked = s.kill_switches.filter((k) => k.incident_id === inc.incident_id && k.status === 'engaged')
  const canClose = open && inc.status === 'resolved' && inc.postmortem && can(me, ['risk_lead']) && me.staff_id !== inc.commander
  return (
    <div>
      <button className="mb-2 text-[13px] text-muted hover:text-ink" onClick={() => go({ page: 'incidents' })}>← Tất cả sự cố</button>
      <PageHead title={inc.title}
        sub={`${inc.incident_id} · ${INCIDENT_KIND[inc.kind].label} · ${INCIDENT_STATUS[inc.status]} · chỉ huy ${staffName(inc.commander)} · lỗi từ ${when(inc.window_from)}${inc.window_to ? ` đến ${when(inc.window_to)}` : ', chưa hết'}`}
        right={<>
          <span className={cn('text-[15px]', sevClass(inc.severity))}>{INCIDENT_SEV[inc.severity].label}</span>
          {open && can(me, INCIDENT_ROLES) && <Button onClick={() => setDoing('note')}>Ghi chú</Button>}
          {canClose && <Button variant="primary" disabled={linked.length > 0} title={linked.length ? 'Gỡ hết ngắt khẩn cấp của sự cố trước' : undefined} onClick={() => act(() => closeIncident(me, inc.incident_id), 'Đã đóng sự cố')}>Duyệt postmortem và đóng</Button>}
        </>} />

      {open && next && (
        <Card className="border-momo/40 px-4 py-3 text-[13.5px]">
          <span className="font-semibold">Bước tiếp theo:</span> {PLAYBOOK[next].title}. <span className="text-muted">{PLAYBOOK[next].why}</span>
        </Card>
      )}
      {inc.status === 'resolved' && inc.postmortem && <p className="mt-2 text-[13px] text-amber">Chờ một trưởng nhóm rủi ro khác người chỉ huy duyệt postmortem để đóng.</p>}
      {inc.status !== 'investigating' && linked.length > 0 && (
        <p className="mt-2 text-[13px] text-amber">{linked.length} ngắt khẩn cấp của sự cố này vẫn bật; phải gỡ hết mới đóng được sự cố. <button className="font-medium underline" onClick={() => go({ page: 'kill' })}>Đề xuất gỡ ở trang Ngắt khẩn cấp</button> (cần hai người).</p>
      )}

      <Section title="Các bước xử lý">
        <Table head={['', 'Bước', 'Vì sao', 'Ai làm', '']}>
          {steps.map((step, i) => {
            const done = stepDone(step, inc, s.kill_switches)
            const who = whoCan(step, me, inc)
            return (
              <tr key={step} className={cn(step === next && open && 'bg-soft/60')}>
                <Td className={cn('w-8 tabular-nums', done ? 'text-green' : 'text-muted')}>{done ? '✓' : i + 1}</Td>
                <Td className={cn('font-medium', done && 'text-muted')}>{PLAYBOOK[step].title}</Td>
                <Td className="text-[13px] text-muted">{PLAYBOOK[step].why}</Td>
                <Td className="whitespace-nowrap text-[13px] text-muted">{who.label}</Td>
                <Td className="text-right">{open && !done && <Button variant={step === next ? 'primary' : 'outline'} disabled={!who.ok} title={who.ok ? undefined : `Cần: ${who.label}`} onClick={() => setDoing(step)}>{PLAYBOOK[step].action}</Button>}</Td>
              </tr>
            )
          })}
        </Table>
      </Section>

      <Impact inc={inc} />

      {inc.postmortem && (
        <Section title="Postmortem">
          <Table head={['', '']}>
            <tr><Td className="w-40 text-muted">Tóm tắt</Td><Td>{inc.postmortem.summary}</Td></tr>
            <tr><Td className="text-muted">Nguyên nhân gốc</Td><Td>{inc.postmortem.root_cause}</Td></tr>
            <tr><Td className="text-muted">Việc tiếp theo</Td><Td>{inc.postmortem.follow_ups.join('; ') || '—'}</Td></tr>
            <tr><Td className="text-muted">Ca test hồi quy</Td><Td className="font-mono text-[12.5px]">{inc.postmortem.regression_case}</Td></tr>
            {inc.closed_by && <tr><Td className="text-muted">Duyệt và đóng</Td><Td>{staffName(inc.closed_by)}</Td></tr>}
          </Table>
        </Section>
      )}

      <Section title="Timeline">
        <Table head={['Lúc', 'Người', 'Việc']}>
          {[...inc.timeline].reverse().map((e, i) => (
            <tr key={i}>
              <Td className="whitespace-nowrap text-muted">{when(e.at)}</Td>
              <Td className="whitespace-nowrap">{staffName(e.staff_id)}</Td>
              <Td>{e.kind === 'kill_switch' ? <KillText id={e.ref} reason={e.text} /> : e.text}</Td>
            </tr>
          ))}
        </Table>
      </Section>

      {doing === 'note' && <ReasonDialog title="Ghi chú vào timeline" label="Nội dung" confirm="Lưu" onClose={() => setDoing(null)} onConfirm={(t) => act(() => addIncidentNote(me, inc.incident_id, t), 'Đã ghi chú')} />}
      {doing && doing !== 'note' && <StepDialog step={doing} inc={inc} onClose={() => setDoing(null)} />}
    </div>
  )
}

function KillText({ id, reason }: { id: string | null; reason: string }) {
  const k = useConsole().kill_switches.find((x) => x.kill_switch_id === id)
  if (!k) return <>{reason}</>
  return <>Ngắt khẩn cấp {SCOPE[k.scope].label.toLowerCase()} {k.target_id ?? ''}: {reason} <span className="text-muted">({k.status === 'engaged' ? 'đang bật' : 'đã gỡ'})</span></>
}

function Impact({ inc }: { inc: Incident }) {
  useConsole()
  const m = incidentImpact(inc.incident_id)
  return (
    <Section title="Phạm vi ảnh hưởng (bot liên quan, trong khung giờ lỗi)">
      <Table head={['Lượt điều tra', 'Xanh / vàng / đỏ', 'Cửa hàng', 'Hóa đơn chưa chi', 'Khoản đã chi', 'Kiểm tra lại']}>
        <tr>
          <Td className="tabular-nums">{m.jobs}</Td>
          <Td className="tabular-nums text-muted">{m.by_severity.green} / {m.by_severity.yellow} / {m.by_severity.red}</Td>
          <Td className="tabular-nums">{m.tenants}</Td>
          <Td className="tabular-nums">{m.unpaid_invoices}</Td>
          <Td className={cn('tabular-nums', m.paid.count > 0 && 'font-medium')}>{m.paid.count} · {vnd(m.paid.total_vnd)}</Td>
          <Td className={m.rechecked_at ? 'text-green' : 'text-amber'}>{m.rechecked_at ? `Đã yêu cầu ${when(m.rechecked_at)}` : 'Chưa'}</Td>
        </tr>
      </Table>
      <p className="mt-2 text-[12.5px] text-muted">Chỉ có số đếm: console không xem hóa đơn của cửa hàng. Khoản đã chi sai phải thu hồi qua kênh thanh toán, ngoài PayMatch.</p>
    </Section>
  )
}

function StepDialog({ step, inc, onClose }: { step: PlaybookStep; inc: Incident; onClose: () => void }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const id = inc.incident_id
  if (step === 'safe_mode') return <EngageDialog preset={{ scope: 'auto_pay_global' }} incidentId={id} onClose={onClose} />
  if (step === 'kill_bot') return <EngageDialog preset={{ scope: 'bot', target_id: inc.bot_ids.length === 1 ? inc.bot_ids[0] : undefined }} targets={inc.bot_ids} incidentId={id} onClose={onClose} />
  if (step === 'kill_tool') return <EngageDialog preset={{ scope: 'tool', target_id: inc.tool_ids.length === 1 ? inc.tool_ids[0] : undefined }} targets={inc.tool_ids.length ? inc.tool_ids : undefined} incidentId={id} onClose={onClose} />
  if (step === 'rollback') return <RollbackDialog inc={inc} onClose={onClose} />
  if (step === 'postmortem') return <PostmortemDialog inc={inc} onClose={onClose} />
  if (step === 'fallback_model') {
    const m = s.model_configs.find((x) => x.purpose === 'bot')!
    return (
      <ReasonDialog title="Chuyển sang mô hình dự phòng" confirm="Chuyển" onClose={onClose}
        effect={<>Bot điều tra dùng <span className="font-mono">{m.fallback_model}</span> thay cho <span className="font-mono">{m.primary_model}</span> từ phiên mới. Hai mô hình đổi chỗ, đổi lại được ở trang Mô hình.</>}
        onConfirm={(r) => act(() => { patchModelConfig(me, 'bot', { primary_model: m.fallback_model, fallback_model: m.primary_model }, m.etag, id); addIncidentNote(me, id, r) }, 'Đã chuyển mô hình')} />
    )
  }
  if (step === 'recheck') {
    const m = incidentImpact(id)
    return (
      <ReasonDialog title="Kiểm tra lại hóa đơn trong khung giờ lỗi" confirm="Yêu cầu kiểm tra lại" onClose={onClose}
        effect={<>{m.unpaid_invoices} hóa đơn chưa chi sẽ được điều tra lại (duyệt cũ hết hiệu lực, lệnh chi chưa chạy bị hủy). {m.paid.count} khoản đã chi ({vnd(m.paid.total_vnd)}) được báo cho cửa hàng của khoản đó tự đối soát. Tổng cộng {m.tenants} cửa hàng bị ảnh hưởng. Chỉ siết chặt, nên một người làm được.</>}
        onConfirm={(r) => act(() => recheckIncident(me, id, r), 'Đã yêu cầu kiểm tra lại')} />
    )
  }
  return <StatusDialog step={step} id={id} onClose={onClose} />
}

function StatusDialog({ step, id, onClose }: { step: PlaybookStep; id: string; onClose: () => void }) {
  const me = useStaff()
  const act = useAct()
  const [sure, setSure] = useState(false)
  const resolve = step === 'resolve'
  return (
    <ReasonDialog title={PLAYBOOK[step].title} label={resolve ? 'Đã sửa nguyên nhân thế nào?' : 'Đã khoanh vùng bằng cách nào?'} confirm="Xác nhận" ready={!resolve || sure} onClose={onClose}
      effect={resolve ? 'Chốt giờ kết thúc khung lỗi là bây giờ. Nếu còn đang chờ bên khác sửa thì đừng xác nhận: sự cố vẫn ở "Đã khoanh vùng".' : 'Lỗi không còn lan: ngắt khẩn cấp hoặc đổi cấu hình đã có hiệu lực.'}
      onConfirm={(n) => act(() => setIncidentStatus(me, id, resolve ? 'resolved' : 'mitigated', n), resolve ? 'Đã khắc phục' : 'Đã khoanh vùng')}>
      {resolve && (
        <label className="mt-4 flex items-start gap-2 text-[13.5px]">
          <input type="checkbox" className="mt-1 accent-momo" checked={sure} onChange={(e) => setSure(e.target.checked)} />
          Nguyên nhân đã được sửa và tôi đã thấy bot chạy bình thường trở lại.
        </label>
      )}
    </ReasonDialog>
  )
}

function RollbackDialog({ inc, onClose }: { inc: Incident; onClose: () => void }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const [bot, setBot] = useState<BotId>(inc.bot_ids[0])
  const b = s.bots.find((x) => x.bot_id === bot)!
  const older = b.versions.filter((x) => x.version !== b.active_version).reverse()
  const [version, setVersion] = useState(older[0]?.version ?? 0)
  const current = b.versions.find((x) => x.version === b.active_version)
  return (
    <ReasonDialog title="Quay bot về phiên bản trước" confirm="Quay về" ready={!!version} onClose={onClose}
      effect={<>Đang chạy v{b.active_version}{current && ` (${current.note}, từ ${when(current.activated_at)})`}. Phiên mới sẽ dùng phiên bản bạn chọn; trace cũ vẫn giữ nguyên để điều tra.</>}
      onConfirm={(r) => act(() => rollbackBot(me, bot, version, r, inc.incident_id), 'Đã quay bot về phiên bản trước')}>
      <div className="mt-4 grid grid-cols-2 gap-3 text-[13px] font-medium">
        <label>Bot
          <select className={field} value={bot} onChange={(e) => { const nb = e.target.value as BotId; setBot(nb); const x = s.bots.find((y) => y.bot_id === nb)!; setVersion(x.versions.filter((v) => v.version !== x.active_version).at(-1)?.version ?? 0) }}>
            {inc.bot_ids.map((x) => <option key={x} value={x}>{botName(x)}</option>)}
          </select>
        </label>
        <label>Về phiên bản
          <select className={field} value={version} onChange={(e) => setVersion(Number(e.target.value))}>
            {older.map((x) => <option key={x.version} value={x.version}>v{x.version} · {x.note}</option>)}
          </select>
        </label>
      </div>
    </ReasonDialog>
  )
}

function PostmortemDialog({ inc, onClose }: { inc: Incident; onClose: () => void }) {
  const me = useStaff()
  const act = useAct()
  const [pm, setPm] = useState({ summary: '', root_cause: '', follow_ups: '', regression_case: '' })
  const ready = pm.summary.trim() && pm.root_cause.trim() && pm.regression_case.trim()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (act(() => savePostmortem(me, inc.incident_id, { ...pm, follow_ups: pm.follow_ups.split('\n') }), 'Đã lưu postmortem')) onClose()
  }
  const area = (k: keyof typeof pm, label: string, hint: string) => (
    <label className="block text-[13px] font-medium">{label}<span className="block text-[12px] font-normal text-muted">{hint}</span>
      <textarea rows={2} value={pm[k]} onChange={(e) => setPm({ ...pm, [k]: e.target.value })} className="mt-1 block w-full resize-none rounded-md border border-line bg-surface px-2.5 py-1.5 text-[13.5px] outline-none focus:border-ink/40" />
    </label>
  )
  return (
    <Dialog title="Postmortem" onClose={onClose} wide>
      <p className="mt-1 text-[13px] text-muted">Không đổ lỗi cá nhân: tìm vì sao hệ thống để lỗi lọt qua. Một trưởng nhóm khác người chỉ huy sẽ duyệt và đóng.</p>
      <form onSubmit={submit} className="mt-3 space-y-3">
        {area('summary', 'Tóm tắt', 'Chuyện gì xảy ra, bao lâu, bao nhiêu cửa hàng và tiền bị ảnh hưởng')}
        {area('root_cause', 'Nguyên nhân gốc', 'Hỏi "vì sao" tới khi ra thứ sửa được')}
        {area('follow_ups', 'Việc tiếp theo', 'Mỗi dòng một việc, có người nhận')}
        {area('regression_case', 'Ca test hồi quy', 'Mã ca test hoặc cassette mới tái hiện lỗi, để lần sau CI bắt được')}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Hủy</Button>
          <Button type="submit" variant="primary" disabled={!ready}>Lưu postmortem</Button>
        </div>
      </form>
    </Dialog>
  )
}

// ---------- bot errors: where an agent fails, grouped so the cause stands out ----------
export function BotErrors() {
  const s = useConsole()
  const me = useStaff()
  const go = useNav()
  const [trace, setTrace] = useState<string | null>(null)
  const [opening, setOpening] = useState<BotErrorGroup | null>(null)
  const rows = [...s.bot_errors].sort((a, b) => b.count - a.count)
  const covering = (g: BotErrorGroup) => liveIncidents(s.incidents).find((x) => x.bot_ids.includes(g.bot_id) && (!g.tool_id || !x.tool_ids.length || x.tool_ids.includes(g.tool_id)))
  return (
    <div>
      <PageHead title="Lỗi bot" sub="24 giờ qua, gộp theo bot × tool × loại lỗi. Mỗi lỗi đã làm hóa đơn ra vàng (không bao giờ xanh), nên lỗi không tự chi tiền; nhưng lỗi nhiều là dấu hiệu cần mở sự cố." />
      <Table head={['Bot', 'Tool', 'Lỗi', 'Số lần', 'Từ', 'Gần nhất', '']}>
        {rows.map((g, i) => {
          const inc = covering(g)
          return (
            <tr key={i} className={cn(g.error === 'guardrail_block' && 'bg-red-soft/40')}>
              <Td><span className="flex items-center gap-2"><BotDot id={g.bot_id} />{botName(g.bot_id)}</span></Td>
              <Td className="font-mono text-[12.5px] text-muted">{g.tool_id ?? '—'}</Td>
              <Td className={g.error === 'guardrail_block' ? 'font-medium text-red' : ''}>{BOT_ERROR[g.error]}</Td>
              <Td className="tabular-nums">{g.count}</Td>
              <Td className="whitespace-nowrap text-muted">{when(g.first_at)}</Td>
              <Td className="whitespace-nowrap text-muted">{when(g.last_at)}</Td>
              <Td className="text-right whitespace-nowrap">
                <span className="inline-flex gap-1.5">
                  {can(me, ['risk_lead', 'platform_admin']) && g.sample_job_ids[0] && s.traces[g.sample_job_ids[0]] && <Button variant="ghost" onClick={() => setTrace(g.sample_job_ids[0])}>Trace mẫu</Button>}
                  {inc ? <Button onClick={() => go({ page: 'incidents', id: inc.incident_id })}>{inc.incident_id}</Button> : <Button onClick={() => setOpening(g)}>Mở sự cố</Button>}
                </span>
              </Td>
            </tr>
          )
        })}
      </Table>
      <p className="mt-2 text-[12.5px] text-muted">“Bị rào an toàn chặn”: bot định làm việc ngoài manifest (thường do chữ từ nguồn ngoài như thư, tin nhắn). Rào đã chặn, nhưng nên mở sự cố để xem có hóa đơn nào bị lái không.</p>
      {trace && <TraceDialog jobId={trace} onClose={() => setTrace(null)} />}
      {opening && (
        <OpenIncidentDialog onClose={() => setOpening(null)}
          preset={{ kind: ERROR_TO_KIND[opening.error], bot_ids: [opening.bot_id], tool_ids: opening.tool_id ? [opening.tool_id] : [], window_from: opening.first_at }} />
      )}
    </div>
  )
}
