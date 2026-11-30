import { AnimatePresence, motion } from 'motion/react'
import { BarChart3, Check, Coffee, Croissant, CupSoda, Heart, Leaf, LogOut, Settings, Star, Store, Sun, X, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '../lib/cn'
import {
  ACCENTS, AVATAR_COLORS, AVATAR_ICONS, PHOTO_MAX_BYTES, resolvedTheme, savePreferences, usePreferences,
  type AccentId, type AvatarIcon, type AvatarKind, type Preferences, type Theme,
} from '../lib/preferences'
import { useQuery } from '@tanstack/react-query'
import { getMe, type Session } from '../api/auth'

const ICONS: Record<AvatarIcon, LucideIcon> = { coffee: Coffee, cup: CupSoda, croissant: Croissant, store: Store, leaf: Leaf, sun: Sun, star: Star, heart: Heart }
const ICON_LABEL: Record<AvatarIcon, string> = { coffee: 'Cà phê', cup: 'Ly nước', croissant: 'Bánh', store: 'Cửa hàng', leaf: 'Lá', sun: 'Mặt trời', star: 'Ngôi sao', heart: 'Trái tim' }
export const ROLE_LABEL: Record<Session['user']['role'], string> = { owner: 'Chủ chuỗi', accountant: 'Kế toán', store_manager: 'Quản lý quán' }

const initials = (name: string) => name.trim().split(/\s+/).slice(-2).map((w) => w[0]).join('').toUpperCase()

export function Avatar({ name, prefs, size = 32 }: { name: string; prefs: Preferences; size?: number }) {
  const a = prefs.avatar
  const box = { width: size, height: size }
  if (a.kind === 'photo' && a.photo) return <img src={a.photo} alt="" style={box} className="shrink-0 rounded-full object-cover" />
  const Icon = ICONS[a.icon]
  return (
    <span aria-hidden style={{ ...box, background: a.color, fontSize: size * 0.38 }} className="grid shrink-0 place-items-center rounded-full font-semibold text-white">
      {a.kind === 'icon' ? <Icon size={size * 0.5} strokeWidth={2} /> : initials(name)}
    </span>
  )
}

// Prefetched at sign-in (App.tsx), so this is normally already in the cache.
const useTenant = (session: Session) => useQuery({ queryKey: ['me'], queryFn: () => getMe(session) }).data?.tenant

// ---------- account menu (bottom of the rail) ----------
type MenuProps = { session: Session; onSettings: () => void; onStats: () => void; onSignOut: () => void }

export function AccountMenu({ session, onSettings, onStats, onSignOut }: MenuProps) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const prefs = usePreferences(session.user.user_id)
  const tenant = useTenant(session)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => !root.current?.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  const pick = (fn: () => void) => () => {
    setOpen(false)
    fn()
  }

  return (
    <div ref={root} className="relative mt-2" onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}>
      <button aria-label="Tài khoản" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="grid size-10 place-items-center rounded-xl hover:bg-hover">
        <Avatar name={session.user.name} prefs={prefs} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            role="menu"
            aria-label="Tài khoản"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 6 }}
            transition={{ duration: 0.12 }}
            className="absolute bottom-0 left-12 z-40 w-64 rounded-2xl border border-line bg-surface p-1.5 shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]"
          >
            <div className="flex items-center gap-3 px-2.5 pt-2 pb-3">
              <Avatar name={session.user.name} prefs={prefs} size={38} />
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{session.user.name}</span>
                <span className="block truncate text-xs text-muted">{ROLE_LABEL[session.user.role]} · {tenant?.name}</span>
              </span>
            </div>
            <MenuItem icon={Settings} onClick={pick(onSettings)}>Cài đặt</MenuItem>
            {session.user.role !== 'store_manager' && <MenuItem icon={BarChart3} onClick={pick(onStats)}>Thống kê chi tiêu</MenuItem>}
            <div className="my-1 border-t border-line" />
            <MenuItem icon={LogOut} onClick={pick(onSignOut)}>Đăng xuất</MenuItem>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

function MenuItem({ icon: Icon, onClick, children }: { icon: LucideIcon; onClick: () => void; children: ReactNode }) {
  return (
    <button role="menuitem" onClick={onClick} className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-hover">
      <Icon size={16} className="text-muted" aria-hidden />
      {children}
    </button>
  )
}

// ---------- settings ----------
const THEMES: { id: Theme; label: string }[] = [{ id: 'light', label: 'Sáng' }, { id: 'dark', label: 'Tối' }, { id: 'system', label: 'Theo máy' }]
const KINDS: { id: AvatarKind; label: string }[] = [{ id: 'initials', label: 'Chữ cái' }, { id: 'icon', label: 'Biểu tượng' }, { id: 'photo', label: 'Ảnh' }]
const PHOTO_TYPES = ['image/png', 'image/jpeg', 'image/webp']

export function SettingsDialog({ session, onClose }: { session: Session; onClose: () => void }) {
  const user = session.user
  const prefs = usePreferences(user.user_id)
  const tenant = useTenant(session)
  const [error, setError] = useState<string | null>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => closeRef.current?.focus(), [])

  const save = (next: Preferences) => {
    try {
      savePreferences(user.user_id, next)
      setError(null)
    } catch {
      setError('Trình duyệt không lưu được thay đổi này. Thử ảnh nhỏ hơn.')
    }
  }
  const setAvatar = (patch: Partial<Preferences['avatar']>) => save({ ...prefs, avatar: { ...prefs.avatar, ...patch } })

  const upload = (file: File | undefined) => {
    if (!file) return
    if (!PHOTO_TYPES.includes(file.type)) return setError('Chỉ nhận ảnh PNG, JPG hoặc WebP.')
    if (file.size > PHOTO_MAX_BYTES) return setError('Ảnh lớn hơn 1 MB.')
    const reader = new FileReader()
    reader.onload = () => setAvatar({ kind: 'photo', photo: String(reader.result) })
    reader.readAsDataURL(file)
  }

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        initial={{ opacity: 0, scale: 0.98 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.14 }}
        onKeyDown={(e) => e.key === 'Escape' && onClose()}
        className="flex max-h-full w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-line bg-surface"
      >
        <header className="flex items-center px-5 pt-4 pb-2">
          <h2 id="settings-title" className="text-[17px] font-semibold tracking-tight">Cài đặt</h2>
          <button ref={closeRef} aria-label="Đóng cài đặt" onClick={onClose} className="ml-auto grid size-9 place-items-center rounded-lg text-muted hover:bg-hover hover:text-ink">
            <X size={17} aria-hidden />
          </button>
        </header>
        <div className="space-y-6 overflow-y-auto px-5 pt-2 pb-6">
          <Group title="Tài khoản">
            <div className="flex items-center gap-3">
              <Avatar name={user.name} prefs={prefs} size={48} />
              <div className="min-w-0 text-sm">
                <p className="font-medium">{user.name}</p>
                <p className="text-muted">{ROLE_LABEL[user.role]} · {tenant?.name}</p>
                <p className="text-muted">MST {tenant?.tax_id}</p>
              </div>
            </div>
            <p className="mt-2 text-xs text-muted">Tên và vai trò lấy từ tài khoản MoMo Doanh Nghiệp, đổi ở MoMo.</p>
          </Group>

          <Group title="Ảnh đại diện">
            <Choices name="avatar-kind" label="Kiểu ảnh đại diện" options={KINDS} value={prefs.avatar.kind} onChange={(kind) => setAvatar({ kind })} />
            {prefs.avatar.kind === 'icon' && (
              <fieldset className="mt-3 flex flex-wrap gap-2">
                <legend className="sr-only">Biểu tượng</legend>
                {AVATAR_ICONS.map((id) => {
                  const Icon = ICONS[id]
                  return (
                    <label key={id} className={cn('relative grid size-10 cursor-pointer place-items-center rounded-xl border border-line hover:bg-hover has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30', prefs.avatar.icon === id && 'border-ink bg-hover')}>
                      <input type="radio" name="avatar-icon" value={id} checked={prefs.avatar.icon === id} onChange={() => setAvatar({ icon: id })} className="sr-only" />
                      <Icon size={18} aria-hidden />
                      <span className="sr-only">{ICON_LABEL[id]}</span>
                    </label>
                  )
                })}
              </fieldset>
            )}
            {prefs.avatar.kind !== 'photo' && (
              <Swatches name="avatar-color" label="Màu nền ảnh đại diện" colors={AVATAR_COLORS.map((c, i) => ({ id: c, color: c, label: `Màu ${i + 1}` }))} value={prefs.avatar.color} onChange={(color) => setAvatar({ color })} />
            )}
            {prefs.avatar.kind === 'photo' && (
              <div className="mt-3 flex items-center gap-2">
                <label className="cursor-pointer rounded-lg border border-line px-3 py-1.5 text-sm hover:bg-hover has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30">
                  {prefs.avatar.photo ? 'Đổi ảnh' : 'Chọn ảnh'}
                  <input type="file" accept={PHOTO_TYPES.join(',')} onChange={(e) => upload(e.target.files?.[0])} className="sr-only" />
                </label>
                {prefs.avatar.photo && <button onClick={() => setAvatar({ photo: null, kind: 'initials' })} className="rounded-lg px-3 py-1.5 text-sm text-muted hover:bg-hover">Bỏ ảnh</button>}
                <span className="text-xs text-muted">PNG, JPG, WebP, tối đa 1 MB. Chỉ lưu trên máy này.</span>
              </div>
            )}
          </Group>

          <Group title="Giao diện">
            <Choices name="theme" label="Chủ đề" options={THEMES} value={prefs.theme} onChange={(theme) => save({ ...prefs, theme })} />
            <Swatches
              name="accent"
              label="Màu nhấn"
              colors={(Object.keys(ACCENTS) as AccentId[]).map((id) => ({ id, color: ACCENTS[id][resolvedTheme(prefs.theme)], label: ACCENTS[id].label }))}
              checkColor="var(--color-on-accent)"
              value={prefs.accent}
              onChange={(accent) => save({ ...prefs, accent })}
              showLabel
            />
          </Group>
          {error && <p role="alert" className="text-sm text-red">{error}</p>}
        </div>
      </motion.div>
    </div>
  )
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-medium text-muted">{title}</h3>
      {children}
    </section>
  )
}

function Choices<T extends string>({ name, label, options, value, onChange }: { name: string; label: string; options: { id: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <fieldset className="inline-flex rounded-xl bg-ground p-1">
      <legend className="sr-only">{label}</legend>
      {options.map((o) => (
        <label key={o.id} className={cn('relative cursor-pointer rounded-lg px-3 py-1.5 text-sm text-muted has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30', value === o.id && 'bg-surface font-medium text-ink shadow-sm')}>
          <input type="radio" name={name} value={o.id} checked={value === o.id} onChange={() => onChange(o.id)} className="sr-only" />
          {o.label}
        </label>
      ))}
    </fieldset>
  )
}

function Swatches<T extends string>({ name, label, colors, value, onChange, showLabel, checkColor = '#ffffff' }: { name: string; label: string; colors: { id: T; color: string; label: string }[]; value: T; onChange: (v: T) => void; showLabel?: boolean; checkColor?: string }) {
  return (
    <fieldset className="mt-3">
      <legend className={cn(showLabel ? 'mb-2 text-sm' : 'sr-only')}>{label}</legend>
      <div className="flex flex-wrap gap-2">
        {colors.map((c) => (
          <label key={c.id} title={c.label} className="relative grid size-8 cursor-pointer place-items-center rounded-full has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/40 has-[:focus-visible]:ring-offset-2" style={{ background: c.color }}>
            <input type="radio" name={name} value={c.id} checked={value === c.id} onChange={() => onChange(c.id)} className="sr-only" />
            {value === c.id && <Check size={15} strokeWidth={3} style={{ color: checkColor }} aria-hidden />}
            <span className="sr-only">{c.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}
