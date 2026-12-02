import { Fragment, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { ConsoleApiError, getPlatformBots, getPlatformGrants, getPlatformMetrics, getPlatformModels, getPlatformPolicies, getPlatformStores, getPlatformTenants, getPlatformTools } from '../api/client'
import type { Loadable } from '../api/store'
import type { PlatformBot, PlatformTenant, PlatformTool } from '../api/platform-types'
import { hasRole } from '../api/types'
import { cn } from '../lib/cn'
import { pct, vnd, when } from '../lib/format'
import { botLabel, toolLabel } from '../lib/labels'
import { Button, Card, Empty, LoadError, Pill } from '../lib/ui'
import { useSession } from '../Shell'

type Section = 'tenants' | 'tools' | 'bots' | 'models' | 'policies'
const TITLES: Record<Section, string> = { tenants: 'Khách hàng', tools: 'Công cụ', bots: 'Trợ lý', models: 'Mô hình', policies: 'Trần nền tảng' }

const DESCRIPTIONS: Record<Section, string> = {
  tenants: 'Xem khách hàng, chế độ ủy quyền và các cửa hàng trực thuộc.',
  tools: 'Xem chức năng của từng công cụ và khách hàng được cấp quyền sử dụng.',
  bots: 'Xem trạng thái hoạt động và chất lượng kết quả của từng trợ lý.',
  models: 'Xem mô hình chính, dự phòng và giới hạn xử lý cho từng mục đích.',
  policies: 'Xem trần tự chi và các ngắt khẩn cấp đang có hiệu lực.',
}
const BOT_DESCRIPTIONS: Record<string, string> = {
  'chief-accountant': 'Điều phối các trợ lý chuyên môn, tổng hợp tờ trình và trả lời có trích dẫn.',
  procurement: 'Đối chiếu đơn giá, quy cách đóng gói và hợp đồng khung.',
  'accounts-payable': 'Đối chiếu đơn đặt hàng, phiếu nhập và hóa đơn; kiểm tra công nợ.',
  'fraud-control': 'Kiểm tra nhà cung cấp, tài khoản nhận tiền và dấu hiệu gian lận.',
  tax: 'Kiểm tra hiệu lực hóa đơn, mã số thuế và điều kiện khấu trừ thuế.',
  'branch-operations': 'Đối chiếu chi phí điện nước với lịch sử và doanh thu cửa hàng.',
  treasury: 'Kiểm tra số dư, hạn mức và đề xuất kênh cùng lịch thanh toán.',
}

function Catalog<T>({ items, selectedId, id, name, summary, onSelect, title, onClose, children }: {
  items: T[]; selectedId?: string; id: (item: T) => string; name: (item: T) => string
  summary: (item: T) => ReactNode; onSelect: (item: T) => void
  title: string; onClose: () => void; children: ReactNode
}) {
  const catalog = useRef<HTMLDivElement | null>(null)
  return <div ref={catalog} className="grid min-w-0 items-start gap-3 lg:grid-cols-2" style={{ '--catalog-rows': items.length } as CSSProperties}>
    {items.map((item) => {
      const selected = id(item) === selectedId
      return <Fragment key={id(item)}>
        <Button aria-label={name(item)} aria-pressed={selected} aria-expanded={selected} aria-controls={selected ? 'platform-detail' : undefined}
          className={cn('h-auto w-full min-w-0 flex-col items-stretch gap-2 whitespace-normal rounded-xl p-4 text-left font-normal focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-momo lg:col-start-1', selected && 'border-momo bg-soft')}
          onClick={() => onSelect(item)}>
          <span className="font-semibold">{name(item)}</span>{summary(item)}
        </Button>
        {selected && <section id="platform-detail" role="region" aria-label={title} className="min-w-0 self-start lg:sticky lg:top-4 lg:col-start-2 lg:row-start-1 lg:row-span-[var(--catalog-rows)]">
          <Card className="min-w-0 p-4"><div className="mb-3 flex items-start justify-between gap-3"><h3 className="min-w-0 font-semibold">{title}</h3><Button className="shrink-0" aria-label="Đóng chi tiết" onClick={() => { catalog.current?.querySelector<HTMLButtonElement>('button[aria-expanded="true"]')?.focus(); onClose() }}>Đóng</Button></div>{children}</Card>
        </section>}
      </Fragment>
    })}
  </div>
}

// The key includes both session and selection. Late results never appear on another item.
function Read<T>({ readKey, load, children }: { readKey: string; load: (signal: AbortSignal) => Promise<T>; children: (data: T) => ReactNode }) {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<Loadable<T> & { key: string }>({ key: '', data: null, loading: true, error: null })
  useEffect(() => {
    const controller = new AbortController()
    setState({ key: readKey, data: null, loading: true, error: null })
    void load(controller.signal).then((data) => {
      if (!controller.signal.aborted) setState({ key: readKey, data, loading: false, error: null })
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setState({ key: readKey, data: null, loading: false, error: error instanceof ConsoleApiError ? error.message : 'Không tải được dữ liệu, vui lòng thử lại.' })
    })
    return () => controller.abort()
    // load is a render closure; readKey contains every value used by it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readKey, attempt])
  if (state.key !== readKey || state.loading) return <p role="status" className="py-6 text-muted">Đang tải dữ liệu…</p>
  if (state.error) return <LoadError message={`Không tải được dữ liệu: ${state.error}`} onRetry={() => setAttempt((n) => n + 1)} />
  return state.data === null ? null : children(state.data)
}

const modeLabel = (mode: PlatformTenant['mandate_mode']) => mode === 'review_only' ? 'Chỉ đối soát' : mode === 'ask_first' ? 'Hỏi trước khi chi' : mode === 'auto_pay' ? 'Tự chi theo ủy quyền' : 'Chưa có ủy quyền'
const cleanDescription = (text: string) => text.replace(/untrusted/gi, 'chưa được xác minh').replace(/trusted/gi, 'đã xác minh').replace(/\bSKU\b/gi, 'mã hàng').replace(/\bFinding\b/g, 'kết luận kiểm tra').replace(/\bPO\b/g, 'đơn đặt hàng').replace(/\b[a-z]+(?:_[a-z0-9]+)+\b/g, 'thông tin nghiệp vụ')
const modelName = (name: string) => name.replace(/gpt/gi, 'GPT').replace(/claude/gi, 'Claude').replace(/gemini/gi, 'Gemini').replace(/[-_/]+/g, ' ')

export function Platform() {
  const { staff_jwt: token, staff } = useSession()
  const [section, setSection] = useState<Section>('tenants')
  const [tenantCursor, setTenantCursor] = useState<string | null>(null)
  const [grantCursor, setGrantCursor] = useState<string | null>(null)
  const [tenant, setTenant] = useState<PlatformTenant | null>(null)
  const [tool, setTool] = useState<PlatformTool | null>(null)
  const [bot, setBot] = useState<PlatformBot | null>(null)
  const admin = hasRole(staff, ['platform_admin'])
  const sections: Section[] = admin ? ['tenants', 'tools', 'bots', 'models', 'policies'] : ['tenants', 'policies']
  const shown = sections.includes(section) ? section : 'tenants'
  return <div className="space-y-5 break-words">
    <div><h1 className="text-2xl font-semibold">Nền tảng</h1><p className="mt-1 text-sm text-muted">Chỉ đọc cấu hình và số liệu hệ thống. Không truy cập nội dung hóa đơn khách hàng.</p></div>
    <div className="flex flex-wrap gap-2" aria-label="Các mục nền tảng">{sections.map((s) => <Button key={s} variant={shown === s ? 'primary' : 'outline'} aria-pressed={shown === s} onClick={() => { setSection(s); setTenant(null); setTool(null); setBot(null); setTenantCursor(null); setGrantCursor(null) }}>{TITLES[s]}</Button>)}</div>
    <div><h2 className="text-lg font-semibold">{TITLES[shown]}</h2><p className="mt-1 text-sm text-muted">{DESCRIPTIONS[shown]}</p></div>
    {shown === 'tenants' && <div className="grid gap-4 lg:grid-cols-2">
      <Read readKey={`${token}:tenants:${tenantCursor}`} load={(signal) => getPlatformTenants(token, signal, tenantCursor)}>{(page) => page.items.length ? <Card><ul className="divide-y divide-line">{page.items.map((t) => <li key={t.tenant_id}><button aria-label={t.name} className="w-full p-4 text-left hover:bg-hover" onClick={() => setTenant(t)}><span className="block font-medium">{t.name}</span><span className="text-sm text-muted">{modeLabel(t.mandate_mode)} · Tham gia {when(t.created_at)}</span></button></li>)}</ul><div className="flex gap-2 p-3">{tenantCursor && <Button onClick={() => { setTenantCursor(null); setTenant(null) }}>Về đầu danh sách</Button>}{page.next_cursor && <Button onClick={() => { setTenantCursor(page.next_cursor); setTenant(null) }}>Trang tiếp</Button>}</div></Card> : <Empty title="Chưa có khách hàng." />}</Read>
      {tenant && <Card className="p-4"><h3 className="mb-3 font-semibold">Cửa hàng của {tenant.name}</h3><Read readKey={`${token}:stores:${tenant.tenant_id}`} load={(signal) => getPlatformStores(token, tenant.tenant_id, signal)}>{(stores) => stores.length ? <ul className="divide-y divide-line">{stores.map((s) => <li key={s.store_id} className="py-3"><p>{s.name}</p><p className="text-sm text-muted">{s.address || 'Chưa có địa chỉ'}</p></li>)}</ul> : <Empty title="Khách hàng chưa có cửa hàng." />}</Read></Card>}
    </div>}
    {shown === 'tools' && <Read readKey={`${token}:tools`} load={(signal) => getPlatformTools(token, signal)}>{(tools) => tools.length ?
      <Catalog items={tools} selectedId={tool?.tool_id} id={(t) => t.tool_id} name={(t) => toolLabel(t.tool_id)}
        summary={(t) => <><span className="text-sm">{cleanDescription(t.description)}</span><span className="text-sm text-muted">{t.granted_tenant_count} khách hàng được cấp quyền</span></>}
        onSelect={(t) => { setTool(t); setGrantCursor(null) }} title={tool ? `Khách hàng sử dụng ${toolLabel(tool.tool_id)}` : ''} onClose={() => setTool(null)}>
        {tool && <Read readKey={`${token}:grants:${tool.tool_id}:${grantCursor}`} load={(signal) => getPlatformGrants(token, tool.tool_id, signal, grantCursor)}>{(page) => page.items.length ? <Read readKey={`${token}:grant-tenants`} load={(signal) => getPlatformTenants(token, signal)}>{(tenants) => <><ul className="divide-y divide-line">{page.items.map((g) => <li key={g.grant_id} className="flex flex-wrap items-center gap-3 py-3"><span>{tenants.items.find((t) => t.tenant_id === g.tenant_id)?.name ?? 'Chuỗi khác'}</span><Pill tone={g.status === 'active' ? 'green' : 'muted'}>{g.status === 'active' ? 'Được sử dụng' : 'Đã ngừng cấp quyền'}</Pill><span className="text-sm text-muted">Từ {when(g.created_at)}</span></li>)}</ul><div className="flex flex-wrap gap-2 pt-3">{grantCursor && <Button onClick={() => setGrantCursor(null)}>Về đầu danh sách</Button>}{page.next_cursor && <Button onClick={() => setGrantCursor(page.next_cursor)}>Trang tiếp</Button>}</div></>}</Read> : <Empty title="Chưa có khách hàng được cấp quyền." />}</Read>}
      </Catalog> : <Empty title="Chưa có công cụ." />}</Read>}
    {shown === 'bots' && <Read readKey={`${token}:bots`} load={(signal) => getPlatformBots(token, signal)}>{(bots) => bots.length ?
      <Catalog items={bots} selectedId={bot?.bot_id} id={(b) => b.bot_id} name={(b) => b.name || botLabel(b.bot_id)}
        summary={(b) => <><span className="text-sm">{BOT_DESCRIPTIONS[b.bot_id] || 'Xem trạng thái và kết quả kiểm tra của trợ lý.'}</span><span className="text-sm">{b.bot_id === 'chief-accountant' && b.active_version === null ? 'Điều phối tích hợp' : b.active_version === null ? 'Chưa có phiên bản hoạt động' : `Phiên bản hoạt động: ${b.active_version}`}</span><span><Pill tone={b.enabled && !b.archived ? 'green' : 'muted'}>{b.archived ? 'Đã lưu trữ' : b.enabled ? 'Đang bật' : 'Đang tắt'}</Pill></span>{b.tenant_bot_count !== null && <span className="text-sm text-muted">{b.tenant_bot_count} trợ lý khách hàng cùng mẫu</span>}</>}
        onSelect={setBot} title={bot ? `Chất lượng ${bot.name || botLabel(bot.bot_id)}` : ''} onClose={() => setBot(null)}>
        {bot && <Read readKey={`${token}:metrics:${bot.bot_id}`} load={(signal) => getPlatformMetrics(token, bot.bot_id, signal)}>{(m) => {
          const total = m.findings_by_severity.green + m.findings_by_severity.yellow + m.findings_by_severity.red
          return <div className="space-y-3 text-sm"><p>Trong {m.window_days} ngày · Nguồn: kết quả điều tra của hệ thống</p><p>{m.jobs} lượt xử lý có kết quả</p><p>Kết luận: {m.findings_by_severity.green} an toàn · {m.findings_by_severity.yellow} cần xác minh · {m.findings_by_severity.red} bị chặn</p>
            {total === 0 ? <p className="text-muted">Chưa đủ dữ liệu để tính tỷ lệ kết luận.</p> : ([['green', 'An toàn', 'bg-green'], ['yellow', 'Cần xác minh', 'bg-amber'], ['red', 'Bị chặn', 'bg-red']] as const).map(([severity, label, color]) => {
              const ratio = m.findings_by_severity[severity] / total
              return <div key={severity}><div className="mb-1 flex justify-between gap-2"><span>{label}</span><span>{pct(ratio)}</span></div><div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={ratio * 100} aria-valuetext={pct(ratio)} className="h-2 overflow-hidden rounded bg-hover"><div className={cn('h-full', color)} style={{ width: `${ratio * 100}%` }} /></div></div>
            })}
            {([['Tỷ lệ quá thời gian', m.timeout_rate], ['Tỷ lệ kết quả sai định dạng', m.invalid_output_rate], ['Tỷ lệ báo nhầm', m.false_alarm_rate]] as const).map(([label, rate]) => <p key={label}>{label}: {rate === null ? 'Chưa đủ dữ liệu' : pct(rate)}</p>)}
          </div>
        }}</Read>}
      </Catalog> : <Empty title="Chưa có trợ lý." />}</Read>}
    {shown === 'models' && <Read readKey={`${token}:models`} load={(signal) => getPlatformModels(token, signal)}>{(models) => models.length ? <div className="grid gap-3 md:grid-cols-2">{models.map((m) => <Card key={m.purpose} className="space-y-2 p-4 text-sm"><h3 className="font-semibold">{m.purpose === 'bot' ? 'Trợ lý điều tra' : 'Tờ trình'}</h3><p>Mô hình chính: {modelName(m.primary_model)}</p><p>Dự phòng: {modelName(m.fallback_model)}</p><p>Giới hạn độ dài: {m.max_tokens.toLocaleString('vi-VN')} đơn vị văn bản</p><p>Thời gian chờ: {m.timeout_s} giây</p></Card>)}</div> : <Empty title="Chưa có cấu hình mô hình." />}</Read>}
    {shown === 'policies' && <Read readKey={`${token}:policies`} load={(signal) => getPlatformPolicies(token, signal)}>{(p) => <Card className="space-y-3 p-4"><p>Tự chi mỗi hóa đơn: <strong className="whitespace-nowrap">{vnd(p.platform_limits.auto_pay_per_invoice_vnd)}</strong></p><p>Tự chi mỗi ngày: <strong className="whitespace-nowrap">{vnd(p.platform_limits.auto_pay_per_day_vnd)}</strong></p><p className="text-sm text-muted">Nguồn: chính sách nền tảng · Cập nhật {when(p.platform_limits.updated_at)}</p><p>{p.kill_switches.length} ngắt khẩn cấp đang bật</p></Card>}</Read>}
  </div>
}
