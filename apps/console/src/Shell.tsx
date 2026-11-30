import { Home, LogOut, Menu, Network, Power, Search, ShieldAlert, type LucideIcon } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useConsoleData } from './api/store'
import type { StaffRole, StaffSession } from './api/types'
import { cn } from './lib/cn'
import { alertTitle, persona } from './lib/labels'

export type Page = 'home' | 'alerts' | 'cross' | 'kill'
export type Route = { page: Page; id?: string }

// C1-C2 minimal scope (30/11 decision): deferred pages (cases, evidence, access-log, platform, incidents) are hidden.
type NavItem = { page: Page; label: string; icon: LucideIcon; roles: StaffRole[]; hint: string }
const ALL: StaffRole[] = ['risk_analyst', 'risk_lead', 'support_agent', 'platform_admin']
const RISK: StaffRole[] = ['risk_analyst', 'risk_lead']
export const NAV: { group: string | null; items: NavItem[] }[] = [
  { group: null, items: [{ page: 'home', label: 'Việc của tôi', icon: Home, roles: ALL, hint: 'Mọi việc đang chờ bạn, gấp nhất lên đầu' }] },
  {
    group: 'Rủi ro',
    items: [
      { page: 'alerts', label: 'Cảnh báo', icon: ShieldAlert, roles: RISK, hint: 'Dấu hiệu gian lận (tài khoản, số điện thoại, thẻ) bị báo ở một hay nhiều cửa hàng' },
      { page: 'cross', label: 'Cảnh báo chéo', icon: Network, roles: RISK, hint: 'Báo một dấu hiệu cho mọi cửa hàng: hóa đơn khớp phải xác minh trước khi trả' },
      { page: 'kill', label: 'Ngắt khẩn cấp', icon: Power, roles: ALL, hint: 'Chặn ngay một dấu hiệu, cửa hàng, bot hoặc tool ở cổng thanh toán' },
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
export const useSession = () => useContext(SessionCtx)!
export const useStaff = () => useContext(SessionCtx)!.staff

export function Shell({ session, route, onRoute, onSwitch, onSignOut, children }: {
  session: StaffSession
  route: Route
  onRoute: (r: Route) => void
  onSwitch: () => void
  onSignOut: () => void
  children: ReactNode
}) {
  const { alerts, killSwitches } = useConsoleData()
  const me = session.staff
  const [wide, setWide] = useState(() => (localStorage.getItem(NAV_KEY) ?? (window.innerWidth >= NARROW_PX ? 'open' : 'rail')) === 'open')
  const [peek, setPeek] = useState(false)
  const show = wide || peek
  const toggle = () => { localStorage.setItem(NAV_KEY, wide ? 'rail' : 'open'); setWide(!wide); setPeek(false) }

  const badges: Partial<Record<Page, number>> = {
    alerts: alerts.data ? alerts.data.filter((a) => a.status === 'open').length : 0,
    kill: killSwitches.data ? killSwitches.data.filter((k) => k.status === 'engaged').length : 0,
  }

  return (
    <SessionCtx.Provider value={session}>
      <NavCtx.Provider value={onRoute}>
        <div className="flex h-full flex-col">
          <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line bg-surface px-3">
            <button type="button" aria-label={wide ? 'Thu gọn menu' : 'Mở rộng menu'} onClick={toggle} className="grid size-10 place-items-center rounded-full text-muted hover:bg-hover"><Menu size={20} aria-hidden /></button>
            <button type="button" onClick={() => onRoute({ page: 'home' })} className="flex items-center gap-2">
              <span aria-hidden className="grid size-7 place-items-center rounded-lg bg-brand text-[11px] font-bold text-white">PM</span>
              <span className="text-[17px] font-semibold tracking-[-0.01em]">PayMatch <span className="font-normal text-muted">Console</span></span>
            </button>
            <span className="ml-2 hidden items-center gap-2 rounded-full border border-line px-3 py-1.5 text-[13px] lg:flex">
              <span className="size-2 rounded-full bg-green" aria-hidden />Mạng lưới MoMo · Kiểm soát rủi ro
            </span>
            <GlobalSearch />
            <div className="ml-auto">
              <AccountMenu session={session} onSwitch={onSwitch} onSignOut={onSignOut} />
            </div>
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
                              <button type="button" onClick={() => { onRoute({ page: i.page }); setPeek(false) }} aria-current={active ? 'page' : undefined} title={show ? i.hint : `${i.label}: ${i.hint}`}
                                className={cn('relative flex h-10 w-full items-center gap-3.5 text-[14px] whitespace-nowrap', show ? 'rounded-r-full pl-6' : 'justify-center rounded-lg', active ? 'bg-soft font-medium text-momo' : 'text-ink/85 hover:bg-hover')}>
                                <i.icon size={18} aria-hidden className={cn('shrink-0', !active && 'text-muted')} />
                                {show ? i.label : <span className="sr-only">{i.label}</span>}
                                {n > 0 && (show
                                  ? <> <span className={cn('ml-auto rounded-full px-1.5 text-[11.5px] font-semibold tabular-nums', i.page === 'kill' ? 'bg-red-soft text-red' : 'bg-soft text-momo')}>{n}</span></>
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

function GlobalSearch() {
  const { alerts } = useConsoleData()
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
    ...(ok('alerts') && alerts.data ? alerts.data.map((x) => ({ label: alertTitle(x), hint: 'Cảnh báo', to: { page: 'alerts' as Page, id: x.alert_id } })) : []),
  ]
  const hits = q.trim() ? all.filter((x) => x.label.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 7) : []
  const pick = (to: Route) => { go(to); setQ(''); setOpen(false); box.current?.blur() }
  return (
    <div className="relative ml-4 hidden max-w-[560px] flex-1 md:block">
      <label className="flex h-10 items-center gap-2.5 rounded-lg bg-hover px-3.5 focus-within:bg-surface focus-within:shadow-[0_1px_3px_rgba(0,0,0,.15)]">
        <Search size={17} aria-hidden className="text-muted" />
        <input ref={box} value={q} onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 120)}
          onKeyDown={(e) => { if (e.key === 'Enter' && hits[0]) pick(hits[0].to); if (e.key === 'Escape') box.current?.blur() }}
          aria-label="Tìm trong console" placeholder="Tìm (/) cảnh báo, cảnh báo chéo, ngắt khẩn cấp…" className="min-w-0 flex-1 bg-transparent text-[14px] outline-none placeholder:text-muted" />
      </label>
      {open && hits.length > 0 && (
        <ul role="listbox" className="absolute inset-x-0 top-11 z-40 overflow-hidden rounded-lg border border-line bg-surface py-1 shadow-lg">
          {hits.map((h, i) => (
            <li key={i}>
              <button type="button" onMouseDown={() => pick(h.to)} className="flex w-full items-center gap-3 px-3.5 py-2 text-left text-[13.5px] hover:bg-hover">
                <span className="w-20 shrink-0 text-[12px] text-muted">{h.hint}</span><span className="truncate">{h.label}</span>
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
      <button type="button" aria-label="Tài khoản" aria-expanded={open} onClick={() => setOpen(!open)} className="grid size-9 place-items-center rounded-full bg-violet text-[13px] font-semibold text-white">{me.name.split(' ').pop()![0]}</button>
      {open && (
        <div className="absolute top-11 right-0 z-40 w-72 rounded-xl border border-line bg-surface p-4 shadow-lg">
          <p className="text-[14.5px] font-semibold">{me.name}</p>
          <p className="text-[13px] text-momo">{p.title}</p>
          <p className="mt-1 text-[12.5px] text-muted">{p.does}</p>
          <div className="mt-3 flex gap-2 border-t border-line pt-3 text-[13px]">
            <button type="button" onClick={onSwitch} className="rounded-md px-2.5 py-1.5 hover:bg-hover">Đổi tài khoản</button>
            <button type="button" onClick={onSignOut} className="ml-auto flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-muted hover:bg-hover"><LogOut size={14} aria-hidden /> Đăng xuất</button>
          </div>
        </div>
      )}
    </div>
  )
}
