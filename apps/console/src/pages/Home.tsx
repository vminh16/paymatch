import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useConsoleData } from '../api/store'
import { hasRole } from '../api/types'
import { when } from '../lib/format'
import { alertTitle, persona, SCOPE } from '../lib/labels'
import { Button, Card, LoadError, Section, Table, Td } from '../lib/ui'
import { allowedPage, NAV, useNav, useStaff, type Route } from '../Shell'
import { EngageDialog, ksTargetLabel } from './KillSwitches'

type Task = { key: string; kind: string; title: string; meta: string; at: string; action: string; to: Route }
const KIND_ORDER = ['Duyệt', 'Cảnh báo mới', 'Đang xử lý']

export function Home() {
  const { alerts, cases, crossAlerts, killSwitches, refreshAll } = useConsoleData()
  const me = useStaff()
  const go = useNav()
  const p = persona(me.roles)
  const [engaging, setEngaging] = useState(false)

  const lead = hasRole(me, ['risk_lead'])
  const risk = hasRole(me, ['risk_analyst', 'risk_lead'])

  const anyLoading =
    (risk && alerts.loading && alerts.data === null) ||
    (risk && cases.loading && cases.data === null) ||
    (killSwitches.loading && killSwitches.data === null)
  const firstError = alerts.error || cases.error || crossAlerts.error || killSwitches.error

  const tasks: Task[] = []
  let waiting = 0
  if (killSwitches.data) {
    for (const k of killSwitches.data) {
      for (const r of k.release_requests ?? []) {
        if (r.status !== 'proposed') continue
        if (r.maker === me.staff_id) {
          waiting += 1
        } else if (lead) {
          tasks.push({
            key: r.request_id,
            kind: 'Duyệt',
            title: `Gỡ ngắt khẩn cấp: ${SCOPE[k.scope].label.toLowerCase()}${k.scope === 'auto_pay_global' ? '' : ` ${ksTargetLabel(k)}`}`,
            meta: `${r.maker_name ?? 'Nhân viên rủi ro'} đề xuất`,
            at: r.created_at,
            action: 'Duyệt',
            to: { page: 'kill' },
          })
        }
      }
    }
  }
  if (risk && alerts.data) {
    for (const a of alerts.data.filter((x) => x.status === 'open')) {
      tasks.push({
        key: a.alert_id,
        kind: 'Cảnh báo mới',
        title: alertTitle(a),
        meta: `${a.source_tenant_count} cửa hàng`,
        at: a.created_at,
        action: 'Xử lý',
        to: { page: 'alerts', id: a.alert_id },
      })
    }
    for (const a of alerts.data.filter((x) => x.status === 'assigned' && x.assignee === me.staff_id)) {
      tasks.push({
        key: a.alert_id,
        kind: 'Đang xử lý',
        title: alertTitle(a),
        meta: `${a.source_tenant_count} cửa hàng`,
        at: a.created_at,
        action: 'Mở',
        to: { page: 'alerts', id: a.alert_id },
      })
    }
  }
  if (risk && cases.data) {
    for (const c of cases.data.filter((x) => x.status === 'open' && (x.pending_action_count ?? 0) > 0)) {
      tasks.push({
        key: c.case_id,
        kind: lead ? 'Duyệt' : 'Đang xử lý',
        title: `Hồ sơ: ${c.summary}`,
        meta: `${c.pending_action_count} đề xuất chờ duyệt`,
        at: c.created_at,
        action: lead ? 'Xem duyệt' : 'Mở',
        to: { page: 'cases', id: c.case_id },
      })
    }
  }
  tasks.sort((x, y) => KIND_ORDER.indexOf(x.kind) - KIND_ORDER.indexOf(y.kind))

  return (
    <div>
      <section className="relative overflow-hidden pt-4 pb-2">
        <Decor />
        <h1 className="text-[30px] font-semibold tracking-[-0.02em]">Chào {me.name.split(' ').pop()}</h1>
        <p className="mt-2 text-[15px]">
          Bạn đang làm việc với vai <span className="rounded-md border border-line bg-surface px-2 py-0.5 font-medium text-momo">{p.title}</span>
        </p>
        <p className="mt-1.5 max-w-xl text-[13.5px] text-muted">{p.does}.</p>
        {risk && (
          <div className="mt-6 flex flex-wrap gap-2.5">
            <button
              type="button"
              onClick={() => setEngaging(true)}
              className="flex h-9 items-center gap-2 rounded-md border border-line bg-surface px-3.5 text-[13.5px] font-medium text-momo hover:border-momo/40 hover:bg-soft"
            >
              <Plus size={15} aria-hidden /> Bật ngắt khẩn cấp
            </button>
          </div>
        )}
      </section>

      {firstError && (
        <div className="mt-4">
          <LoadError message={firstError} onRetry={() => void refreshAll()} />
        </div>
      )}

      <Pulse />

      <Section title={anyLoading ? 'Cần xử lý' : `Cần xử lý (${tasks.length})`}>
        {anyLoading ? (
          <Card className="px-4 py-4 text-[13.5px] text-muted">Đang tải công việc cần xử lý…</Card>
        ) : firstError && !alerts.data && !killSwitches.data ? null : tasks.length ? (
          <Table head={['Loại', 'Việc', '', 'Lúc', '']}>
            {tasks.map((t) => (
              <tr key={t.key} className="hover:bg-hover/60">
                <Td className="w-32 text-muted">{t.kind}</Td>
                <Td className="font-medium">{t.title}</Td>
                <Td className="text-muted">{t.meta}</Td>
                <Td className="whitespace-nowrap text-muted">{t.at && when(t.at)}</Td>
                <Td className="w-20 text-right">
                  <Button variant={t.kind === 'Duyệt' ? 'primary' : 'outline'} onClick={() => go(t.to)}>
                    {t.action}
                  </Button>
                </Td>
              </tr>
            ))}
          </Table>
        ) : (
          <Card className="px-4 py-3 text-[13.5px] text-muted">Không có việc nào đang chờ bạn.</Card>
        )}
        {waiting > 0 && (
          <p className="mt-2 text-[13px] text-muted">
            {waiting} đề xuất của bạn đang chờ một trưởng nhóm khác duyệt.
          </p>
        )}
      </Section>

      <QuickAccess />

      {engaging && <EngageDialog onClose={() => setEngaging(false)} />}
    </div>
  )
}

const Decor = () => (
  <svg aria-hidden viewBox="0 0 360 160" className="pointer-events-none absolute top-0 right-0 hidden h-[160px] w-[360px] xl:block">
    <circle cx="70" cy="30" r="7" fill="#d82d8b" opacity=".85" />
    <circle cx="300" cy="44" r="16" fill="#8b3fd9" opacity=".18" />
    <circle cx="150" cy="112" r="9" fill="#ec3d5c" opacity=".7" />
    <path d="M220 20 L268 92 L196 92 Z" fill="none" stroke="#a50064" strokeOpacity=".35" />
    <path d="M232 92 L232 150" stroke="#a50064" strokeOpacity=".25" strokeDasharray="3 4" />
  </svg>
)

function Pulse() {
  const { alerts, crossAlerts, killSwitches } = useConsoleData()
  const go = useNav()
  const me = useStaff()
  const risk = hasRole(me, ['risk_analyst', 'risk_lead'])

  const engaged = killSwitches.data ? killSwitches.data.filter((k) => k.status === 'engaged').length : null
  const globalOff = killSwitches.data
    ? killSwitches.data.some((k) => k.status === 'engaged' && k.scope === 'auto_pay_global')
    : null
  const openAlerts = alerts.data
    ? alerts.data.filter((a) => a.status === 'open' || a.status === 'assigned').length
    : null
  const activeCross = crossAlerts.data
    ? crossAlerts.data.filter((x) => x.status === 'published').length
    : null

  const items: { label: string; value: string | number; to?: Route; alarm?: boolean }[] = [
    {
      label: 'Cảnh báo chưa xử lý',
      value: !risk ? '—' : openAlerts !== null ? openAlerts : alerts.error ? 'Lỗi' : '…',
      to: risk ? { page: 'alerts' } : undefined,
    },
    {
      label: 'Cảnh báo chéo hiệu lực',
      value: !risk ? '—' : activeCross !== null ? activeCross : crossAlerts.error ? 'Lỗi' : '…',
      to: risk ? { page: 'cross' } : undefined,
    },
    {
      label: 'Ngắt khẩn cấp đang bật',
      value: engaged !== null ? engaged : killSwitches.error ? 'Lỗi' : '…',
      to: { page: 'kill' },
      alarm: (engaged ?? 0) > 0,
    },
    {
      label: 'Chế độ tự chi toàn mạng',
      value: globalOff === null ? (killSwitches.error ? 'Lỗi' : '…') : globalOff ? 'Đang tạm dừng' : 'Bình thường',
      alarm: globalOff === true,
    },
  ]

  return (
    <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((i) => {
        const body = (
          <>
            <span className="block text-[12.5px] text-muted">{i.label}</span>
            <span className={i.alarm ? 'mt-1 block text-[22px] font-semibold text-red tabular-nums' : 'mt-1 block text-[22px] font-semibold tabular-nums'}>
              {i.value}
            </span>
          </>
        )
        const cls = 'rounded-xl border border-line bg-surface px-4 py-3 text-left'
        return i.to ? (
          <button type="button" key={i.label} onClick={() => go(i.to!)} className={`${cls} hover:border-ink/25`}>
            {body}
          </button>
        ) : (
          <div key={i.label} className={cls}>{body}</div>
        )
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
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
        {items.map((i) => (
          <button
            type="button"
            key={i.page}
            onClick={() => go({ page: i.page })}
            className="flex items-start gap-3 rounded-xl border border-line bg-surface px-4 py-3.5 text-left hover:border-ink/25 hover:shadow-sm"
          >
            <i.icon size={18} aria-hidden className="mt-0.5 shrink-0 text-muted" />
            <span>
              <span className="block text-[14px] font-medium">{i.label}</span>
              <span className="mt-0.5 block text-[12.5px] leading-snug text-muted">{i.hint}</span>
            </span>
          </button>
        ))}
      </div>
    </Section>
  )
}
