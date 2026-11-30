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
