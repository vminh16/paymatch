import { Plus } from 'lucide-react'
import { useState } from 'react'
import { when } from '../lib/format'
import { healthIssues, stepDone } from '../lib/guide'
import { alertTitle, INCIDENT_SEV, INCIDENT_STATUS, persona, PLAYBOOK, SCOPE } from '../lib/labels'
import { Button, Card, Section, Table, Td } from '../lib/ui'
import { activeKillSwitch, can, staffName } from '../sandbox/core'
import { useConsole } from '../sandbox/view'
import { allowedPage, NAV, useNav, useStaff, type Page, type Route } from '../Shell'
import { liveIncidents, OpenIncidentDialog } from './Incidents'
import { EngageDialog, targetName } from './KillSwitches'

type Task = { key: string; kind: string; title: string; meta: string; at: string; action: string; to: Route }
const KIND_ORDER = ['Sự cố', 'Duyệt', 'Cảnh báo mới', 'Đang xử lý', 'Bot']

// One list of what needs this person, most urgent first, so nobody has to scan every page.
function useTasks(): Task[] {
  const s = useConsole()
  const me = useStaff()
  const lead = can(me, ['risk_lead'])
  const risk = can(me, ['risk_analyst', 'risk_lead'])
  const admin = can(me, ['platform_admin'])
  const tasks: Task[] = []
  for (const inc of liveIncidents(s.incidents).filter((x) => x.commander === me.staff_id)) {
    const next = s.incident_kinds[inc.kind].playbook.find((x) => !stepDone(x, inc, s.kill_switches))
    tasks.push({ key: inc.incident_id, kind: 'Sự cố', title: `${INCIDENT_SEV[inc.severity].label} ${inc.title}`, meta: next ? `Tiếp: ${PLAYBOOK[next].title.toLowerCase()}` : 'Chờ duyệt postmortem', at: inc.opened_at, action: 'Mở', to: { page: 'incidents', id: inc.incident_id } })
  }
  // Steps only a platform admin can do (rollback, fallback model) land on the admin's list too.
  for (const inc of liveIncidents(s.incidents).filter((x) => admin && x.commander !== me.staff_id)) {
    const step = s.incident_kinds[inc.kind].playbook.find((x) => (x === 'rollback' || x === 'fallback_model') && !stepDone(x, inc, s.kill_switches))
    if (step) tasks.push({ key: `pa_${inc.incident_id}`, kind: 'Sự cố', title: `${INCIDENT_SEV[inc.severity].label} ${inc.title}`, meta: `Cần bạn: ${PLAYBOOK[step].title.toLowerCase()}`, at: inc.opened_at, action: 'Mở', to: { page: 'incidents', id: inc.incident_id } })
  }
  if (lead) {
    for (const inc of s.incidents.filter((x) => x.status === 'resolved' && x.postmortem && x.commander !== me.staff_id)) {
      tasks.push({ key: `pm_${inc.incident_id}`, kind: 'Duyệt', title: `Postmortem ${inc.incident_id}: ${inc.title}`, meta: `${staffName(inc.commander)} viết`, at: inc.opened_at, action: 'Duyệt', to: { page: 'incidents', id: inc.incident_id } })
    }
    for (const r of s.release_requests.filter((x) => x.status === 'proposed' && x.maker !== me.staff_id)) {
      const k = s.kill_switches.find((x) => x.kill_switch_id === r.kill_switch_id)!
      tasks.push({ key: r.request_id, kind: 'Duyệt', title: `Gỡ ngắt khẩn cấp: ${SCOPE[k.scope].label.toLowerCase()} ${targetName(k.scope, k.target_id)}`, meta: `${staffName(r.maker)} đề xuất`, at: r.created_at, action: 'Duyệt', to: { page: 'kill' } })
    }
    for (const a of s.case_actions.filter((x) => x.status === 'proposed' && x.maker !== me.staff_id)) {
      tasks.push({ key: a.action_id, kind: 'Duyệt', title: `${a.type === 'propose_hard_block' ? 'Chặn cứng' : 'Gỡ cảnh báo chéo'} trong ${a.case_id}`, meta: `${staffName(a.maker)} đề xuất`, at: a.created_at, action: 'Duyệt', to: { page: 'cases', id: a.case_id } })
    }
  }
  if (risk) {
    for (const a of s.alerts.filter((x) => x.status === 'open')) {
      tasks.push({ key: a.alert_id, kind: 'Cảnh báo mới', title: alertTitle(a), meta: `${a.source_tenant_count} cửa hàng`, at: a.created_at, action: 'Xử lý', to: { page: 'alerts', id: a.alert_id } })
    }
    for (const a of s.alerts.filter((x) => x.status === 'assigned' && x.assignee === me.staff_id)) {
      tasks.push({ key: a.alert_id, kind: 'Đang xử lý', title: alertTitle(a), meta: `${a.source_tenant_count} cửa hàng`, at: a.created_at, action: 'Mở', to: { page: 'alerts', id: a.alert_id } })
    }
  }
  if (admin) {
    for (const b of s.bots) {
      const issues = healthIssues(s.metrics[b.bot_id], s.health_limits)
      if (issues.length) tasks.push({ key: b.bot_id, kind: 'Bot', title: `${b.name}: ${issues.map((i) => i.label.toLowerCase()).join(', ')}`, meta: `${s.metrics[b.bot_id].jobs.toLocaleString('vi-VN')} lượt / 7 ngày`, at: '', action: 'Xem', to: { page: 'fleet', id: b.bot_id } })
    }
  }
  return tasks.sort((x, y) => KIND_ORDER.indexOf(x.kind) - KIND_ORDER.indexOf(y.kind))
}

export function Home() {
  const s = useConsole()
  const me = useStaff()
  const go = useNav()
  const tasks = useTasks()
  const p = persona(me.roles)
  const [dialog, setDialog] = useState<'incident' | 'kill' | null>(null)
  const waiting = [...s.release_requests, ...s.case_actions].filter((x) => x.status === 'proposed' && x.maker === me.staff_id).length
  const ok = (page: Page) => allowedPage(me.roles, page)
  const chips: { label: string; run: () => void; show: boolean }[] = [
    { label: 'Mở sự cố', run: () => setDialog('incident'), show: can(me, ['risk_analyst', 'risk_lead', 'platform_admin']) },
    { label: 'Bật ngắt khẩn cấp', run: () => setDialog('kill'), show: can(me, ['risk_analyst', 'risk_lead']) },
    { label: 'Tra bằng chứng', run: () => go({ page: 'evidence' }), show: ok('evidence') },
    { label: 'Xem lỗi bot 24 giờ', run: () => go({ page: 'errors' }), show: ok('errors') },
  ]

  return (
    <div>
      <section className="relative overflow-hidden pt-4 pb-2">
        <Decor />
        <h1 className="text-[30px] font-semibold tracking-[-0.02em]">Chào {me.name.split(' ').pop()}</h1>
        <p className="mt-2 text-[15px]">
          Bạn đang làm việc với vai <span className="rounded-md border border-line bg-surface px-2 py-0.5 font-medium text-momo">{p.title}</span>
        </p>
        <p className="mt-1.5 max-w-xl text-[13.5px] text-muted">{p.does}.</p>
        <div className="mt-6 flex flex-wrap gap-2.5">
          {chips.filter((c) => c.show).map((c) => (
            <button key={c.label} onClick={c.run} className="flex h-9 items-center gap-2 rounded-md border border-line bg-surface px-3.5 text-[13.5px] font-medium text-momo hover:border-momo/40 hover:bg-soft">
              <Plus size={15} aria-hidden /> {c.label}
            </button>
          ))}
        </div>
      </section>

      <IncidentBanner />
      <Pulse />

      <Section title={`Cần xử lý (${tasks.length})`}>
        {tasks.length ? (
          <Table head={['Loại', 'Việc', '', 'Lúc', '']}>
            {tasks.map((t) => (
              <tr key={t.key} className="hover:bg-hover/60">
                <Td className="w-28 text-muted">{t.kind}</Td>
                <Td className="font-medium">{t.title}</Td>
                <Td className="text-muted">{t.meta}</Td>
                <Td className="whitespace-nowrap text-muted">{t.at && when(t.at)}</Td>
                <Td className="w-20 text-right"><Button variant={t.kind === 'Duyệt' || t.kind === 'Sự cố' ? 'primary' : 'outline'} onClick={() => go(t.to)}>{t.action}</Button></Td>
              </tr>
            ))}
          </Table>
        ) : (
          <Card className="px-4 py-3 text-[13.5px] text-muted">Không có việc nào đang chờ bạn.</Card>
        )}
        {waiting > 0 && <p className="mt-2 text-[13px] text-muted">{waiting} đề xuất của bạn đang chờ một trưởng nhóm khác duyệt.</p>}
      </Section>

      <QuickAccess />
      {can(me, ['support_agent']) && <RecentLookups staffId={me.staff_id} />}

      {dialog === 'incident' && <OpenIncidentDialog onClose={() => setDialog(null)} />}
      {dialog === 'kill' && <EngageDialog onClose={() => setDialog(null)} />}
    </div>
  )
}

// Quiet brand shapes, like a cloud console's welcome header; purely decorative.
const Decor = () => (
  <svg aria-hidden viewBox="0 0 360 160" className="pointer-events-none absolute top-0 right-0 hidden h-[160px] w-[360px] xl:block">
    <circle cx="70" cy="30" r="7" fill="#d82d8b" opacity=".85" />
    <circle cx="300" cy="44" r="16" fill="#8b3fd9" opacity=".18" />
    <circle cx="150" cy="112" r="9" fill="#ec3d5c" opacity=".7" />
    <path d="M220 20 L268 92 L196 92 Z" fill="none" stroke="#a50064" strokeOpacity=".35" />
    <path d="M232 92 L232 150" stroke="#a50064" strokeOpacity=".25" strokeDasharray="3 4" />
  </svg>
)

// Every role sees a live incident first, so support can answer customers and nobody works around it unaware.
function IncidentBanner() {
  const s = useConsole()
  const go = useNav()
  const live = liveIncidents(s.incidents)
  if (!live.length) return null
  return (
    <div className="mt-6 divide-y divide-red/15 overflow-hidden rounded-xl border border-red/25 bg-red-soft/50">
      {live.map((x) => (
        <div key={x.incident_id} className="flex items-center gap-3 px-4 py-2.5 text-[13.5px]">
          <span className="rounded bg-red px-1.5 py-px text-[11.5px] font-semibold text-white">{INCIDENT_SEV[x.severity].label}</span>
          <span className="min-w-0 flex-1 truncate"><span className="font-medium">{x.title}</span> <span className="text-muted">· {INCIDENT_STATUS[x.status]} · chỉ huy {staffName(x.commander)}</span></span>
          <Button onClick={() => go({ page: 'incidents', id: x.incident_id })}>Xem sự cố</Button>
        </div>
      ))}
    </div>
  )
}

// The state of the whole network in four numbers, the same for every role.
function Pulse() {
  const s = useConsole()
  const go = useNav()
  const me = useStaff()
  const risk = can(me, ['risk_analyst', 'risk_lead'])
  const engaged = s.kill_switches.filter((k) => k.status === 'engaged').length
  const globalOff = !!activeKillSwitch('auto_pay_global', null)
  const items: { label: string; value: string | number; to?: Route; alarm?: boolean }[] = [
    { label: 'Cảnh báo chưa xử lý', value: s.alerts.filter((a) => a.status === 'open' || a.status === 'assigned').length, to: risk ? { page: 'alerts' } : undefined },
    { label: 'Cảnh báo chéo hiệu lực', value: s.cross_alerts.filter((x) => x.status === 'published').length, to: risk ? { page: 'cross' } : undefined },
    { label: 'Ngắt khẩn cấp đang bật', value: engaged, to: { page: 'kill' }, alarm: engaged > 0 },
    { label: 'Tự chi toàn mạng', value: globalOff ? 'Đang tắt' : 'Đang bật', alarm: globalOff },
  ]
  return (
    <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((i) => {
        const body = (
          <>
            <span className="block text-[12.5px] text-muted">{i.label}</span>
            <span className={i.alarm ? 'mt-1 block text-[22px] font-semibold text-red tabular-nums' : 'mt-1 block text-[22px] font-semibold tabular-nums'}>{i.value}</span>
          </>
        )
        const cls = 'rounded-xl border border-line bg-surface px-4 py-3 text-left'
        return i.to ? <button key={i.label} onClick={() => go(i.to!)} className={`${cls} hover:border-ink/25`}>{body}</button> : <div key={i.label} className={cls}>{body}</div>
      })}
    </div>
  )
}

function QuickAccess() {
  const me = useStaff()
  const go = useNav()
  const items = NAV.flatMap((g) => g.items).filter((i) => i.page !== 'home' && allowedPage(me.roles, i.page))
  return (
    <Section title="Truy cập nhanh">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-4">
        {items.map((i) => (
          <button key={i.page} onClick={() => go({ page: i.page })} className="flex items-start gap-3 rounded-xl border border-line bg-surface px-4 py-3.5 text-left hover:border-ink/25 hover:shadow-sm">
            <i.icon size={18} aria-hidden className="mt-0.5 shrink-0 text-muted" />
            <span><span className="block text-[14px] font-medium">{i.label}</span><span className="mt-0.5 block text-[12.5px] leading-snug text-muted">{i.hint}</span></span>
          </button>
        ))}
      </div>
    </Section>
  )
}

function RecentLookups({ staffId }: { staffId: string }) {
  const s = useConsole()
  const mine = s.access_log.filter((x) => x.staff_id === staffId).slice(0, 5)
  if (!mine.length) return null
  return (
    <Section title="Lần tra bằng chứng gần đây của bạn">
      <Table head={['Lúc', 'Ticket', 'Tra cứu', 'Kết quả']}>
        {mine.map((x, i) => (
          <tr key={i}>
            <Td className="whitespace-nowrap text-muted">{when(x.at)}</Td>
            <Td className="font-mono text-[12.5px]">{x.ticket_id || '—'}</Td>
            <Td className="font-mono text-[12.5px] text-muted">{x.resource}</Td>
            <Td className={x.outcome === 'ok' ? 'text-green' : 'text-red'}>{x.outcome === 'ok' ? 'Thấy' : x.outcome === 'not_found' ? 'Không thấy' : 'Bị từ chối'}</Td>
          </tr>
        ))}
      </Table>
    </Section>
  )
}
