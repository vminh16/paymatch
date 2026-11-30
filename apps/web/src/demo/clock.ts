export const vnTime = (iso: string) => {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(iso))
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? ''
  return { date: `${get('year')}-${get('month')}-${get('day')}`, time: `${get('hour')}:${get('minute')}` }
}
// Next business day (Mon–Fri) 07:00 Vietnam time, from the business clock (never the browser's clock).
export const nextDayAt7 = (iso: string) => {
  const next = new Date(`${vnTime(iso).date}T00:00:00Z`)
  do next.setUTCDate(next.getUTCDate() + 1)
  while (next.getUTCDay() === 0 || next.getUTCDay() === 6)
  return `${next.toISOString().slice(0, 10)}T07:00:00+07:00`
}
