export const vnd = (n: number | null) => (n === null ? '—' : `${n.toLocaleString('vi-VN')}đ`)

// Relative labels need an explicit business clock; otherwise show the source date in Vietnam.
export function shortTime(iso: string, now?: Date): string {
  const d = new Date(iso)
  if (!Number.isFinite(d.getTime())) return 'Chưa có thời gian cập nhật'
  const day = (x: Date) => Date.parse(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit' }).format(x) + 'T00:00:00Z')
  if (!now) return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit' }).format(d)
  const diffDays = Math.round((day(now) - day(d)) / 86_400_000)
  if (diffDays === 0) return d.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Ho_Chi_Minh' })
  if (diffDays === 1) return 'Hôm qua'
  const localDate = new Date(day(d)).toISOString()
  return `${localDate.slice(8, 10)}/${localDate.slice(5, 7)}`
}

const WEEKDAY = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']
// "T5 26/11" from a LocalDate "2026-11-26".
export function dayLabel(date: string): string {
  const d = new Date(`${date}T00:00:00Z`)
  return `${WEEKDAY[d.getUTCDay()]} ${date.slice(8, 10)}/${date.slice(5, 7)}`
}

// Decimal quantities arrive as strings with up to 6 places; show every significant digit.
export const quantity = (value: string) => Number(value).toLocaleString('vi-VN', { maximumFractionDigits: 6 })

// A timestamp's calendar day in Vietnam time, labelled like dayLabel.
export const orderDay = (iso: string) => dayLabel(new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh' }).format(new Date(iso)))

// "31,6 tr" for chart labels where the full amount would not fit.
export const millions = (n: number) => `${(n / 1_000_000).toLocaleString('vi-VN', { maximumFractionDigits: 1 })} tr`

// Legal-form words every supplier shares; initials skip them so each avatar tells vendors apart.
const LEGAL_FORM = /^(công|ty|cty|tnhh|cp|cổ|phần|mtv|dntn|hộ|kinh|doanh|một|thành|viên)$/i
export const vendorInitials = (name: string) => {
  const words = name.split(/\s+/).filter((w) => /^\p{L}/u.test(w))
  const rest = words.filter((_, i) => !words.slice(0, i + 1).every((x) => LEGAL_FORM.test(x)))
  return (rest.length ? rest : words).slice(0, 2).map((w) => w[0]).join('').toUpperCase()
}
