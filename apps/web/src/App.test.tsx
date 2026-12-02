import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { INVOICES } from './test/api-fixtures'

// Stand-in for sim-world identity + merchant-api auth, shaped like contracts/openapi.
const ACCOUNTS = [
  { user_id: 'usr_lan', name: 'Nguyễn Thị Lan', role: 'owner', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000001', password: 'demo1234' },
  { user_id: 'usr_trang', name: 'Trần Thu Trang', role: 'accountant', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000002', password: 'demo1234' },
  { user_id: 'usr_long', name: 'Vũ Thành Long', role: 'store_manager', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000019', password: 'demo1234' },
]
const reply = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status }))
function fakeBackend(url: string, init?: RequestInit) {
  if (url === '/m/invoices:upload' && init?.method === 'POST' && init.body instanceof FormData) {
    return reply(202, { invoice_id: 'inv_uploaded', job_id: 'job_uploaded', status: 'investigating' })
  }
  if (url === '/m/invoices/inv_uploaded') return reply(200, {...INVOICES.inv_cups_0412.invoice, invoice_id:'inv_uploaded', reason_codes:['NON_XML_SOURCE'], total_vnd:null, etag:'"v1"', document:{...INVOICES.inv_cups_0412.invoice.document,format:'pdf'}})
  if (url === '/m/invoices/inv_uploaded/findings' || url === '/m/invoices/inv_uploaded/jobs') return reply(200, [])
  if (url === '/m/invoices/inv_uploaded/document') return Promise.resolve(new Response('%PDF-file',{headers:{'Content-Type':'application/pdf'}}))
  const body = init?.body ? JSON.parse(String(init.body)) : {}
  if (url === '/sim/identity/demo-accounts') return reply(200, { accounts: ACCOUNTS })
  if (url === '/sim/identity/merchant-logins') {
    const a = ACCOUNTS.find((x) => x.phone === body.phone && x.password === body.password)
    return a ? reply(200, { momo_token: `mt.${a.user_id}` }) : reply(401, { code: 'UNAUTHENTICATED' })
  }
  if (url === '/m/auth/session') {
    const a = ACCOUNTS.find((x) => body.momo_token === `mt.${x.user_id}`)!
    return reply(201, { session_jwt: `jwt.${a.user_id}`, expires_at: '2999-01-01T00:00:00Z', user: { user_id: a.user_id, name: a.name, role: a.role, store_ids: [] } })
  }
  if (url.startsWith('/m/conversations?')) return reply(200, { items: [], next_cursor: null })
  if (url === '/m/conversations' && init?.method === 'POST') return reply(201, { conversation_id: 'con_uploaded' })
  if (url === '/m/conversations/con_uploaded') return reply(200, { conversation_id: 'con_uploaded', context: { invoice_id: 'inv_uploaded' }, status: 'open', messages: [] })
  if (url === '/m/business-clock') return reply(200, {today:'2026-11-26',now:'2026-11-26T08:00:00Z',money_max_range_days:366})
  if (url === '/m/digest' || url.startsWith('/m/digest?')) return reply(200, {
    date: '2026-11-26', as_of: '2026-11-26T08:00:00+07:00',
    new_today: { count: 0, total_vnd: 0 },
    new_by_source: [], by_severity: [],
    auto_paid_today: { count: 0, total_vnd: 0 }, auto_paid_payments: [],
    blocked: { count: 0, total_vnd: 0 }, blocked_invoices: [],
    awaiting_approval: { count: 0, total_vnd: 0 }, awaiting_approval_invoices: [],
    bulk_eligible: { count: 0, total_vnd: 0 }, bulk_eligible_invoice_ids: [],
    approval_guidance: 'Không có hóa đơn chờ duyệt.',
    can_approve: true, can_bulk_approve: false,
    due_vs_balance: { window_days: 7, from: '2026-11-26', to: '2026-12-02', due: { count: 0, total_vnd: 0 }, undated: { count: 0, total_vnd: 0 }, wallet_balance_vnd: 50000000, wallet_as_of: '2026-11-26T08:00:00+07:00', remaining_vnd: 50000000, sufficient: true, days: [] },
    summary_lines: [], scope_note: 'Ngày 26/11/2026.', suggested_actions: [],
  })
  if (url === '/m/bots') return reply(200, [])
  if (url === '/m/me') return reply(200, { tenant: { tenant_id: 'ten_x', name: 'CÔNG TY TNHH CHUỖI LÁ XANH', tax_id: '0999000001' } })
  return reply(404, { code: 'NOT_FOUND' })
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  vi.stubGlobal('fetch', vi.fn(fakeBackend))
})
afterEach(() => vi.unstubAllGlobals())

const renderApp = () => render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)

describe('account', () => {
  it('opens the invoice the demo dock points at, in the signed-in workspace', async () => {
    renderApp()
    fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
    expect(await screen.findByRole('navigation', { name: 'Điều hướng chính' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Hỏi Kế toán trưởng về hóa đơn này' })).not.toBeInTheDocument()
    window.dispatchEvent(new CustomEvent('paymatch.open-invoice', { detail: 'inv_uploaded' }))
    expect(await screen.findByRole('button', { name: 'Hỏi Kế toán trưởng về hóa đơn này' })).toBeInTheDocument()
  })

  it('signs in, changes theme and accent in settings, then signs out', async () => {
    renderApp()
    fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
    expect(await screen.findByRole('navigation', { name: 'Điều hướng chính' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Cài đặt' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Tối' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Hồng' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(document.documentElement.style.getPropertyValue('--color-accent')).toBe('#f27cbf')
    fireEvent.click(screen.getByRole('button', { name: 'Đóng cài đặt' }))

    fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
    sessionStorage.setItem('paymatch.manual.usr_lan.inv_test', 'private invoice fields')
    sessionStorage.setItem('unrelated', 'keep')
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }))
    expect(sessionStorage.getItem('paymatch.manual.usr_lan.inv_test')).toBeNull()
    expect(sessionStorage.getItem('unrelated')).toBe('keep')
    expect(await screen.findByRole('heading', { level: 1, name: /Check every invoice/i })).toBeInTheDocument()
    expect(sessionStorage.getItem('paymatch.session')).toBeNull()
  })
})

describe('landing', () => {
  it('is English by default and switches to Vietnamese', () => {
    renderApp()
    expect(document.documentElement.lang).toBe('en')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Check every invoice')
    fireEvent.click(screen.getAllByRole('radio', { name: 'Tiếng Việt' })[0])
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Kiểm từng hóa đơn')
    expect(document.documentElement.lang).toBe('vi')
    expect(localStorage.getItem('paymatch.lang')).toBe('vi')
  })

  it('sign-in checks phone and password, offers sample accounts, and the console only as a separate app', async () => {
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Sign in to PayMatch' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Phone number'), { target: { value: '0901000002' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'nope' } })
    fireEvent.click(within(screen.getByRole('main')).getByRole('button', { name: /^Sign in$/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong phone number or password')
    expect(screen.getAllByRole('button', { name: /^Sign in as / })).toHaveLength(3)

    fireEvent.click(screen.getByRole('radio', { name: /MoMo console/ }))
    expect(screen.getByText(/not part of this build/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Back/ }))
    expect(await screen.findByRole('heading', { level: 1, name: /Check every invoice/ })).toBeInTheDocument()
  })

  it('the form signs in with a seeded phone and password', async () => {
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    fireEvent.change(await screen.findByLabelText('Phone number'), { target: { value: '0901000002' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'demo1234' } })
    fireEvent.click(within(screen.getByRole('main')).getByRole('button', { name: /^Sign in$/ }))
    expect(await screen.findByRole('navigation', { name: 'Điều hướng chính' })).toBeInTheDocument()
    expect(JSON.parse(sessionStorage.getItem('paymatch.session')!).user.role).toBe('accountant')
  })
})

it('opens a conversation with a note after the backend accepts the invoice', async () => {
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }))
  fireEvent.click(screen.getByRole('button', { name: /1C26TSV_00005511\.xml/ }))

  expect(await screen.findByText(/Tải lên 1C26TSV_00005511.xml.*Chỉ hiển thị/)).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/m/invoices:upload', expect.objectContaining({
    body: expect.any(FormData),
    method: 'POST',
  }))
})

it.each(ACCOUNTS)('offers composer upload only when allowed for $role', async (account) => {
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: `Sign in as ${account.name}` }))
  await screen.findByRole('navigation', { name: 'Điều hướng chính' })
  expect(screen.getByRole('textbox', { name: /Nhắn/ })).toBeEnabled()
  if (account.role === 'store_manager') {
    expect(screen.queryByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' })).toBeNull()
    expect(screen.queryByText(/1C26TSV_00005511/)).toBeNull()
  } else {
    fireEvent.click(screen.getByRole('button', { name: 'Tải hóa đơn XML, PDF hoặc ảnh' }))
    expect(screen.getByRole('button', { name: /1C26TSV_00005511/ })).toBeEnabled()
  }
})

// The merchant app talks to /m and /sim only; console endpoints belong to the separate console app.
describe('boundary', () => {
  it('no merchant source file references the console API', () => {
    const files = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    expect(Object.keys(files).length).toBeGreaterThan(20)
    expect(Object.entries(files).filter(([, src]) => src.includes('/console/')).map(([f]) => f)).toEqual([])
  })
})

it('starts with a fresh chat and keeps text after an uncertain send until a reread allows the same-key retry', async () => {
  const posts: RequestInit[] = []
  let reads = 0
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/m/conversations' && init?.method === 'POST') return reply(201, { conversation_id: 'con_real' })
    if (url === '/m/conversations/con_real/messages') {
      posts.push(init!)
      return posts.length === 1 ? Promise.reject(new TypeError('offline')) : reply(202, { message_id: 'msg', reply_message_id: 'r', job_id: 'j' })
    }
    if (url === '/m/conversations/con_real') { reads++; return reply(200, { conversation_id: 'con_real', context: null, title: 'Thử', status: 'open', messages: [] }) }
    if (url.startsWith('/m/conversations?')) return reply(200, { items: [], next_cursor: null })
    return fakeBackend(url, init)
  }))
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Thử câu hỏi' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/Chưa rõ/)
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Thử câu hỏi')
  await screen.findByRole('button', { name: 'Gửi' })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await vi.waitFor(() => expect(posts).toHaveLength(2))
  expect(reads).toBeGreaterThan(0)
  expect((posts[0].headers as Record<string, string>)['Idempotency-Key']).toBe((posts[1].headers as Record<string, string>)['Idempotency-Key'])
  expect(vi.mocked(fetch).mock.calls.some(([url]) => /conv_cups|inv_cups_0412/.test(String(url)))).toBe(false)
})

it('T10c5 expires on a send 401 and restores only the same user’s question and retry key', async () => {
  const posts: RequestInit[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/m/conversations/con_uploaded/messages') {
      posts.push(init!)
      return reply(401, { code: 'TOKEN_EXPIRED' })
    }
    return fakeBackend(url, init)
  }))
  renderApp()
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: 'Câu hỏi riêng tư' } })
  sessionStorage.setItem('paymatch.manual.usr_lan.inv_test', 'keep through expiry')
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Phiên đăng nhập đã hết hạn')
  expect(sessionStorage.getItem('paymatch.manual.usr_lan.inv_test')).toBe('keep through expiry')
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Câu hỏi riêng tư')
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Gửi' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await screen.findByRole('button', { name: 'Sign in as Trần Thu Trang' })
  expect(posts).toHaveLength(2)
  expect((posts[1].headers as Record<string, string>)['Idempotency-Key']).toBe((posts[0].headers as Record<string, string>)['Idempotency-Key'])
  fireEvent.click(screen.getByRole('button', { name: 'Sign in as Trần Thu Trang' }))
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('')
  fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
  fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }))
  // Explicit sign-out clears every user's recovery data.
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('')
})

it.each(['clock', 'query', 'SSE'])('T10c5 detects expiry from %s while open and keeps unsent typing', async (source) => {
  const account = ACCOUNTS[0]
  sessionStorage.setItem('paymatch.session', JSON.stringify({ session_jwt: 'old-jwt', expires_at: '2099-01-01', user: { ...account, store_ids: [] } }))
  let failReads = false
  let expireStream!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/m/events') return new Promise<Response>((resolve) => { expireStream = resolve })
    if (failReads && url.startsWith('/m/conversations?')) return reply(401, { code: 'TOKEN_EXPIRED' })
    return fakeBackend(url, init)
  }))
  renderApp()
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: 'Chưa gửi' } })
  sessionStorage.setItem('paymatch.manual.usr_lan.inv_test', 'keep through expiry')
  if (source === 'clock') {
    const now = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2100-01-01'))
    fireEvent(window, new Event('focus'))
    now.mockRestore()
  } else if (source === 'query') {
    failReads = true
    fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  } else {
    await vi.waitFor(() => expect(expireStream).toBeDefined())
    expireStream(new Response('{}', { status: 401 }))
  }
  expect(await screen.findByRole('alert')).toHaveTextContent('Phiên đăng nhập đã hết hạn')
  expect(sessionStorage.getItem('paymatch.manual.usr_lan.inv_test')).toBe('keep through expiry')
  failReads = false
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Chưa gửi')
})

it('opens the selected statistics period as an unsent chief accountant question', async () => {
  const fetch = vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/statistics?') ? reply(200, {
    total_vnd: 0, gate_total_vnd: 0, prior_payables_total_vnd: 0, scope_note: 'Theo ngày trả.',
    by_vendor: [], by_day: [], rejected: { count: 0, total_vnd: 0 }, rejected_invoices: [], payments: [], pending: { count: 0, total_vnd: 0 }, blocked: { count: 0, total_vnd: 0 }, pending_invoices: [], blocked_invoices: [],
  }) : fakeBackend(url, init))
  vi.stubGlobal('fetch', fetch)
  sessionStorage.setItem('paymatch.session', JSON.stringify({ session_jwt: 'jwt', expires_at: '2999-01-01', user: { user_id: 'usr_lan', name: 'Lan', role: 'owner', store_ids: [] } }))
  renderApp()
  fireEvent.click(await screen.findByRole('button', { name: 'Tài khoản' }))
  fireEvent.click(screen.getByRole('menuitem', { name: 'Thống kê chi tiêu' }))
  fireEvent.change(await screen.findByLabelText('Từ ngày'), { target: { value: '2026-01-02' } })
  fireEvent.change(screen.getByLabelText('Đến ngày'), { target: { value: '2026-02-03' } })
  fireEvent.click(await screen.findByRole('button', { name: 'Nhờ trợ lý nhận xét' }))
  expect((screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' }) as HTMLTextAreaElement).value).toContain('02/01/2026 đến 03/02/2026')
  expect(fetch.mock.calls.some(([url, init]) => url === '/m/reports' || url === '/m/conversations' && init?.method === 'POST')).toBe(false)
})

it('opens a spending citation in the statistics pane for its original period', async () => {
  const fetch = vi.fn((url: string, init?: RequestInit) => url === '/m/conversations/con_citation' ? reply(200, {
    conversation_id: 'con_citation', context: null, status: 'open', messages: [{
      message_id: 'reply_citation', role: 'assistant', text: 'Đã chi 17.300đ.', status: 'completed',
      created_at: '2026-11-26T08:00:00+07:00', tables: [], proposed_actions: [], unverified_values: [], job_id: 'job_citation',
      citations: [{ tool_call_id: 'tcl_citation', values: ['17.300đ'], source: {
        label: 'Theo thống kê chi tiêu', open: { kind: 'stats', from: '2026-10-02', to: '2026-10-08' },
      } }],
    }],
  }) : fakeBackend(url, init))
  vi.stubGlobal('fetch', fetch)
  sessionStorage.setItem('paymatch.session', JSON.stringify({ session_jwt: 'jwt', expires_at: '2999-01-01', user: { user_id: 'usr_lan', name: 'Lan', role: 'owner', store_ids: [] } }))
  sessionStorage.setItem('paymatch.chat.usr_lan', 'con_citation')
  renderApp()

  const citation = await screen.findByRole('link', { name: '17.300đ · Theo thống kê chi tiêu' })
  fireEvent.click(citation)
  const pane = within(await screen.findByRole('complementary', { name: 'Thống kê chi tiêu' }))
  expect(await pane.findByLabelText('Từ ngày')).toHaveValue('2026-10-02')
  expect(pane.getByLabelText('Đến ngày')).toHaveValue('2026-10-08')
  expect(fetch).toHaveBeenCalledWith('/m/statistics?from=2026-10-02&to=2026-10-08', expect.anything())
  fireEvent.change(pane.getByLabelText('Từ ngày'), { target: { value: '2026-10-05' } })
  fireEvent.click(citation)
  expect(await pane.findByLabelText('Từ ngày')).toHaveValue('2026-10-02')
})

 it('keeps an unsent draft reachable after opening a prepared report question', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/business-clock' ? reply(200,{today:'2026-11-26',now:'2026-11-26T08:00:00Z',money_max_range_days:366}) : url.startsWith('/m/statistics?') ? reply(200,{payments:[],total_vnd:0,gate_total_vnd:0,prior_payables_total_vnd:0,pending:{count:0,total_vnd:0},blocked:{count:0,total_vnd:0},rejected:{count:0,total_vnd:0},by_vendor:[],by_day:[],pending_invoices:[],blocked_invoices:[],rejected_invoices:[]}) : fakeBackend(url, init)))
  renderApp()
  fireEvent.click(screen.getAllByRole('button',{name:/Sign in to your store/})[0])
  fireEvent.click(await screen.findByRole('button',{name:'Sign in as Nguyễn Thị Lan'}))
  fireEvent.change(await screen.findByRole('textbox', {name:'Nhắn Kế toán trưởng'}),{target:{value:'Câu hỏi đang viết dở'}})
  fireEvent.click(screen.getByRole('button',{name:'Tài khoản'}))
  fireEvent.click(screen.getByRole('menuitem',{name:'Thống kê chi tiêu'}))
  fireEvent.click(await screen.findByRole('button',{name:'Nhờ trợ lý nhận xét'}))
  fireEvent.click(screen.getByRole('button',{name:/Quay lại bản nháp: Câu hỏi đang viết dở/}))
  expect(screen.getByRole('textbox', {name:'Nhắn Kế toán trưởng'})).toHaveValue('Câu hỏi đang viết dở')
 })

it('T11b opens the original document pane for a PDF upload and retains the local upload note', async () => {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:original')
    static revokeObjectURL = vi.fn()
  })
  renderApp()
  fireEvent.click(screen.getAllByRole('button',{name:/Sign in to your store/})[0])
  fireEvent.click(await screen.findByRole('button',{name:'Sign in as Nguyễn Thị Lan'}))
  fireEvent.click(await screen.findByRole('button',{name:'Tải hóa đơn XML, PDF hoặc ảnh'}))
  expect(document.querySelector('input[type=file]')).toHaveAttribute('accept', '.xml,.pdf,.png,.jpg,.jpeg,.webp,.gif,application/xml,text/xml,application/pdf,image/*')
  fireEvent.change(document.querySelector('input[type=file]')!,{target:{files:[new File(['%PDF-original'],'chung-tu.pdf',{type:'application/pdf'})]}})
  // The pane slides in with Motion; wait for the transition to finish instead of racing it.
  const heading = await screen.findByRole('heading',{name:'Nhập số liệu từ ảnh hoặc PDF'})
  await waitFor(() => expect(heading).toBeVisible())
  const note = await screen.findByText(/Tải lên chung-tu.pdf.*Chỉ hiển thị/)
  await waitFor(() => expect(note).toBeVisible())
})

it('T15 shows one most recent other draft with a count and preserves every user draft', async () => {
  sessionStorage.setItem('paymatch.chat-work.usr_lan', JSON.stringify({
    old: { text: 'Cần kiểm tra tiền điện', updatedAt: 1 },
    recent: { text: 'So sánh chi phí quý này', updatedAt: 2 },
  }))
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  const banners = await screen.findAllByRole('button', { name: /Quay lại bản nháp:/ })
  expect(banners).toHaveLength(1)
  expect(banners[0]).toHaveTextContent('So sánh chi phí quý này')
  expect(banners[0]).toHaveTextContent('2 bản nháp')
  fireEvent.click(banners[0])
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('So sánh chi phí quý này')
  fireEvent.click(screen.getByRole('button', { name: /Quay lại bản nháp: Cần kiểm tra tiền điện/ }))
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Cần kiểm tra tiền điện')
})

it('T15 opening Hôm nay repeatedly leaves no artificial unsent draft', async () => {
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  for (let index = 0; index < 3; index++) {
    fireEvent.click(await screen.findByRole('button', { name: 'Hôm nay' }))
    // The previous pane may still be animating out; the newest button is the one on screen.
    fireEvent.click((await screen.findAllByRole('button', { name: 'Nhờ trợ lý nhận xét hôm nay' })).at(-1)!)
  }
  expect(screen.queryByRole('button', { name: /Quay lại bản nháp:/ })).toBeNull()
  const box = screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' }) as HTMLTextAreaElement
  expect(box.value.normalize('NFC')).toContain('Hôm nay có gì?'.normalize('NFC'))
})
