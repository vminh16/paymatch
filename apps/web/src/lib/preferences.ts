import { useSyncExternalStore } from 'react'

// Display preferences live on this device only (localStorage), one set per user. They never reach the server.
export type Theme = 'light' | 'dark' | 'system'
export type AvatarKind = 'initials' | 'icon' | 'photo'
export const AVATAR_ICONS = ['coffee', 'cup', 'croissant', 'store', 'leaf', 'sun', 'star', 'heart'] as const
export type AvatarIcon = (typeof AVATAR_ICONS)[number]

export const ACCENTS = {
  ink: { label: 'Mực', light: '#22141e', dark: '#f1e9ee' },
  pink: { label: 'Hồng', light: '#a50064', dark: '#f27cbf' },
  blue: { label: 'Xanh dương', light: '#1f5fbf', dark: '#82aef2' },
  green: { label: 'Xanh lá', light: '#1f7a4d', dark: '#62cf9b' },
  violet: { label: 'Tím', light: '#5b2fc2', dark: '#ab8ff2' },
} as const
export type AccentId = keyof typeof ACCENTS
export const AVATAR_COLORS = ['#5b2fc2', '#a50064', '#1f5fbf', '#1f7a4d', '#b45309', '#475569'] as const

export type Preferences = {
  theme: Theme
  accent: AccentId
  avatar: { kind: AvatarKind; icon: AvatarIcon; color: string; photo: string | null }
}

// Light MoMo by default, so the app continues the tone of the public pages; dark stays one tap away.
export const DEFAULT_PREFERENCES: Preferences = { theme: 'light', accent: 'pink', avatar: { kind: 'initials', icon: 'coffee', color: AVATAR_COLORS[1], photo: null } }
export const PHOTO_MAX_BYTES = 1024 * 1024

const keyOf = (user_id: string) => `paymatch.prefs.${user_id}`
const listeners = new Set<() => void>()
let version = 0

const oneOf = <T,>(value: unknown, allowed: readonly T[], fallback: T): T => (allowed.includes(value as T) ? (value as T) : fallback)

// Stored JSON is user-editable, so every field is checked and falls back to the default.
export function loadPreferences(user_id: string): Preferences {
  let raw: Partial<Preferences> = {}
  try {
    raw = JSON.parse(localStorage.getItem(keyOf(user_id)) ?? '{}') ?? {}
  } catch {
    raw = {}
  }
  const d = DEFAULT_PREFERENCES
  const a: Partial<Preferences['avatar']> = raw.avatar ?? {}
  return {
    theme: oneOf(raw.theme, ['light', 'dark', 'system'] as const, d.theme),
    accent: oneOf(raw.accent, Object.keys(ACCENTS) as AccentId[], d.accent),
    avatar: {
      kind: oneOf(a.kind, ['initials', 'icon', 'photo'] as const, d.avatar.kind),
      icon: oneOf(a.icon, AVATAR_ICONS, d.avatar.icon),
      color: oneOf(a.color, AVATAR_COLORS, d.avatar.color),
      photo: typeof a.photo === 'string' && a.photo.startsWith('data:image/') ? a.photo : null,
    },
  }
}

// Throws when the browser refuses to store it (quota), so the caller can tell the user.
export function savePreferences(user_id: string, prefs: Preferences) {
  localStorage.setItem(keyOf(user_id), JSON.stringify(prefs))
  version++
  listeners.forEach((fn) => fn())
}

const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}

// Snapshot stays the same object until a save, so effects keyed on it run once per change.
let cache: { key: string; prefs: Preferences } | null = null
function snapshot(user_id: string): Preferences {
  const key = `${user_id}:${version}`
  if (cache?.key !== key) cache = { key, prefs: loadPreferences(user_id) }
  return cache.prefs
}

export const usePreferences = (user_id: string): Preferences => useSyncExternalStore(subscribe, () => snapshot(user_id))

const prefersDark = () => typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches

export function resolvedTheme(theme: Theme): 'light' | 'dark' {
  return theme === 'system' ? (prefersDark() ? 'dark' : 'light') : theme
}

export function applyPreferences(prefs: Preferences, root = document.documentElement) {
  const mode = resolvedTheme(prefs.theme)
  root.classList.toggle('dark', mode === 'dark')
  root.style.setProperty('--color-accent', ACCENTS[prefs.accent][mode])
  root.style.setProperty('--color-on-accent', mode === 'dark' ? '#111214' : '#ffffff')
}

// Re-applies when the OS switches light/dark while the theme follows the system.
export function watchSystemTheme(onChange: () => void) {
  if (typeof window.matchMedia !== 'function') return () => {}
  const mq = window.matchMedia('(prefers-color-scheme: dark)')
  mq.addEventListener('change', onChange)
  return () => mq.removeEventListener('change', onChange)
}
