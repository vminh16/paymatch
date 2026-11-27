import { getState } from '../sandbox/core'

export const vnd = (n: number) => `${n.toLocaleString('vi-VN')}đ`
export const pct = (r: number) => `${(r * 100).toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`

// "09:10" today, "Hôm qua 09:10", or "22/11 09:10", relative to the sandbox day.
export function when(iso: string): string {
  const day = iso.slice(0, 10)
  const time = iso.slice(11, 16)
  const today = getState().today
  if (day === today) return time
  const yesterday = new Date(`${today}T00:00:00Z`)
  yesterday.setUTCDate(yesterday.getUTCDate() - 1)
  if (day === yesterday.toISOString().slice(0, 10)) return `Hôm qua ${time}`
  return `${day.slice(8, 10)}/${day.slice(5, 7)} ${time}`
}
