import { useState, type FormEvent } from 'react'
import { cn } from '../lib/cn'
import { pct, vnd, when } from '../lib/format'
import { healthIssues, metricLabel } from '../lib/guide'
import { MANDATE } from '../lib/labels'
import { BotDot, Button, Card, Dialog, PageHead, ReasonDialog, Section, Table, Td, useAct } from '../lib/ui'
import { activeKillSwitch, can, grantTool, patchModelConfig, revokeGrant } from '../sandbox/core'
import type { BotId, HealthLimits, ModelConfig } from '../sandbox/model'
import { useConsole } from '../sandbox/view'
import { useNav, useStaff } from '../Shell'

// ---------- the bot team: seven templates, not stores × bots, with the ones needing a look first ----------
export function Fleet({ id }: { id?: string }) {
  const s = useConsole()
  const [open, setOpen] = useState<BotId | null>((id as BotId) ?? null)
  const rows = s.bots.map((b) => ({ b, m: s.metrics[b.bot_id], issues: healthIssues(s.metrics[b.bot_id], s.health_limits), off: activeKillSwitch('bot', b.bot_id) }))
  rows.sort((x, y) => Number(!!y.off) - Number(!!x.off) || y.issues.length - x.issues.length)
  return (
    <div>
      <PageHead title="Đội bot" sub={`Bảy bot hệ thống chạy cho ${s.tenants.length} cửa hàng. Mỗi dòng gộp mọi cửa hàng; ngưỡng “cần xem” chỉ để hiển thị, không tự tắt bot.`} />
      <Table head={['Bot', 'Phiên bản', 'Lượt 7 ngày', 'Xanh / vàng / đỏ', 'Tình trạng', '']}>
        {rows.map(({ b, m, issues, off }) => (
          <tr key={b.bot_id} data-testid="bot-row">
            <Td><span className="flex items-center gap-2 font-medium"><BotDot id={b.bot_id} />{b.name}</span><span className="block text-[12.5px] text-muted">{b.description}</span></Td>
            <Td className="text-muted">v{b.active_version}</Td>
            <Td className="tabular-nums">{m.jobs.toLocaleString('vi-VN')}</Td>
            <Td className="tabular-nums text-muted">{m.findings_by_severity.green} / {m.findings_by_severity.yellow} / {m.findings_by_severity.red}</Td>
            <Td>
              {off ? <span className="font-medium text-red">Đã ngắt khẩn cấp</span>
                : issues.length ? <span className="text-amber"><span className="font-medium">Cần xem:</span> {issues.map((i) => `${i.label.toLowerCase()} ${pct(i.value)}`).join(', ')}</span>
                : <span className="text-muted">Ổn định</span>}
            </Td>
            <Td className="text-right"><Button onClick={() => setOpen(b.bot_id)}>Chi tiết</Button></Td>
          </tr>
        ))}
      </Table>
      {open && <BotPanel id={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function BotPanel({ id, onClose }: { id: BotId; onClose: () => void }) {
  const s = useConsole()
  const go = useNav()
  const b = s.bots.find((x) => x.bot_id === id)!
  const m = s.metrics[id]
  const off = activeKillSwitch('bot', id)
  const rows: { k: keyof HealthLimits; v: number | null }[] = [{ k: 'timeout_rate', v: m.timeout_rate }, { k: 'invalid_output_rate', v: m.invalid_output_rate }, { k: 'false_alarm_rate', v: m.false_alarm_rate }]
  return (
    <Dialog title={`${b.name} · v${b.active_version}`} onClose={onClose} wide>
      <p className="mt-1 text-[13.5px] text-muted">{b.description}</p>
      <Section title={`Chất lượng ${m.window_days} ngày`}>
        <Table head={['Chỉ số', 'Giá trị', 'Ngưỡng cần xem']}>
          {rows.map(({ k, v }) => (
            <tr key={k}>
              <Td>{metricLabel(k)}</Td>
              <Td className={cn('tabular-nums', v !== null && v > s.health_limits[k] && 'font-medium text-amber')}>{v === null ? 'chưa đo' : pct(v)}</Td>
              <Td className="tabular-nums text-muted">{pct(s.health_limits[k])}</Td>
            </tr>
          ))}
        </Table>
      </Section>
      <Section title="Tool trong manifest">
        <p className="font-mono text-[12.5px]">{b.tools.map((t) => <span key={t} className={cn('mr-3', activeKillSwitch('tool', t) && 'text-red')}>{t}</span>)}</p>
      </Section>
      <Section title="Tắt bot">
        <p className="text-[13.5px]">{off ? <span className="text-red">Đang bị ngắt khẩn cấp: {off.reason}</span> : 'Tắt bot là ngắt khẩn cấp phạm vi bot, do nhóm rủi ro bật. Khi tắt, hóa đơn cần bot này ra vàng, không bao giờ xanh.'}</p>
        <Button className="mt-2" onClick={() => go({ page: 'kill' })}>Xem ngắt khẩn cấp</Button>
      </Section>
    </Dialog>
  )
}

// ---------- stores and their tools ----------
export function Tenants() {
  const s = useConsole()
  const me = useStaff()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const total = s.tools.length
  const list = s.tenants.filter((t) => t.name.toLowerCase().includes(q.toLowerCase()))
  return (
    <div>
      <PageHead title="Cửa hàng và tool" sub={can(me, ['platform_admin']) ? 'Cấp hoặc thu hồi tool cho từng cửa hàng. Thu hồi không xóa cứng; bot của cửa hàng đang dùng tool đó sẽ tắt.' : 'Danh sách cửa hàng (chỉ xem).'}
        right={<input aria-label="Tìm cửa hàng" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm cửa hàng" className="h-8 w-56 rounded-md border border-line bg-surface px-2.5 text-[13.5px] outline-none focus:border-ink/40" />} />
      <Table head={['Cửa hàng', 'Chế độ', 'Tool đang cấp', 'Tham gia', '']}>
        {list.map((t) => {
          const active = s.grants.filter((g) => g.tenant_id === t.tenant_id && g.status === 'active').length
          return (
            <tr key={t.tenant_id}>
              <Td className="font-medium">{t.name}{activeKillSwitch('tenant', t.tenant_id) && <span className="ml-2 text-[12.5px] font-normal text-red">đã ngắt</span>}</Td>
              <Td className="text-muted">{MANDATE[t.mandate_mode]}</Td>
              <Td className={cn('tabular-nums', active < total ? 'text-amber' : 'text-muted')}>{active}/{total}</Td>
              <Td className="text-muted">{when(t.created_at)}</Td>
              <Td className="text-right"><Button onClick={() => setOpen(t.tenant_id)}>Tool</Button></Td>
            </tr>
          )
        })}
      </Table>
      {open && <Grants tenantId={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function Grants({ tenantId, onClose }: { tenantId: string; onClose: () => void }) {
  const s = useConsole()
  const me = useStaff()
  const act = useAct()
  const [revoking, setRevoking] = useState<string | null>(null)
  const admin = can(me, ['platform_admin'])
  return (
    <Dialog title={`Tool của ${s.tenants.find((t) => t.tenant_id === tenantId)?.name}`} onClose={onClose} wide>
      <div className="mt-3 max-h-[60vh] overflow-y-auto">
        <Table head={['Tool', 'Bot dùng', 'Trạng thái', '']}>
          {s.tools.map((tool) => {
            const g = s.grants.find((x) => x.tenant_id === tenantId && x.tool_id === tool.tool_id)
            const on = g?.status === 'active'
            const users = s.bots.filter((b) => b.tools.includes(tool.tool_id)).map((b) => b.name)
            return (
              <tr key={tool.tool_id}>
                <Td className="font-mono text-[12.5px]">{tool.tool_id}{tool.default_provenance === 'untrusted' && <span className="ml-1.5 font-sans text-amber">nguồn ngoài</span>}</Td>
                <Td className="text-[12.5px] text-muted">{users.join(', ') || 'Kế toán trưởng'}</Td>
                <Td className={on ? 'text-muted' : 'text-amber'}>{on ? 'Đang cấp' : `Đã thu hồi${g?.reason ? `: ${g.reason}` : ''}`}</Td>
                <Td className="text-right">{admin && (on
                  ? <Button variant="ghost" onClick={() => setRevoking(g!.grant_id)}>Thu hồi</Button>
                  : <Button onClick={() => act(() => grantTool(me, tenantId, tool.tool_id), `Đã cấp ${tool.tool_id}`)}>Cấp</Button>)}</Td>
              </tr>
            )
          })}
        </Table>
      </div>
      {revoking && (
        <ReasonDialog title="Thu hồi tool" danger confirm="Thu hồi" onClose={() => setRevoking(null)}
          effect={<>Bot của cửa hàng đang dùng tool <b className="font-mono">{s.grants.find((g) => g.grant_id === revoking)?.tool_id}</b> sẽ tắt; hóa đơn cần bot đó ra vàng.</>}
          onConfirm={(r) => act(() => revokeGrant(me, revoking, r), 'Đã thu hồi tool')} />
      )}
    </Dialog>
  )
}

// ---------- models and limits ----------
export function Config() {
  const s = useConsole()
  const me = useStaff()
  return (
    <div>
      <PageHead title="Mô hình và hạn mức" sub="Trần tự chi của nền tảng nạp từ seed (v1 không sửa trên console). Cấu hình mô hình chỉ quản trị nền tảng xem và sửa." />
      <Section title="Trần tự chi toàn nền tảng">
        <Table head={['Hạn mức', 'Giá trị']}>
          <tr><Td>Mỗi hóa đơn</Td><Td className="tabular-nums">{vnd(s.limits.auto_pay_per_invoice_vnd)}</Td></tr>
          <tr><Td>Mỗi ngày, mỗi cửa hàng</Td><Td className="tabular-nums">{vnd(s.limits.auto_pay_per_day_vnd)}</Td></tr>
          <tr><Td>Tự chi toàn mạng</Td><Td>{activeKillSwitch('auto_pay_global', null) ? <span className="text-red">Đang tắt</span> : 'Đang bật'}</Td></tr>
        </Table>
        <p className="mt-2 text-[12.5px] text-muted">Cập nhật {when(s.limits.updated_at)}. Mandate của từng cửa hàng chỉ được chặt hơn trần này.</p>
      </Section>
      {can(me, ['platform_admin']) && s.model_configs.map((m) => <ModelCard key={m.purpose} m={m} />)}
    </div>
  )
}

function ModelCard({ m }: { m: ModelConfig }) {
  const me = useStaff()
  const act = useAct()
  const [edit, setEdit] = useState(false)
  const [draft, setDraft] = useState({ primary_model: m.primary_model, fallback_model: m.fallback_model, max_tokens: String(m.max_tokens), timeout_s: String(m.timeout_s) })
  const save = (e: FormEvent) => {
    e.preventDefault()
    // The ETag read with the form goes back as If-Match, so two admins cannot overwrite each other silently.
    if (act(() => patchModelConfig(me, m.purpose, { ...draft, max_tokens: Number(draft.max_tokens), timeout_s: Number(draft.timeout_s) }, m.etag), 'Đã lưu cấu hình')) setEdit(false)
  }
  const field = 'mt-1 block h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13.5px] outline-none focus:border-ink/40'
  return (
    <Section title={`Mô hình cho ${m.purpose === 'bot' ? 'bot điều tra' : 'tờ trình'}`} right={!edit && <Button onClick={() => setEdit(true)}>Sửa</Button>}>
      {edit ? (
        <Card className="p-4">
          <form onSubmit={save} className="grid grid-cols-2 gap-3 text-[12.5px] font-medium md:grid-cols-4">
            <label>Mô hình chính<input className={field} value={draft.primary_model} onChange={(e) => setDraft({ ...draft, primary_model: e.target.value })} /></label>
            <label>Mô hình dự phòng<input className={field} value={draft.fallback_model} onChange={(e) => setDraft({ ...draft, fallback_model: e.target.value })} /></label>
            <label>Token tối đa<input className={field} inputMode="numeric" value={draft.max_tokens} onChange={(e) => setDraft({ ...draft, max_tokens: e.target.value })} /></label>
            <label>Chờ tối đa (giây)<input className={field} inputMode="numeric" value={draft.timeout_s} onChange={(e) => setDraft({ ...draft, timeout_s: e.target.value })} /></label>
            <div className="col-span-full flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setEdit(false)}>Hủy</Button>
              <Button type="submit" variant="primary">Lưu</Button>
            </div>
          </form>
        </Card>
      ) : (
        <Table head={['Chính', 'Dự phòng', 'Token tối đa', 'Chờ tối đa']}>
          <tr>
            <Td className="font-mono text-[12.5px]">{m.primary_model}</Td>
            <Td className="font-mono text-[12.5px]">{m.fallback_model}</Td>
            <Td className="tabular-nums">{m.max_tokens.toLocaleString('vi-VN')}</Td>
            <Td className="tabular-nums">{m.timeout_s} giây</Td>
          </tr>
        </Table>
      )}
    </Section>
  )
}
