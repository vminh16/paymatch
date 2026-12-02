export const vnd = (n: number) => `${n.toLocaleString('vi-VN')}đ`
export const pct = (r: number) => `${(r * 100).toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`

const VN_TZ = 'Asia/Ho_Chi_Minh'

const TIME_FMT = new Intl.DateTimeFormat('vi-VN', {
  timeZone: VN_TZ,
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

const DATE_TIME_FMT = new Intl.DateTimeFormat('vi-VN', {
  timeZone: VN_TZ,
  day: '2-digit',
  month: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})

const DAY_FMT = new Intl.DateTimeFormat('en-CA', {
  timeZone: VN_TZ,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

const FULL_DATE_TIME_FMT = new Intl.DateTimeFormat('vi-VN', {
  timeZone: VN_TZ,
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

// Formats ISO timestamps in Vietnam time (Asia/Ho_Chi_Minh).
export function when(iso: string): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const now = new Date()
  const dayStr = DAY_FMT.format(date)
  const todayStr = DAY_FMT.format(now)
  if (dayStr === todayStr) return TIME_FMT.format(date)
  const yesterday = new Date(now.getTime() - 24 * 60 * 60 * 1000)
  if (dayStr === DAY_FMT.format(yesterday)) return `Hôm qua ${TIME_FMT.format(date)}`
  return DATE_TIME_FMT.format(date)
}

export function whenFull(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return FULL_DATE_TIME_FMT.format(date)
}

export function durationMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const secs = ms / 1000
  if (secs < 60) return `${secs.toLocaleString('vi-VN', { maximumFractionDigits: 1 })} giây`
  const mins = Math.floor(secs / 60)
  const rem = Math.round(secs % 60)
  return rem > 0 ? `${mins} phút ${rem} giây` : `${mins} phút`
}
