import { Activity, Bell, Bot, Building2, FileSearch, Home, LogOut, Menu, Network, Power, ScrollText, Search, ShieldAlert, Siren, SlidersHorizontal, Users, type LucideIcon } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from './lib/cn'
import { persona } from './lib/labels'
import { can } from './sandbox/core'
import type { StaffRole, StaffSession } from './sandbox/model'
import { useConsole } from './sandbox/view'

export type Page = 'home' | 'incidents' | 'errors' | 'alerts' | 'cases' | 'cross' | 'kill' | 'evidence' | 'access' | 'fleet' | 'tenants' | 'config'
export type Route = { page: Page; id?: string }

// Each page lists the roles that console-api lets in (console-api.md); a role only sees its own pages.
// hint: one plain sentence for staff new to the terms (shown on hover and on the home page).
type NavItem = { page: Page; label: string; icon: LucideIcon; roles: StaffRole[]; hint: string }
const ALL: StaffRole[] = ['risk_analyst', 'risk_lead', 'support_agent', 'platform_admin']
const RISK: StaffRole[] = ['risk_analyst', 'risk_lead']
export const NAV: { group: string | null; items: NavItem[] }[] = [
  { group: null, items: [{ page: 'home', label: 'Việc của tôi', icon: Home, roles: ALL, hint: 'Mọi việc đang chờ bạn, gấp nhất lên đầu' }] },
  {
    group: 'Sự cố agent',
    items: [
      { page: 'incidents', label: 'Sự cố', icon: Siren, roles: ALL, hint: 'Khi bot hỏng hoặc làm sai: khoanh vùng, khắc phục, kiểm tra lại, rút kinh nghiệm' },
      { page: 'errors', label: 'Lỗi bot', icon: Activity, roles: ['risk_analyst', 'risk_lead', 'platform_admin'], hint: 'Lỗi của bot 24 giờ qua, gộp theo bot và tool' },
    ],
  },
  {
    group: 'Rủi ro',
    items: [
      { page: 'alerts', label: 'Cảnh báo', icon: ShieldAlert, roles: RISK, hint: 'Dấu hiệu gian lận (tài khoản, số điện thoại, thẻ) bị báo ở một hay nhiều cửa hàng' },
      { page: 'cases', label: 'Case', icon: ScrollText, roles: RISK, hint: 'Hồ sơ điều tra gom nhiều cảnh báo; nơi đề xuất chặn cứng' },
      { page: 'cross', label: 'Cảnh báo chéo', icon: Network, roles: RISK, hint: 'Báo một dấu hiệu cho mọi cửa hàng: hóa đơn khớp phải xác minh trước khi trả' },
      { page: 'kill', label: 'Ngắt khẩn cấp', icon: Power, roles: ALL, hint: 'Chặn ngay một dấu hiệu, cửa hàng, bot hoặc tool ở cổng thanh toán' },
    ],
  },
  {
    group: 'Chăm sóc khách hàng',
    items: [
      { page: 'evidence', label: 'Tra bằng chứng', icon: FileSearch, roles: ['support_agent', 'risk_lead'], hint: 'Khách khiếu nại: xem cả chuỗi từ giao dịch tới người duyệt' },
      { page: 'access', label: 'Nhật ký truy cập', icon: Users, roles: ['risk_lead', 'platform_admin'], hint: 'Ai đã xem bằng chứng nào, theo ticket nào' },
    ],
  },
  {
    group: 'Nền tảng',
    items: [
      { page: 'fleet', label: 'Đội bot', icon: Bot, roles: ['platform_admin'], hint: 'Sức khỏe 7 bot trên mọi cửa hàng' },
      { page: 'tenants', label: 'Cửa hàng và tool', icon: Building2, roles: ['platform_admin', 'risk_lead'], hint: 'Cấp hoặc thu hồi dữ liệu (tool) bot được dùng ở từng cửa hàng' },
      { page: 'config', label: 'Mô hình và hạn mức', icon: SlidersHorizontal, roles: ALL, hint: 'Trần tự chi của nền tảng và mô hình AI đang dùng' },
    ],
  },
]
export const allowedPage = (roles: StaffRole[], page: Page) => NAV.some((g) => g.items.some((i) => i.page === page && i.roles.some((r) => roles.includes(r))))
export const navItem = (page: Page) => NAV.flatMap((g) => g.items).find((i) => i.page === page)!

const NAV_KEY = 'paymatch.console.nav'
const NARROW_PX = 1024
const NavCtx = createContext<(r: Route) => void>(() => {})
export const useNav = () => useContext(NavCtx)
const SessionCtx = createContext<StaffSession | null>(null)
export const useStaff = () => useContext(SessionCtx)!.staff

export function Shell({ session, route, onRoute, onSwitch, onSignOut, children }: {
  session: StaffSession
  route: Route
  onRoute: (r: Route) => void
  onSwitch: () => void
  onSignOut: () => void
  children: ReactNode
}) {
  const s = useConsole()
  const me = session.staff
  // Pinned open or a 64px rail; the rail opens over the page while hovered. Remembered per browser.
  // Narrow windows start as a rail so the menu never covers the page.
  const [wide, setWide] = useState(() => (localStorage.getItem(NAV_KEY) ?? (window.innerWidth >= NARROW_PX ? 'open' : 'rail')) === 'open')
  const [peek, setPeek] = useState(false)
  const show = wide || peek
  const toggle = () => { localStorage.setItem(NAV_KEY, wide ? 'rail' : 'open'); setWide(!wide); setPeek(false) }
  const badges: Partial<Record<Page, number>> = {
    alerts: s.alerts.filter((a) => a.status === 'open').length,
    cases: can(me, ['risk_lead']) ? s.case_actions.filter((a) => a.status === 'proposed' && a.maker !== me.staff_id).length : 0,
    kill: s.kill_switches.filter((k) => k.status === 'engaged').length,
    incidents: s.incidents.filter((x) => x.status !== 'closed').length,
  }
  return (
    <SessionCtx.Provider value={session}>
      <NavCtx.Provider value={onRoute}>
        <div className="flex h-full flex-col">
          <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-surface px-3">
            <button aria-label={wide ? 'Thu gọn menu' : 'Mở rộng menu'} onClick={toggle} className="grid size-10 place-items-center rounded-full text-muted hover:bg-hover"><Menu size={20} aria-hidden /></button>
            <button onClick={() => onRoute({ page: 'home' })} className="flex items-center gap-2">
              <span aria-hidden className="grid size-7 place-items-center rounded-lg bg-brand text-[11px] font-bold text-white">PM</span>
              <span className="text-[17px] font-semibold tracking-[-0.01em]">PayMatch <span className="font-normal text-muted">Console</span></span>
            </button>
            <span className="ml-2 hidden items-center gap-2 rounded-full border border-line px-3 py-1.5 text-[13px] lg:flex">
              <span className="size-2 rounded-full bg-green" aria-hidden />Mạng lưới MoMo · {s.tenants.length} cửa hàng · {s.bots.length} bot
            </span>
            <GlobalSearch />
            <button aria-label={`${badges.incidents ?? 0} sự cố đang mở`} onClick={() => onRoute({ page: 'incidents' })} className="relative ml-auto grid size-10 place-items-center rounded-full text-muted hover:bg-hover">
              <Bell size={19} aria-hidden />
              {(badges.incidents ?? 0) > 0 && <span className="absolute top-1.5 right-1.5 grid min-w-4 place-items-center rounded-full bg-red px-1 text-[10.5px] font-semibold text-white">{badges.incidents}</span>}
            </button>
            <AccountMenu session={session} onSwitch={onSwitch} onSignOut={onSignOut} />
          </header>
          <div className="flex min-h-0 flex-1">
            <div className={cn('relative shrink-0 transition-[width] duration-200', wide ? 'w-[248px]' : 'w-[64px]')}>
              <nav aria-label="Console" onMouseEnter={() => !wide && setPeek(true)} onMouseLeave={() => setPeek(false)}
                className={cn('absolute inset-y-0 left-0 z-30 overflow-x-hidden overflow-y-auto border-r border-line bg-surface py-3 transition-[width,box-shadow] duration-200', show ? 'w-[248px]' : 'w-[64px]', peek && !wide && 'shadow-xl')}>
                {NAV.map((g, gi) => {
                  const items = g.items.filter((i) => i.roles.some((r) => me.roles.includes(r)))
                  if (!items.length) return null
                  return (
                    <div key={g.group ?? 'top'} className={cn(gi > 0 && 'mt-2 border-t border-line pt-2')}>
                      {g.group && show && <p className="px-6 pt-1 pb-1.5 text-[11.5px] font-medium tracking-wide whitespace-nowrap text-muted uppercase">{g.group}</p>}
                      <ul>
                        {items.map((i) => {
                          const active = route.page === i.page
                          const n = badges[i.page] ?? 0
                          return (
                            <li key={i.page} className={show ? 'pr-3' : 'px-2'}>
                              <button onClick={() => { onRoute({ page: i.page }); setPeek(false) }} aria-current={active ? 'page' : undefined} title={show ? i.hint : `${i.label}: ${i.hint}`}
                                className={cn('relative flex h-10 w-full items-center gap-3.5 text-[14px] whitespace-nowrap', show ? 'rounded-r-full pl-6' : 'justify-center rounded-lg', active ? 'bg-soft font-medium text-momo' : 'text-ink/85 hover:bg-hover')}>
                                <i.icon size={18} aria-hidden className={cn('shrink-0', !active && 'text-muted')} />
                                {show ? i.label : <span className="sr-only">{i.label}</span>}
                                {n > 0 && (show
                                  ? <span className={cn('ml-auto rounded-full px-1.5 text-[11.5px] font-semibold tabular-nums', i.page === 'kill' || i.page === 'incidents' ? 'bg-red-soft text-red' : 'bg-soft text-momo')}>{n}</span>
                                  : <span aria-hidden className="absolute top-1.5 right-2 size-1.5 rounded-full bg-red" />)}
                              </button>
                            </li>
                          )
                        })}
                      </ul>
                    </div>
                  )
                })}
              </nav>
            </div>
            <main className="min-w-0 flex-1 overflow-y-auto">
              <div className="mx-auto max-w-[1200px] px-8 py-7">{children}</div>
            </main>
          </div>
        </div>
      </NavCtx.Provider>
    </SessionCtx.Provider>
  )
}

// One box for every id the team passes around in chat: incident, alert, case, kill switch, bot, or a page name. "/" focuses it.
function GlobalSearch() {
  const s = useConsole()
  const me = useStaff()
  const go = useNav()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === '/' && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) { e.preventDefault(); box.current?.focus() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const ok = (page: Page) => allowedPage(me.roles, page)
  const all: { label: string; hint: string; to: Route }[] = [
    ...NAV.flatMap((g) => g.items).filter((i) => ok(i.page)).map((i) => ({ label: i.label, hint: 'Trang', to: { page: i.page } })),
    ...(ok('incidents') ? s.incidents.map((x) => ({ label: `${x.incident_id} ${x.title}`, hint: 'Sự cố', to: { page: 'incidents' as Page, id: x.incident_id } })) : []),
    ...(ok('alerts') ? s.alerts.map((x) => ({ label: x.alert_id, hint: 'Cảnh báo', to: { page: 'alerts' as Page, id: x.alert_id } })) : []),
    ...(ok('cases') ? s.cases.map((x) => ({ label: `${x.case_id} ${x.summary}`, hint: 'Case', to: { page: 'cases' as Page, id: x.case_id } })) : []),
    ...(ok('fleet') ? s.bots.map((x) => ({ label: `${x.name} ${x.bot_id}`, hint: 'Bot', to: { page: 'fleet' as Page, id: x.bot_id } })) : []),
  ]
  const hits = q.trim() ? all.filter((x) => x.label.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 7) : []
  const pick = (to: Route) => { go(to); setQ(''); setOpen(false); box.current?.blur() }
  return (
    <div className="relative ml-4 hidden max-w-[560px] flex-1 md:block">
      <label className="flex h-10 items-center gap-2.5 rounded-lg bg-hover px-3.5 focus-within:bg-surface focus-within:shadow-[0_1px_3px_rgba(0,0,0,.15)]">
        <Search size={17} aria-hidden className="text-muted" />
        <input ref={box} value={q} onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 120)}
          onKeyDown={(e) => { if (e.key === 'Enter' && hits[0]) pick(hits[0].to); if (e.key === 'Escape') box.current?.blur() }}
          aria-label="Tìm trong console" placeholder="Tìm (/) sự cố, cảnh báo, case, bot, trang…" className="min-w-0 flex-1 bg-transparent text-[14px] outline-none placeholder:text-muted" />
      </label>
      {open && hits.length > 0 && (
        <ul role="listbox" className="absolute inset-x-0 top-11 z-40 overflow-hidden rounded-lg border border-line bg-surface py-1 shadow-lg">
          {hits.map((h, i) => (
            <li key={i}>
              <button onMouseDown={() => pick(h.to)} className="flex w-full items-center gap-3 px-3.5 py-2 text-left text-[13.5px] hover:bg-hover">
                <span className="w-16 shrink-0 text-[12px] text-muted">{h.hint}</span><span className="truncate">{h.label}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function AccountMenu({ session, onSwitch, onSignOut }: { session: StaffSession; onSwitch: () => void; onSignOut: () => void }) {
  const me = session.staff
  const [open, setOpen] = useState(false)
  const p = persona(me.roles)
  return (
    <div className="relative">
      <button aria-label="Tài khoản" aria-expanded={open} onClick={() => setOpen(!open)} className="grid size-9 place-items-center rounded-full bg-violet text-[13px] font-semibold text-white">{me.name.split(' ').pop()![0]}</button>
      {open && (
        <div className="absolute top-11 right-0 z-40 w-72 rounded-xl border border-line bg-surface p-4 shadow-lg">
          <p className="text-[14.5px] font-semibold">{me.name}</p>
          <p className="text-[13px] text-momo">{p.title}</p>
          <p className="mt-1 text-[12.5px] text-muted">{p.does}</p>
          <div className="mt-3 flex gap-2 border-t border-line pt-3 text-[13px]">
            <button onClick={onSwitch} className="rounded-md px-2.5 py-1.5 hover:bg-hover">Đổi tài khoản</button>
            <button onClick={onSignOut} className="ml-auto flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-muted hover:bg-hover"><LogOut size={14} aria-hidden /> Đăng xuất</button>
          </div>
        </div>
      )}
    </div>
  )
}
