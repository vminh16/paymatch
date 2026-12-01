import { readSession } from '../lib/session'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Session } from '../api/auth'
import { saveSession } from '../lib/session'
import { nextDayAt7 } from './clock'
import { DemoDock, OPEN_INVOICE_EVENT } from './DemoDock'

const CATALOG = [
  { template_id: 'BRD_01_COFFEE_26M5', title: 'Cà phê hạt 26,5 triệu — đề xuất virtual_card', expected_severity: 'green', expected_reason_codes: ['OK'], channel: 'inbox' },
  { template_id: 'TRAP_01_CARD_MISUSE', title: 'Quẹt thẻ ảo tại merchant lạ', expected_severity: null, expected_reason_codes: [], channel: 'card_swipe' },
  { template_id: 'SCAM_CEO_ZALO_CLONE', title: 'Tin nhắn chat giả danh Chủ chuỗi', expected_severity: null, expected_reason_codes: [], channel: 'chat' },
  { template_id: 'BRD_06_WATER_STORE3_4M2', title: 'Tiền nước Quán 3 bất thường', expected_severity: 'yellow', expected_reason_codes: ['UTILITY_ANOMALY'], channel: 'bill_pay', tenant_id: 'ten_A', tenant_name: 'Chuỗi Lá Xanh' },
  { template_id: 'TRAP_02_CROSS_ALERT_TENANT_B', title: 'Hóa đơn công ty bình phong ở chuỗi thứ hai', expected_severity: 'yellow', expected_reason_codes: [], channel: 'inbox+console', tenant_id: 'ten_B', tenant_name: 'Bếp Phố Xanh' },
]
const INVOICE = { invoice_id: 'inv_new', vendor_name: 'Cà phê Tây Nguyên', number: '00001425', symbol: '1C26TAA', total_vnd: 26_500_000, status: 'investigating', severity: null, reason_codes: [] }
const owner = (role = 'owner'): Session => ({ session_jwt: 'jwt', expires_at: '2999-01-01T00:00:00Z', user: { user_id: 'usr_1', name: 'Lan', role, store_ids: [] } as Session['user'] })
const reply = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status }))

let invoices: unknown[]
let simNow: string
let calls: { url: string; init?: RequestInit }[]
let resetReply: () => Promise<Response>
let sendReply: ((templateId: string) => unknown) | null
let extraInvoices: unknown[]
let meDelay: number
beforeEach(() => {
  sessionStorage.clear()
  reload.mockClear()
  invoices = []
  simNow = '2026-11-26T08:00:00+07:00'
  calls = []
  sendReply = null
  extraInvoices = []
  meDelay = 0
  resetReply = () => reply(200, { reset_at: '2026-11-26T08:00:00+07:00', counts: {} })
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url, init })
    if (url === '/sim/scenario/catalog') return reply(200, CATALOG)
    if (url === '/sim/scenario/clock') return reply(200, { now: simNow })
    if (url === '/sim/scenario/clock:advance') { simNow = JSON.parse(String(init?.body)).to; return reply(200, { now: simNow }) }
    if (url === '/sim/scenario/invoices:send') {
      invoices = [INVOICE]
      if (sendReply) return reply(200, sendReply(JSON.parse(String(init?.body)).template_id))
      return reply(200, { message_id: JSON.parse(String(init?.body)).template_id === 'BRD_06_WATER_STORE3_4M2' ? 'msg_1' : 'msg_never_lands' })
    }
    if (url.startsWith('/m/invoices?source_ref=msg_1&')) return reply(200, { items: invoices, next_cursor: null })
    if (url.startsWith('/m/invoices?source_ref=msg_extra&')) return reply(200, { items: extraInvoices, next_cursor: null })
    if (url.startsWith('/m/invoices?source_ref=')) return reply(200, { items: [], next_cursor: null })
    if (url.startsWith('/m/invoices?')) return reply(200, { items: [{ ...INVOICE, invoice_id: 'inv_unrelated' }], next_cursor: null })
    if (url === '/m/me') return new Promise((r) => setTimeout(r, meDelay)).then(() => reply(200, { tenant: { tenant_id: 'ten_A', name: 'Lá Xanh', tax_id: '1' } }))
    if (url === '/m/demo:reset') return resetReply()
    return reply(404, { code: 'NOT_FOUND' })
  }))
})
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

const reload = vi.fn()
const renderDock = (session: Session | null = owner()) => {
  if (session) saveSession(session)
  const qc = new QueryClient()
  const ui = (s: Session | null) => <StrictMode><QueryClientProvider client={qc}><DemoDock session={s} reload={reload} /></QueryClientProvider></StrictMode>
  const view = render(ui(session))
  fireEvent.click(screen.getByRole('button', { name: 'Bảng điều khiển demo' }))
  return (next: Session | null) => { if (next) saveSession(next); else sessionStorage.clear(); view.rerender(ui(next)) }
}

describe('DemoDock on the real sim-world', () => {
  it('lists only sendable scenarios with readable titles and expected colour, no ids or codes', async () => {
    renderDock()
    expect(await screen.findByText('Cà phê hạt 26,5 triệu — đề xuất Thẻ ảo')).toBeInTheDocument()
    expect(screen.getByText('Tiền nước Quán 3 bất thường')).toBeInTheDocument()
    expect(screen.queryByText(/Quẹt thẻ ảo/)).not.toBeInTheDocument()
    expect(screen.queryByText(/giả danh/)).not.toBeInTheDocument()
    expect(screen.getByText('Kỳ vọng: Xanh')).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/BRD_|TRAP_|UTILITY_ANOMALY|virtual_card/)
    expect(await screen.findByText(/Giờ nghiệp vụ: T5 26\/11 08:00/)).toBeInTheDocument()
  })

  it('sends a scenario, follows it until the invoice lands and opens it', async () => {
    renderDock()
    const opened = vi.fn()
    window.addEventListener(OPEN_INVOICE_EVENT, (e) => opened((e as CustomEvent).detail))
    fireEvent.click(await screen.findByText('Tiền nước Quán 3 bất thường'))
    expect(await screen.findByText(/Đang chờ PayMatch nhận thư/)).toBeInTheDocument()
    expect(calls.find((c) => c.url === '/sim/scenario/invoices:send')?.init?.body).toBe(JSON.stringify({ template_id: 'BRD_06_WATER_STORE3_4M2' }))
    expect(await screen.findByText(/Hóa đơn 00001425 · Cà phê Tây Nguyên · 26\.500\.000đ · Đang điều tra/, {}, { timeout: 4000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Mở hóa đơn' }))
    expect(opened).toHaveBeenCalledWith('inv_new')
  })

  it('says at once when the scenario goes to another chain, without waiting', async () => {
    renderDock()
    await screen.findByText('Tiền nước Quán 3 bất thường')
    await waitFor(() => expect(calls.some((c) => c.url === '/m/me')).toBe(true))
    fireEvent.click(screen.getByText('Hóa đơn công ty bình phong ở chuỗi thứ hai'))
    expect(await screen.findByText('Hóa đơn đã gửi tới chuỗi Bếp Phố Xanh — đăng nhập tài khoản của chuỗi đó để xem.')).toBeInTheDocument()
    expect(calls.some((c) => c.url.startsWith('/m/invoices?'))).toBe(false)
  })

  it('follows every message a scenario sends and stays open until all of them land', async () => {
    sendReply = () => ({ message_id: 'msg_1', extra_message_ids: ['msg_extra'] })
    renderDock()
    fireEvent.click(await screen.findByText('Tiền nước Quán 3 bất thường'))
    expect(await screen.findByText(/Hóa đơn 00001425/, {}, { timeout: 4000 })).toBeInTheDocument()
    invoices = [{ ...INVOICE, status: 'pending_approval', severity: 'yellow' }]
    await new Promise((r) => setTimeout(r, 2500))
    expect(calls.filter((c) => c.url.startsWith('/m/invoices?source_ref=msg_extra&')).length).toBeGreaterThan(1)
    extraInvoices = [{ ...INVOICE, invoice_id: 'inv_extra', number: '00009999', status: 'pending_approval', severity: 'yellow' }]
    expect(await screen.findByText(/Hóa đơn 00009999/, {}, { timeout: 4000 })).toBeInTheDocument()
  }, 15000)

  it('loads the signed-in chain before deciding a scenario went elsewhere', async () => {
    meDelay = 300
    renderDock()
    fireEvent.click(await screen.findByText('Hóa đơn công ty bình phong ở chuỗi thứ hai'))
    expect(await screen.findByText(/Hóa đơn đã gửi tới chuỗi Bếp Phố Xanh/)).toBeInTheDocument()
    expect(calls.some((c) => c.url.startsWith('/m/invoices?'))).toBe(false)
  })

  it('ignores a reset result when the session changed while it ran', async () => {
    let finish!: () => void
    resetReply = () => new Promise((r) => { finish = () => r(new Response(JSON.stringify({ reset_at: 'x', counts: {} }), { status: 200 })) })
    const switchTo = renderDock()
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục dữ liệu demo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }))
    await waitFor(() => expect(calls.some((c) => c.url === '/m/demo:reset')).toBe(true))
    switchTo({ ...owner(), session_jwt: 'jwt-other' })
    expect(screen.queryByRole('button', { name: 'Khôi phục' })).not.toBeInTheDocument() // confirm belonged to the old session
    finish()
    await new Promise((r) => setTimeout(r, 50))
    expect(reload).not.toHaveBeenCalled()
    expect(screen.queryByText(/Đã khôi phục dữ liệu demo/)).not.toBeInTheDocument()
  })

  it('drops progress and stops polling when the session changes', async () => {
    const switchTo = renderDock()
    fireEvent.click(await screen.findByText('Tiền nước Quán 3 bất thường'))
    expect(await screen.findByText(/Đang chờ PayMatch nhận thư/)).toBeInTheDocument()
    switchTo({ ...owner(), session_jwt: 'jwt-other' })
    await waitFor(() => expect(screen.queryByText(/Đang chờ PayMatch nhận thư/)).not.toBeInTheDocument())
    await new Promise((r) => setTimeout(r, 2500))
    expect(calls.some((c) => c.url.startsWith('/m/invoices?source_ref='))).toBe(false)
    expect(screen.queryByText(/Hóa đơn 00001425/)).not.toBeInTheDocument()
  })

  it('advances the business clock to the next business day 07:00 Vietnam time', async () => {
    // 23:30Z on Thu 26/11 is already Fri 27/11 in Vietnam, so the next business day is Mon 30/11.
    expect(nextDayAt7('2026-11-26T23:30:00Z')).toBe('2026-11-30T07:00:00+07:00')
    expect(nextDayAt7('2026-11-27T10:00:00+07:00')).toBe('2026-11-30T07:00:00+07:00')
    expect(nextDayAt7('2026-11-29T10:00:00+07:00')).toBe('2026-11-30T07:00:00+07:00')
    renderDock()
    const next = await screen.findByRole('button', { name: 'Sang ngày tiếp theo' })
    await waitFor(() => expect(next).toBeEnabled())
    fireEvent.click(next)
    expect(await screen.findByText(/Giờ nghiệp vụ: T6 27\/11 07:00/)).toBeInTheDocument()
  })

  it('resets only after confirm, keeps the same key after an unknown outcome and shows which part failed', async () => {
    // A chat draft pointing at an invoice that the reset deletes must not survive the reload.
    sessionStorage.setItem('paymatch.chat-target.usr_x', JSON.stringify({ botId: 'chief-accountant', invoiceId: 'inv_deleted' }))
    sessionStorage.setItem('paymatch.manual.inv_deleted', '{}')
    renderDock()
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục dữ liệu demo' }))
    expect(calls.some((c) => c.url === '/m/demo:reset')).toBe(false)
    resetReply = () => Promise.reject(new TypeError('network'))
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }))
    expect(await screen.findByText(/Chưa rõ đã khôi phục xong chưa/)).toBeInTheDocument()
    resetReply = () => reply(503, { code: 'UPSTREAM_UNAVAILABLE', detail: 'Đã làm trống hộp thư mô phỏng nhưng không đặt lại được cổng thanh toán. Hãy thử lại.' })
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }))
    expect(await screen.findByText(/không đặt lại được cổng thanh toán/)).toBeInTheDocument()
    resetReply = () => reply(200, { reset_at: '2026-11-26T08:00:00+07:00', counts: {} })
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }))
    expect(await screen.findByText(/Đã khôi phục dữ liệu demo/)).toBeInTheDocument()
    expect(reload).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem('paymatch.chat-target.usr_x')).toBeNull()
    expect(sessionStorage.getItem('paymatch.manual.inv_deleted')).toBeNull()
    expect(readSession()).not.toBeNull()
    const keys = calls.filter((c) => c.url === '/m/demo:reset').map((c) => (c.init!.headers as Record<string, string>)['Idempotency-Key'])
    expect(keys).toHaveLength(3)
    expect(new Set(keys).size).toBe(1)
  })

  it('shows reset only to the owner and keeps the cross alert disabled', async () => {
    renderDock(owner('accountant'))
    expect(screen.queryByRole('button', { name: 'Khôi phục dữ liệu demo' })).not.toBeInTheDocument()
    expect(screen.getByText('Đăng nhập bằng vai chủ chuỗi để khôi phục dữ liệu demo.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Làm trong console MoMo/ })).toBeDisabled()
  })

  it('gives up waiting with a clear message when nothing lands, and when investigation runs too long', async () => {
    vi.stubEnv('VITE_DEMO_POLL_MS', '50')
    vi.stubEnv('VITE_DEMO_WAIT_MS', '200')
    vi.stubEnv('VITE_DEMO_INVESTIGATE_MS', '200')
    vi.resetModules()
    const { DemoDock: Fresh } = await import('./DemoDock')
    saveSession(owner())
    const qc = new QueryClient()
    render(<QueryClientProvider client={qc}><Fresh session={owner()} reload={reload} /></QueryClientProvider>)
    fireEvent.click(screen.getByRole('button', { name: 'Bảng điều khiển demo' }))
    fireEvent.click(await screen.findByText('Cà phê hạt 26,5 triệu — đề xuất Thẻ ảo'))
    expect(await screen.findByText(/PayMatch chưa nhận hóa đơn này sau/)).toBeInTheDocument()
    fireEvent.click(screen.getByText('Tiền nước Quán 3 bất thường'))
    expect(await screen.findByText(/Các trợ lý chưa kết luận sau/, {}, { timeout: 2000 })).toBeInTheDocument()
    vi.unstubAllEnvs()
  })

  it('a failed catalog read says so and retries', async () => {
    let fail = true
    const base = vi.mocked(fetch).getMockImplementation()!
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => (url === '/sim/scenario/catalog' && fail ? reply(503, {}) : base(url, init))))
    renderDock(null)
    expect(await screen.findByText(/Không tải được danh sách kịch bản/)).toBeInTheDocument()
    fail = false
    fireEvent.click(screen.getAllByRole('button', { name: 'Thử lại' })[0])
    expect(await screen.findByText('Tiền nước Quán 3 bất thường')).toBeInTheDocument()
  })
})

it('T18 stops watching a collected invoice and explains that analysis waits for the user', async () => {
  sendReply = () => { invoices = [{ ...INVOICE, status: 'new' }]; return { message_id: 'msg_1' } }
  renderDock()
  fireEvent.click(await screen.findByText('Tiền nước Quán 3 bất thường'))
  expect(await screen.findByText(/Hóa đơn 00001425.*Chưa phân tích.*chờ lệnh/, {}, { timeout: 4000 })).toBeInTheDocument()
  expect(screen.queryByText(/các trợ lý đang kiểm tra/)).toBeNull()
  const count = calls.filter((c) => c.url.startsWith('/m/invoices?source_ref=')).length
  await new Promise((resolve) => setTimeout(resolve, 2500))
  expect(calls.filter((c) => c.url.startsWith('/m/invoices?source_ref=')).length).toBe(count)
})
