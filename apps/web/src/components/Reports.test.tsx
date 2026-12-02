import { ChatView } from './ChatView'
import * as csv from '../lib/csv'
import { StrictMode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { ExpensesView, StatsView, WalletView, HistoryView, SummaryView, CashFlowView, HeldEscrows } from './Reports'

const json = (data: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(data), { status }))
const payment = { invoice_id: 'inv_secret', number: '12', vendor_name: 'Nhà cung cấp thật', amount_vnd: 42000, paid_on: '2026-11-30', settled_at: '2026-11-30T10:00:00Z', source: 'gate', source_label: 'Thanh toán qua PayMatch' }
const history = { payments: [payment], total_vnd: 42000, gate_total_vnd: 42000, prior_payables_total_vnd: 0, invoice_count: 1, scope_note: 'Theo ngày thanh toán giờ Việt Nam.' }
const stats = { ...history, pending: { count: 1, total_vnd: 9000 }, blocked: { count: 1, total_vnd: 7000 }, pending_invoices: [], blocked_invoices: [], rejected: { count: 1, total_vnd: 8000 }, rejected_invoices: [], by_vendor: [{ vendor_name: payment.vendor_name, amount_vnd: 42000, share_pct: 100, invoice_count: 1 }], by_day: [{ date: "2026-11-30", amount_vnd: 42000, height_pct: 100, invoice_count: 1 }] }
function setup(node: React.ReactNode, role = 'owner', override?: (url: string, init?: RequestInit) => Promise<Response> | undefined, user = 'usr_money', client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: user, name: 'Lan', role: role as 'owner', store_ids: [] } })
  const fetch = vi.fn((url: string, init?: RequestInit) => override?.(url, init) ?? json(url === '/m/business-clock' ? {today:'2026-11-30',now:'2026-11-30T10:00:00Z',money_max_range_days:366} : url.startsWith('/m/invoices?') ? {items:[],next_cursor:null} : url === '/m/auto-pay-suspensions' ? [] : url.startsWith('/m/statistics') ? stats : url.startsWith('/m/payments') ? history : url === '/m/wallet' ? { balance_vnd: 123456, as_of: '2026-11-30T10:00:00Z' } : url.startsWith('/m/expense-records') ? { items: [], month_total_vnd: 0 } : url.startsWith('/m/summaries') ? { auto_paid: { count: 0, total_vnd: 0 }, bulk_approved: { count: 1, total_vnd: 8000 }, single_approved: { count: 0, total_vnd: 0 }, pending: { count: 0, total_vnd: 0 }, blocked_count: 0, payments: [], auto_paid_payments: [], approved_invoices: [], pending_invoices: [], blocked_invoices: [], failed_payments: [] } : url === '/m/auto-pay-budget' ? {auto_pay_remaining_vnd:35000,auto_pay_limit_vnd:50000,auto_pay_used_vnd:12000,auto_pay_reserved_vnd:3000,date:'2026-11-30',as_of:'2026-11-30T10:00:00Z'} : url.startsWith('/m/escrows?') ? { items: [], next_cursor: null } : url === '/m/price-trends' ? { comparison_note: 'Chưa đủ lịch sử.', series: [] } : []))
  vi.stubGlobal('fetch', fetch)
  render(<StrictMode><QueryClientProvider client={client}>{node}</QueryClientProvider></StrictMode>)
  return fetch
}
afterEach(() => { cleanup(); sessionStorage.clear(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals() })
it('statistics uses real totals and prepares a chief accountant question for the period', async () => {
  const chat = vi.fn()
  setup(<StatsView onPane={vi.fn()} onChat={chat} />)
  expect((await screen.findAllByText('42.000đ')).length).toBeGreaterThan(0)
  expect(screen.getByText('Chờ duyệt')).toBeInTheDocument()
  expect(screen.getByText('Bị chặn')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Nhờ trợ lý nhận xét' }))
  expect(chat).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', fresh: true, preparedText: expect.stringContaining('đến') }))
})
it('wallet separates error from empty or zero and retries the failed read', async () => {
  let failed = true
  setup(<WalletView />, 'owner', (url) => url === '/m/wallet' && failed ? json({}, 503) : undefined)
  expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được')
  expect(screen.queryByText('0đ')).toBeNull()
  failed = false
  fireEvent.click(screen.getByRole('button', { name: 'Tải lại dữ liệu' }))
  expect(await screen.findByText('123.456đ')).toBeInTheDocument()
})
it.each([401, 503])('expenses retain input and the idempotency key after write status %s', async (status) => {
  let attempts = 0
  const fetch = setup(<ExpensesView />, 'accountant', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? (++attempts === 1 ? json({}, status) : json({ payee_name: 'Cô Ba', amount_vnd: 12000 })) : undefined)
  fireEvent.change(await screen.findByLabelText('Số tiền (đ)'), { target: { value: '12000' } })
  fireEvent.change(await screen.findByLabelText('Người nhận'), { target: { value: 'Cô Ba' } })
  fireEvent.change(screen.getByLabelText('Lý do'), { target: { value: 'Mua đá' } })
  fireEvent.click(screen.getByRole('button', { name: 'Ghi sổ' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ')
  expect(await screen.findByLabelText('Người nhận')).toHaveValue('Cô Ba')
  fireEvent.click(await screen.findByRole('button', { name: /Kiểm tra và gửi lại/ }))
  await screen.findByText(/Đã ghi sổ/)
  const posts = fetch.mock.calls.filter(([,init]) => init?.method === 'POST')
  expect(posts).toHaveLength(2)
  expect(posts[0][1]?.headers).toEqual(posts[1][1]?.headers)
})
it('history gives source, document and payment date with an obvious document action', async () => {
  const pane = vi.fn()
  setup(<HistoryView onPane={pane} />)
  await screen.findByText(/Thanh toán qua PayMatch/)
  fireEvent.click(screen.getByRole('button', { name: /Xem hóa đơn/ }))
  expect(pane).toHaveBeenCalledWith({ kind: 'invoice', invoiceId: 'inv_secret' })
  expect(document.body.textContent).not.toMatch(/inv_secret|bank_transfer|\bgate\b/)
})
it('daily summary labels approved figures without claiming they have been paid', async () => {
  setup(<SummaryView onPane={vi.fn()} />)
  expect(await screen.findByText('Duyệt hàng loạt')).toBeInTheDocument()
  expect(screen.queryByText('Bạn duyệt và đã chi')).toBeNull()
})
it('store managers never fetch or see money controls', () => {
  const fetch = setup(<><StatsView onPane={vi.fn()} /><ExpensesView /><WalletView /><HistoryView onPane={vi.fn()} /><SummaryView onPane={vi.fn()} /><CashFlowView onPane={vi.fn()} /><HeldEscrows onPane={vi.fn()} /></>, 'store_manager')
  expect(fetch).not.toHaveBeenCalled()
  expect(screen.queryByRole('button')).toBeNull()
})
it('expense drafts and pending request keys survive reload for the same user only', async () => {
  setup(<ExpensesView />)
  fireEvent.change(await screen.findByLabelText('Người nhận'), { target: { value: 'Bản nháp riêng' } })
  cleanup()
  setup(<ExpensesView />)
  expect(await screen.findByLabelText('Người nhận')).toHaveValue('Bản nháp riêng')
  cleanup()
  setup(<ExpensesView />, 'owner', undefined, 'usr_other')
  expect(await screen.findByLabelText('Người nhận')).toHaveValue('')
  cleanup()
  sessionStorage.setItem('paymatch.expense.usr_money', JSON.stringify({ form: { store_id: '', amount: '12000', payee_name: 'Bản nháp riêng', reason: 'Mua đá', spent_on: '2026-11-30' }, attempt: { key: 'original-key', body: { store_id: null, amount_vnd: 12000, payee_name: 'Bản nháp riêng', reason: 'Mua đá', spent_on: '2026-11-30' } } }))
  const fetch = setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? json({ payee_name: 'Bản nháp riêng', amount_vnd: 12000 }) : undefined)
  fireEvent.click(await screen.findByRole('button', { name: /Kiểm tra và gửi lại/ }))
  await screen.findByText(/Đã ghi sổ/)
  expect(fetch.mock.calls.find(([,init]) => init?.method === 'POST')?.[1]?.headers).toEqual(expect.objectContaining({ 'Idempotency-Key': 'original-key' }))
})
it('a late period response never replaces the currently selected statistics', async () => {
  let resolve!: (r: Response) => void
  const slow = new Promise<Response>((r) => { resolve = r })
  setup(<StatsView onPane={vi.fn()} />, 'owner', (url) => url.includes('from=2026-01-01') ? slow : undefined)
  await screen.findByText('Đã chi')
  fireEvent.change(screen.getByLabelText('Từ ngày'), { target: { value: '2026-01-01' } })
  await screen.findByText('Đang tải dữ liệu…')
  expect(screen.queryByText('42.000đ')).toBeNull()
  fireEvent.change(screen.getByLabelText('Từ ngày'), { target: { value: '2026-02-01' } })
  await screen.findByText('Đã chi')
  await act(async () => { resolve(new Response(JSON.stringify({ ...stats, total_vnd: 999999 }))); await new Promise((r) => setTimeout(r, 0)) })
  expect(screen.queryByText('999.999đ')).toBeNull()
})

it('double submit is ignored and a hung expense write unlocks recovery after timeout', async () => {
  const fetch = setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? new Promise<Response>(() => {}) : undefined)
  await screen.findByText('Chưa có khoản ghi sổ trong tháng.')
  vi.useFakeTimers()
  fireEvent.change(screen.getByLabelText('Số tiền (đ)'), { target: { value: '12000' } })
  fireEvent.change(screen.getByLabelText('Người nhận'), { target: { value: 'Cô Ba' } })
  fireEvent.change(screen.getByLabelText('Lý do'), { target: { value: 'Mua đá' } })
  const form = screen.getByRole('button', { name: 'Ghi sổ' }).closest('form')!
  fireEvent.submit(form)
  fireEvent.submit(form)
  expect(fetch.mock.calls.filter(([,init]) => init?.method === 'POST')).toHaveLength(1)
  await act(async () => { await vi.advanceTimersByTimeAsync(16000) })
  expect(screen.getByRole('alert')).toHaveTextContent('Chưa rõ')
  expect(screen.getByRole('button', { name: /Kiểm tra và gửi lại/ })).toBeEnabled()
})

it('offers a prepared lookup when a prior payable has no merchant document page', async () => {
  const chat = vi.fn()
  setup(<HistoryView onPane={vi.fn()} onChat={chat} />, 'owner', (url) => url.startsWith('/m/payments') ? json({ ...history, payments: [{ ...payment, source: 'prior_payable', source_label: 'Công nợ đã trả trước PayMatch' }] }) : undefined)
  fireEvent.click(await screen.findByRole('button', { name: 'Nhờ trợ lý tra cứu' }))
  expect(chat).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', preparedText: expect.stringContaining('42.000đ') }))
})

it('shows the real monthly expense total and exports the complete backend records', async () => {
  const download = vi.spyOn(csv, 'downloadCsv').mockImplementation(() => {})
  const expense = { expense_id: 'exp_secret', store_id: null, store_name: 'Quán thật', amount_vnd: 12000, payee_name: 'Cô Ba', reason: 'Mua đá', spent_on: '2026-11-30', recorded_by: 'Lan', created_at: '2026-11-30T10:00:00Z' }
  setup(<ExpensesView />, 'accountant', (url) => url.startsWith('/m/expense-records?') ? json({ items: [expense], month_total_vnd: 12000, next_cursor: null }) : undefined)
  await screen.findByText('Mua đá · Quán thật')
  expect(screen.getByText('Tổng chi ngoài hóa đơn trong tháng').parentElement).toHaveTextContent('12.000đ')
  fireEvent.click(screen.getByRole('button', { name: 'Tải bảng kê tháng (CSV)' }))
  expect(download).toHaveBeenCalledWith(expect.any(String), expect.arrayContaining([['30/11/2026', 'Cô Ba', 'Mua đá', 'Quán thật', 12000, 'Lan']]))
  expect(JSON.stringify(download.mock.calls)).not.toContain('exp_secret')
})

it('keeps a zero wallet balance mounted through refresh, failure and retry', async () => {
  let resolve!: (response: Response) => void
  let reads = 0
  setup(<WalletView />, 'owner', (url) => url === '/m/wallet' ? (++reads === 1 ? json({ balance_vnd: 0, as_of: '2026-11-30T10:00:00Z' }) : new Promise<Response>((r) => { resolve = r })) : undefined)
  expect(screen.getByText('Đang tải dữ liệu…')).toBeInTheDocument()
  const balance = await screen.findByText('0đ')
  const refresh = screen.getByRole('button', { name: 'Cập nhật số dư' })
  fireEvent.click(refresh)
  await screen.findByText('Đang cập nhật dữ liệu…')
  expect(screen.getByText('0đ')).toBe(balance)
  expect(screen.getByRole('button', { name: 'Cập nhật số dư' })).toBe(refresh)
  expect(screen.queryByText('Đang tải dữ liệu…')).toBeNull()
  await act(async () => { resolve(new Response('{}', { status: 503 })) })
  expect(await screen.findByRole('alert')).toHaveTextContent('Dữ liệu đang hiển thị có thể đã cũ')
  expect(screen.getByText('0đ')).toBe(balance)
  fireEvent.click(screen.getByRole('button', { name: 'Tải lại dữ liệu' }))
  await screen.findByText('Đang cập nhật dữ liệu…')
  expect(screen.getByRole('alert')).toHaveTextContent('có thể đã cũ')
  await act(async () => { resolve(new Response(JSON.stringify({ balance_vnd: 100, as_of: '2026-11-30T10:00:00Z' }))) })
  await screen.findByText('100đ')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText('Đang cập nhật dữ liệu…')).toBeNull()
})

it('expense invalidation preserves the statement, form, saved message and scroll', async () => {
  let reads = 0
  let resolve!: (response: Response) => void
  setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? json({ payee_name: 'Cô Ba', amount_vnd: 12000 }) : url.startsWith('/m/expense-records?') && ++reads > 1 ? new Promise<Response>((r) => { resolve = r }) : undefined)
  const statement = await screen.findByText('Chưa có khoản ghi sổ trong tháng.')
  const form = screen.getByLabelText('Người nhận')
  statement.parentElement!.scrollTop = 80
  fireEvent.change(await screen.findByLabelText('Số tiền (đ)'), { target: { value: '12000' } })
  fireEvent.change(form, { target: { value: 'Cô Ba' } })
  fireEvent.change(screen.getByLabelText('Lý do'), { target: { value: 'Mua đá' } })
  fireEvent.click(screen.getByRole('button', { name: 'Ghi sổ' }))
  const saved = await screen.findByText('Đã ghi sổ Cô Ba · 12.000đ.')
  await screen.findByText('Đang cập nhật dữ liệu…')
  expect(screen.getByText('Chưa có khoản ghi sổ trong tháng.')).toBe(statement)
  expect(statement.parentElement!.scrollTop).toBe(80)
  expect(await screen.findByLabelText('Người nhận')).toBe(form)
  await act(async () => { resolve(new Response('{}', { status: 503 })) })
  await screen.findByRole('alert')
  expect(screen.getByText('Đã ghi sổ Cô Ba · 12.000đ.')).toBe(saved)
  expect(statement).toBeInTheDocument()
})

it('never presents another user’s cached balance while loading a new user query', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  setup(<WalletView />, 'owner', undefined, 'usr_money', client)
  await screen.findByText('123.456đ')
  cleanup()
  setup(<WalletView />, 'owner', (url) => url === '/m/wallet' ? new Promise<Response>(() => {}) : undefined, 'usr_other', client)
  expect(screen.getByText('Đang tải dữ liệu…')).toBeInTheDocument()
  expect(screen.queryByText('123.456đ')).toBeNull()
})

it('restores backend vendor shares, paid-day chart and separate rejected documents', async () => {
  setup(<StatsView onPane={vi.fn()} />)
  expect(await screen.findByText('100%')).toBeInTheDocument()
  expect(screen.getByRole('figure', { name: 'Chi theo ngày' })).toHaveTextContent('30/11/2026')
  expect(screen.getByText('Đã từ chối', { exact: true }).parentElement).toHaveTextContent('8.000đ')
})
it.each(['owner', 'accountant'])('cash flow uses backend remaining and separates blocked for %s', async (role) => {
  setup(<CashFlowView onPane={vi.fn()} />, role, (url) => url === '/m/cash-flow' ? json({ balance_vnd:123456, as_of:'2026-11-30T10:00:00Z', due:{count:1,total_vnd:30000},remaining_vnd:93456,days:[{date:'2026-11-30',due:{count:1,total_vnd:30000},invoices:[{invoice_id:'inv_due',number:'17',vendor_name:'Quán Open Kitchen',amount_vnd:30000,received_on:'2026-11-29'}]}], blocked:{count:1,total_vnd:7000},blocked_invoices:[],undated:{count:0,total_vnd:0},undated_invoices:[],scope_note:'Theo hạn trả trên hóa đơn.' }) : url === '/m/auto-pay-budget' ? json({auto_pay_remaining_vnd:35000,auto_pay_limit_vnd:50000,auto_pay_used_vnd:12000,auto_pay_reserved_vnd:3000,date:'2026-11-30',as_of:'2026-11-30T10:00:00Z'}) : undefined)
  expect(await screen.findByText('93.456đ')).toBeInTheDocument()
  expect(await screen.findByText('35.000đ')).toBeInTheDocument()
  expect(screen.queryByText('Chờ duyệt')).toBeNull()
  expect(screen.getByText('Phải trả trong 7 ngày').parentElement).toHaveTextContent('30.000đ')
})
it('held escrows have source and date evidence and a PO action', async () => {
  const pane=vi.fn()
  setup(<HeldEscrows onPane={pane} />, 'owner', (url) => url.startsWith('/m/escrows?') ? json({items:[{escrow_id:'esc_secret',purchase_order_id:'po_secret',source_invoice_id:null,amount_vnd:11000,status:'held',created_at:'2026-11-30T10:00:00Z',expires_on:'2026-12-10'}],next_cursor:null}) : undefined)
  expect(await screen.findByText('11.000đ')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Xem đơn đặt hàng'}))
  expect(pane).toHaveBeenCalledWith({kind:'purchase_order',purchaseOrderId:'po_secret'})
  expect(document.body.textContent).not.toContain('esc_secret')
})
it('business names, user expense reasons and exported cells are byte-identical', async () => {
  const text='Công ty Gate software new goods'
  const reason='Gửi qua e-mail: ke_toan@cong_ty.vn · Tệp hoa_don_11.pdf'
  const download=vi.spyOn(csv,'downloadCsv').mockImplementation(()=>{})
  const message='Quán Open Kitchen, bia Held OK'
  setup(<><ExpensesView /><ChatView bot="chief-accountant" conversation={{conversation_id:'cnv_test',user_id:'usr_money',title:null,context:null,status:'open',created_at:'',updated_at:'',messages:[{message_id:'msg_test',conversation_id:'cnv_test',role:'user',text:message,citations:[],unverified_values:[],tables:[],proposed_actions:[],job_id:null,created_at:''}]}} sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></>, 'owner', (url) => url.startsWith('/m/expense-records?') ? json({items:[{expense_id:'exp_secret',amount_vnd:12000,payee_name:text,reason,store_name:'Cô Ba mở quán active',spent_on:'2026-11-30',recorded_by:'Lan',created_at:'2026-11-30T10:00:00Z'}],month_total_vnd:12000}) : undefined)
  expect(screen.getByText(message).textContent).toBe(message)
  fireEvent.change(await screen.findByLabelText('Người nhận'), { target: {value:text} })
  expect(await screen.findByLabelText('Người nhận')).toHaveValue(text)
  await screen.findByText(text+' ·', {exact:false})
  expect(screen.getByText(reason+' · Cô Ba mở quán active').textContent).toBe(reason+' · Cô Ba mở quán active')
  fireEvent.click(screen.getByRole('button',{name:'Tải bảng kê tháng (CSV)'}))
  expect(download.mock.calls[0][1][1].slice(1,4)).toEqual([text,reason,'Cô Ba mở quán active'])
})

it('cash flow and held escrows keep unavailable reads distinct and retry independently', async () => {
  let flowFailed = true
  let escrowFailed = true
  setup(<><CashFlowView onPane={vi.fn()} /></>, 'owner', (url) => url === '/m/cash-flow' ? flowFailed ? json({},503) : json({balance_vnd:123456,as_of:'2026-11-30T10:00:00Z',due:{count:0,total_vnd:0},remaining_vnd:123456,days:[],blocked:{count:0,total_vnd:0},blocked_invoices:[],undated:{count:0,total_vnd:0},undated_invoices:[],scope_note:'Theo hạn trả.'}) : url.startsWith('/m/escrows?') ? escrowFailed ? json({},503) : json({items:[],next_cursor:null}) : url === '/m/auto-pay-budget' ? new Promise<Response>(()=>{}) : undefined)
  await screen.findAllByRole('alert')
  expect(screen.queryByText('0đ')).toBeNull()
  expect(screen.queryByText('Không có cọc đang giữ.')).toBeNull()
  flowFailed = false
  escrowFailed = false
  for (const button of screen.getAllByRole('button',{name:'Tải lại dữ liệu'})) fireEvent.click(button)
  await screen.findByText('Không có cọc đang giữ.')
  expect((await screen.findAllByText('123.456đ')).length).toBe(2)
})
it('price rows preserve business names and show source months and a prepared evidence lookup', async () => {
  const chat=vi.fn()
  setup(<StatsView onPane={vi.fn()} onChat={chat} />, 'accountant', (url)=>url==='/m/price-trends' ? json({from:'2026-06-01',to:'2026-11-30',comparison_note:'Chỉ so sánh mặt hàng có lịch sử.',series:[{item_name:'Sữa new zealand',vendor_name:'Công ty Gate software new goods',base_unit:'hộp',latest_month:'2026-11',previous_month:'2026-10',change_vs_previous_pct:'20.000000',latest_vs_contract_pct:'20.000000',contract_unit_price:'10000.000000',points:[{month:'2026-11',avg_unit_price:'12000.000000'}]}]}) : undefined)
  expect(await screen.findByText('Sữa new zealand · Công ty Gate software new goods')).toBeInTheDocument()
  expect(screen.getByText('11/2026 · giá bình quân 12.000đ')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Tra chứng từ giá'}))
  expect(chat).toHaveBeenCalledWith(expect.objectContaining({preparedText:expect.stringContaining('Công ty Gate software new goods')}))
})

it('waits for the business clock and defaults every money date to the server day', async () => {
  let resolve!: (r: Response) => void
  const fetch = setup(<><SummaryView onPane={vi.fn()} /><ExpensesView /><StatsView onPane={vi.fn()} /><HistoryView onPane={vi.fn()} /></>, 'owner', (url) => url === '/m/business-clock' ? new Promise<Response>((r) => { resolve = r }) : undefined)
  expect(screen.queryByLabelText('Ngày chi')).toBeNull()
  expect(fetch.mock.calls.some(([url]) => /statistics|payments\?|summaries|expense-records/.test(url))).toBe(false)
  await act(async () => { resolve(new Response(JSON.stringify({ today:'2026-11-26',now:'2026-11-26T10:00:00Z',money_max_range_days:366 }))) })
  expect(await screen.findByLabelText('Ngày chi')).toHaveValue('2026-11-26')
  expect(screen.getByLabelText('Ngày chi')).toHaveAttribute('max','2026-11-26')
  expect(screen.getByLabelText('Ngày tóm tắt')).toHaveValue('2026-11-26')
  expect(screen.getAllByLabelText('Đến ngày')[0]).toHaveValue('2026-11-26')
})
it.each(['1202-01-01','1900-01-01'])('rejects an excessive date range before fetch or chart render: %s', async (from) => {
  const fetch = setup(<StatsView onPane={vi.fn()} />)
  await screen.findByText('Đã chi')
  fireEvent.change(screen.getByLabelText('Từ ngày'), {target:{value:from}})
  expect(await screen.findByRole('alert')).toHaveTextContent('366 ngày')
  expect(fetch.mock.calls.some(([url]) => url.includes(`from=${from}`))).toBe(false)
  expect(screen.queryByRole('figure')).toBeNull()
})
it('lets the owner stop recovering an uncertain expense with a warning and a reachable original request', async () => {
  setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? json({},503) : undefined)
  await screen.findByText('Chưa có khoản ghi sổ trong tháng.')
  fireEvent.change(await screen.findByLabelText('Số tiền (đ)'), {target:{value:'12000'}})
  fireEvent.change(await screen.findByLabelText('Người nhận'), {target:{value:'Cô Ba'}})
  fireEvent.change(screen.getByLabelText('Lý do'), {target:{value:'Mua đá'}})
  fireEvent.click(screen.getByRole('button',{name:'Ghi sổ'}))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button',{name:'Dừng khôi phục'}))
  expect(screen.getByRole('alert')).toHaveTextContent('bảng kê')
  expect(await screen.findByLabelText('Người nhận')).toBeEnabled()
  expect(screen.getByRole('button',{name:'Khôi phục yêu cầu cũ'})).toBeEnabled()
})

it('reconciles an expense completed while the owner switched panes', async () => {
  let finish!: (r: Response) => void
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? new Promise<Response>((r) => { finish = r }) : undefined, 'usr_money', client)
  fireEvent.change(await screen.findByLabelText('Số tiền (đ)'), {target:{value:'12000'}})
  fireEvent.change(screen.getByLabelText('Người nhận'), {target:{value:'Cô Ba'}})
  fireEvent.change(screen.getByLabelText('Lý do'), {target:{value:'Mua đá'}})
  fireEvent.click(screen.getByRole('button', {name:'Ghi sổ'}))
  cleanup()
  setup(<ExpensesView />, 'owner', undefined, 'usr_money', client)
  await screen.findByText(/Chưa rõ kết quả/)
  await act(async () => { finish(new Response(JSON.stringify({payee_name:'Cô Ba',amount_vnd:12000}))) })
  expect(await screen.findByText('Đã ghi sổ Cô Ba · 12.000đ.')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByLabelText('Người nhận')).toBeEnabled()
})

it.each([true, false])('cash-flow questions target an accepting bot when treasury accepts questions: %s', async (accepts) => {
  const chat = vi.fn()
  setup(<CashFlowView onPane={vi.fn()} onChat={chat} />, 'owner', (url) => url === '/m/bots' ? json([{bot_id:'treasury',enabled:true,archived:false,active_version:1,versions:[{version:1,status:'active',manifest:{task_types:accepts ? ['question'] : ['investigate_invoice']}}]}]) : url === '/m/cash-flow' ? json({balance_vnd:123456,as_of:'2026-11-26T10:00:00Z',due:{count:0,total_vnd:0},remaining_vnd:123456,days:[],blocked:{count:1,total_vnd:7333333},blocked_invoices:[{invoice_id:'inv_blocked',number:'908',vendor_name:'NCC',received_on:'2026-11-26',due_on:'2026-12-03',amount_vnd:7333333}],undated:{count:0,total_vnd:0},undated_invoices:[],scope_note:'Bảy ngày gồm hôm nay đến +6.'}) : undefined)
  const button = await screen.findByRole('button',{name:accepts ? 'Hỏi Thủ quỹ về dòng tiền' : 'Hỏi Kế toán trưởng về dòng tiền'})
  fireEvent.click(button)
  expect(chat).toHaveBeenCalledWith(expect.objectContaining({botId:accepts ? 'treasury' : 'chief-accountant'}))
  expect(await screen.findByText(/hạn trả 03\/12\/2026/)).toBeInTheDocument()
  expect(screen.getByText('Bị chặn, chưa được trả').parentElement).toHaveTextContent('mọi hạn trả')
})

it('daily summary restores live budget, scheduled invoices and suspended auto-pay navigation', async () => {
  const pane = vi.fn()
  setup(<SummaryView onPane={pane} />, 'owner', (url) => url === '/m/auto-pay-suspensions' ? json([{vendor_id:'vendor',lifted_at:null}]) : url.startsWith('/m/invoices?') ? json({items:[{invoice_id:'scheduled',status:'scheduled',total_vnd:28000}],next_cursor:null}) : undefined)
  const bar = await screen.findByRole('progressbar', {name:'Hạn mức tự chi hôm nay'})
  expect(bar).toHaveAttribute('aria-valuenow','15000')
  expect(bar).toHaveAttribute('aria-valuemax','50000')
  expect(await screen.findByText('Đã xếp lịch')).toBeInTheDocument()
  expect(screen.getByText('Đã xếp lịch').parentElement).toHaveTextContent('28.000đ')
  expect(await screen.findByText('Đang tạm dừng tự chi')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button',{name:'Xem trong quy tắc chi tiền'}))
  expect(pane).toHaveBeenCalledWith({kind:'mandate'})
})

it('statistics restores expense tile and vertical daily bars with peak and accessible tooltip', async () => {
  setup(<StatsView onPane={vi.fn()} />, 'owner', (url) => url.startsWith('/m/expense-records?') ? json({items:[],month_total_vnd:55000}) : undefined)
  expect(await screen.findByText('Chi ngoài hóa đơn')).toBeInTheDocument()
  expect(screen.getByText('Chi ngoài hóa đơn').parentElement).toHaveTextContent('55.000đ')
  const bar = screen.getByRole('button',{name:'30/11/2026: 42.000đ · 1 chứng từ'})
  expect(screen.getByText('Cao nhất: 42.000đ')).toBeInTheDocument()
  fireEvent.focus(bar)
  expect(screen.getByRole('tooltip')).toHaveTextContent('30/11/2026')
  expect(screen.getByRole('tooltip')).toHaveTextContent('42.000đ')
  fireEvent.blur(bar)
  expect(screen.queryByRole('tooltip')).toBeNull()
})

it('history restores wallet and daily groups and exports source payment metadata', async () => {
  const download = vi.spyOn(csv,'downloadCsv').mockImplementation(() => {})
  setup(<HistoryView onPane={vi.fn()} />, 'owner', (url) => url.startsWith('/m/payments?') ? json({...history,payments:[{...payment,channel:'bank_transfer',rail_txn_id:'MOMO-real',transfer_memo:'NCC · 12'},{...payment,invoice_id:'older',paid_on:'2026-11-29',settled_at:'2026-11-29T01:00:00Z',source:'prior_payable',channel:null}]}) : undefined)
  expect(await screen.findByText('123.456đ')).toBeInTheDocument()
  expect(await screen.findByRole('heading',{name:'30/11/2026'})).toBeInTheDocument()
  expect(screen.getByRole('heading',{name:'29/11/2026'})).toBeInTheDocument()
  expect(screen.getByText('Hóa đơn 12 · 29/11/2026')).toBeInTheDocument()
  expect(screen.queryByText(/08:00:00/)).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'Tải sổ chi kỳ này (CSV)'}))
  expect(download.mock.calls[0][1][0]).toEqual(['Ngày trả','Nhà cung cấp','Số hóa đơn','Nguồn','Số tiền (đ)','Kênh','Mã giao dịch','Nội dung chuyển khoản'])
  expect(download.mock.calls[0][1][1].slice(5)).toEqual(['Chuyển khoản','MOMO-real','NCC · 12'])
  expect(download.mock.calls[0][1][2].slice(5)).toEqual(['','',''])
  expect(download.mock.calls[0][1][2][0]).toBe('29/11/2026')
})

it('expense reminder and Vietnamese amounts reject garbage clearly without sending a write', async () => {
  const fetch = setup(<ExpensesView />, 'owner', (url, init) => url === '/m/expense-records' && init?.method === 'POST' ? json({payee_name:'Cô Ba',amount_vnd:150000}) : undefined)
  const amount = await screen.findByLabelText('Số tiền (đ)')
  expect(screen.getByText(/nhắc lập bảng kê cuối tháng/)).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Người nhận'),{target:{value:'Cô Ba'}})
  fireEvent.change(screen.getByLabelText('Lý do'),{target:{value:'Mua chổi'}})
  for (const value of ['abc','150.00','1e6','0','-150','1.5']) {
    fireEvent.change(amount,{target:{value}})
    fireEvent.submit(screen.getByRole('button',{name:'Ghi sổ'}).closest('form')!)
    expect(await screen.findByRole('alert')).toHaveTextContent('Số tiền phải là số nguyên dương')
  }
  expect(fetch.mock.calls.filter(([,init]) => init?.method === 'POST')).toHaveLength(0)
  fireEvent.change(amount,{target:{value:'150.000'}})
  fireEvent.click(screen.getByRole('button',{name:'Ghi sổ'}))
  await screen.findByText('Đã ghi sổ Cô Ba · 150.000đ.')
  expect(JSON.parse(fetch.mock.calls.find(([,init]) => init?.method === 'POST')![1]!.body as string).amount_vnd).toBe(150000)
})
