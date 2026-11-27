import { nowIso } from '../sandbox/core'

export const vnd = (n: number | null) => (n === null ? '—' : `${n.toLocaleString('vi-VN')}đ`)

// "09:14" for today, "Hôm qua" for yesterday, otherwise "dd/mm". "Today" is the server's day (sandbox clock), not the device's.
export function shortTime(iso: string, now = new Date(nowIso())): string {
  const d = new Date(iso)
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diffDays = Math.round((day(now) - day(d)) / 86_400_000)
  if (diffDays === 0) return d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })
  if (diffDays === 1) return 'Hôm qua'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}`
}

const WEEKDAY = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']
// "T5 26/11" from a LocalDate "2026-11-26".
export function dayLabel(date: string): string {
  const d = new Date(`${date}T00:00:00Z`)
  return `${WEEKDAY[d.getUTCDay()]} ${date.slice(8, 10)}/${date.slice(5, 7)}`
}

// "31,6 tr" for chart labels where the full amount would not fit.
export const millions = (n: number) => `${(n / 1_000_000).toLocaleString('vi-VN', { maximumFractionDigits: 1 })} tr`
