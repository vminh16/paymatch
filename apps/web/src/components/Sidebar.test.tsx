import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { conversations } from '../test/chat-fixtures'
import { fakeFetch, NOTIFICATIONS, PO_FIXTURE } from '../test/api-fixtures'
import { saveSession } from '../lib/session'
import { Sidebar } from './Sidebar'

beforeEach(() => vi.stubGlobal('fetch', vi.fn(fakeFetch)))
afterEach(() => vi.unstubAllGlobals())
const setup = (onOpen = vi.fn(), onPane = vi.fn()) => {
  render(<QueryClientProvider client={new QueryClient()}><Sidebar conversations={conversations} activeId={null} activeBot="chief-accountant" onOpen={onOpen} onPane={onPane} /></QueryClientProvider>, { reactStrictMode: true })
  return onOpen
}
const railButton = (name: string) => screen.getByRole('button', { name })
const panel = (name: string) => screen.queryByRole('complementary', { name })

describe('Sidebar', () => {
  it('shows the panel of whichever rail icon is hovered', () => {
    setup()
    expect(screen.queryByRole('complementary')).toBeNull()
    fireEvent.mouseEnter(railButton('Hàng chờ duyệt'))
    expect(panel('Hàng chờ duyệt')).toBeInTheDocument()
    fireEvent.mouseEnter(railButton('Đội bot'))
    expect(panel('Đội bot')).toBeInTheDocument()
    expect(panel('Hàng chờ duyệt')).toBeNull()
  })

  it('hides after the pointer leaves, unless the icon was clicked to pin', async () => {
    setup()
    const root = screen.getByRole('navigation').parentElement!
    fireEvent.mouseEnter(railButton('Hóa đơn'))
    fireEvent.mouseLeave(root)
    await waitFor(() => expect(panel('Hóa đơn')).toBeNull())

    fireEvent.click(railButton('Hóa đơn'))
    fireEvent.mouseLeave(root)
    await new Promise((r) => setTimeout(r, 400))
    expect(panel('Hóa đơn')).toBeInTheDocument()
  })

  it('opens a direct chat when a bot is picked', async () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Trò chuyện'))
    fireEvent.click(await screen.findByRole('button', { name: /Thuế/ }))
    expect(onOpen).toHaveBeenCalledWith({ botId: 'tax', conversationId: undefined })
  })

  it('shows the merchant API queue count and groups blocked and pending invoices by colour', async () => {
    setup()
    const queueButton = railButton('Hàng chờ duyệt')
    await waitFor(() => expect(queueButton).toHaveTextContent(/^3$/))
    fireEvent.mouseEnter(queueButton)
    const queue = within(screen.getByRole('complementary', { name: 'Hàng chờ duyệt' }))
    const blocked = within(queue.getByRole('heading', { name: 'Bị khóa: cần gỡ nguyên nhân' }).closest('section')!)
    const pending = within(queue.getByRole('heading', { name: 'Cần bạn xem' }).closest('section')!)
    expect(await blocked.findAllByRole('button', { name: /Công ty Sữa Mẫu/ })).toHaveLength(2)
    expect(await pending.findByRole('button', { name: /Bao bì Mẫu/ })).toBeInTheDocument()
  })

  it('opens a chat about the invoice picked from the queue', async () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Hàng chờ duyệt'))
    fireEvent.click(await screen.findByRole('button', { name: /Bao bì Mẫu/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', invoiceId: 'inv_cups_0412' }))
  })

  it('lists invoices from the merchant API with vendor, amount and status', async () => {
    setup()
    fireEvent.mouseEnter(railButton('Hóa đơn'))
    expect(await screen.findByText('Bao bì Mẫu')).toBeInTheDocument()
    expect(screen.getByText(/00000412 · Chờ duyệt/)).toBeInTheDocument()
  })

  it('shows merchant notifications and marks only the unread notification when the panel closes', async () => {
    setup()
    const button = railButton('Thông báo')
    await waitFor(() => expect(button).toHaveTextContent(/^1$/))
    fireEvent.mouseEnter(button)
    const notifications = within(screen.getByRole('complementary', { name: 'Thông báo' }))
    for (const notification of NOTIFICATIONS) {
      expect(await notifications.findByText(notification.title)).toBeInTheDocument()
    }
    const posts = () => vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'POST')
    expect(posts()).toHaveLength(0)

    fireEvent.mouseLeave(screen.getByRole('navigation').parentElement!)
    await waitFor(() => expect(panel('Thông báo')).toBeNull())
    await waitFor(() => expect(posts()).toEqual([
      [`/m/notifications/${NOTIFICATIONS[0].notification_id}:read`, expect.objectContaining({ method: 'POST' })],
    ]))
  })
})

it('A5 shows real bot conversations and suppresses empty claims while loading or failed', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (loading = false, error?: Error) => <QueryClientProvider client={qc}><Sidebar conversations={loading || error ? [] : conversations} conversationsLoading={loading} conversationsError={error} activeId={null} activeBot="tax" onOpen={vi.fn()} onPane={vi.fn()} onRefresh={vi.fn()} /></QueryClientProvider>
  const r = render(view())
  fireEvent.click(railButton('Đội bot'))
  const bots = within(screen.getByRole('complementary', { name: 'Đội bot' }))
  expect((await bots.findAllByRole('button', { name: new RegExp(conversations[0].title! + '$') })).length).toBeGreaterThan(0)
  r.rerender(view(true))
  expect(bots.getByText('Đang tải hội thoại…')).toBeInTheDocument()
  expect(bots.queryByText('Chưa có cuộc trò chuyện nào.')).toBeNull()
  r.rerender(view(false, new Error('offline')))
  expect(bots.getByRole('alert')).toBeInTheDocument()
  expect(bots.queryByText('Chưa có cuộc trò chuyện nào.')).toBeNull()
})

it('keeps the accepting treasury question action in the cash-flow rail', async () => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'usr_fixture',name:'Lan',role:'owner',store_ids:[]}})
  const open = setup()
  fireEvent.mouseEnter(railButton('Dòng tiền'))
  fireEvent.click(await screen.findByRole('button',{name:'Hỏi Thủ quỹ về dòng tiền'}))
  expect(open).toHaveBeenCalledWith(expect.objectContaining({botId:'treasury',fresh:true}))
})

it('reports rail shows the business-month payment figure and retains every navigation row', async () => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'usr_sidebar',name:'Lan',role:'owner',store_ids:[]}})
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit) => url.startsWith('/m/statistics?') ? Promise.resolve(new Response(JSON.stringify({total_vnd:987654}))) : fakeFetch(url,init)))
  const pane = vi.fn()
  setup(vi.fn(),pane)
  fireEvent.mouseEnter(railButton('Báo cáo'))
  expect(await screen.findByText('987.654đ')).toBeInTheDocument()
  for (const name of ['Thống kê chi tiêu','Lịch sử chi tiền','Tóm tắt trong ngày','Chi ngoài hóa đơn']) expect(within(panel('Báo cáo')!).getByRole('button',{name:new RegExp(name)})).toBeInTheDocument()
  fireEvent.click(within(panel('Báo cáo')!).getByRole('button',{name:/Thống kê chi tiêu/}))
  expect(pane).toHaveBeenCalledWith({kind:'stats'})
})

it('cash-flow rail is a compact due preview with empty days collapsed and full detail one click away', async () => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'usr_sidebar',name:'Lan',role:'owner',store_ids:[]}})
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit) => url === '/m/cash-flow' ? Promise.resolve(new Response(JSON.stringify({balance_vnd:123456,as_of:'2026-11-28T01:00:00Z',remaining_vnd:93456,blocked:{count:0,total_vnd:0},undated:{count:0,total_vnd:0},blocked_invoices:[],undated_invoices:[],scope_note:'Theo hạn trả',due:{count:1,total_vnd:30000},days:[{date:'2026-11-28',due:{count:0,total_vnd:0},invoices:[]},{date:'2026-11-29',due:{count:1,total_vnd:30000},invoices:[{invoice_id:'due',vendor_name:'NCC thật',number:'12',amount_vnd:30000}]}]}))) : fakeFetch(url,init)))
  const pane = vi.fn()
  setup(vi.fn(),pane)
  fireEvent.mouseEnter(railButton('Dòng tiền'))
  expect(await screen.findByRole('heading',{name:'Sắp đến hạn'})).toBeInTheDocument()
  expect(within(panel('Dòng tiền')!).queryByText(/28\/11\/2026/)).toBeNull()
  expect(within(panel('Dòng tiền')!).getByText(/29\/11\/2026/)).toBeInTheDocument()
  expect(within(panel('Dòng tiền')!).queryByText('Cọc đang giữ')).toBeNull()
  fireEvent.click(within(panel('Dòng tiền')!).getByRole('button',{name:'Xem dòng tiền 7 ngày'}))
  expect(pane).toHaveBeenCalledWith({kind:'cashflow'})
})

it.each(['Trò chuyện','Đội bot','Thông báo'])('%s uses backend today and yesterday even when the browser date differs', async (name) => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'usr_clock',name:'Lan',role:'owner',store_ids:[]}})
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit) => url === '/m/business-clock' ? Promise.resolve(new Response(JSON.stringify({today:'2026-11-26',now:'2026-11-26T10:00:00Z',money_max_range_days:366}))) : url.startsWith('/m/notifications?') ? Promise.resolve(new Response(JSON.stringify({items:[{...NOTIFICATIONS[0],notification_id:'today',created_at:'2026-11-26T01:00:00Z'},{...NOTIFICATIONS[0],notification_id:'yesterday',created_at:'2026-11-25T01:00:00Z'}],next_cursor:null}))) : fakeFetch(url,init)))
  render(<QueryClientProvider client={new QueryClient()}><Sidebar conversations={[{...conversations[0],updated_at:'2026-11-26T01:00:00Z'},{...conversations[1],updated_at:'2026-11-25T01:00:00Z'}]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} /></QueryClientProvider>)
  fireEvent.mouseEnter(railButton(name))
  expect((await within(panel(name)!).findAllByText('08:00')).length).toBeGreaterThan(0)
  expect((await within(panel(name)!).findAllByText('Hôm qua')).length).toBeGreaterThan(0)
  expect(within(panel(name)!).queryByText('26/11')).toBeNull()
})

it('shared rail rows retain invoice navigation and source amounts after opening a money panel', async () => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'usr_unaffected',name:'Lan',role:'owner',store_ids:[]}})
  const open = setup()
  fireEvent.mouseEnter(railButton('Báo cáo'))
  fireEvent.mouseEnter(railButton('Hóa đơn'))
  const invoice = await within(panel('Hóa đơn')!).findByRole('button',{name:/Bao bì Mẫu/})
  expect(invoice).toHaveTextContent('24.192.000đ')
  fireEvent.click(invoice)
  expect(open).toHaveBeenCalledWith(expect.objectContaining({botId:'chief-accountant',invoiceId:'inv_cups_0412'}))
})

it('reopens a fieldless upload by its stored filename and receive time without changing numbered invoices', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/invoices?')
    ? Promise.resolve(new Response(JSON.stringify({items:[{...original,total_vnd:null,number:'',symbol:'',source:'upload',original_filename:'receipt.pdf',received_at:'2026-11-30T02:03:00Z'}, {...original,invoice_id:'numbered'}],next_cursor:null}))) : fakeFetch(url,init)))
  const open = setup()
  fireEvent.click(railButton('Hóa đơn'))
  const row = await screen.findByRole('button',{name:/receipt.pdf/})
  expect(row).toHaveTextContent('09:03:00 30/11/2026')
  expect(row).not.toHaveTextContent('· ·')
  expect(within(row).getByText('Chờ duyệt', {exact:true})).toBeVisible()
  expect(row).toHaveAttribute('data-invoice-id', original.invoice_id)
  expect(screen.getByRole('button',{name:new RegExp(`${original.symbol} · ${original.number}`)})).toBeVisible()
  fireEvent.click(row)
  expect(open).toHaveBeenCalledWith(expect.objectContaining({invoiceId:original.invoice_id}))
})

it.each(['receipt.pdf', 'bill_01M88CMHND5A2ET0YSWY4D3S90.xml'])('hides metadata on numbered rows: %s', async (filename) => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/invoices?')
    ? Promise.resolve(new Response(JSON.stringify({items:[{...original,original_filename:filename,received_at:'2026-11-30T02:03:00Z'}],next_cursor:null}))) : fakeFetch(url,init)))
  setup()
  fireEvent.click(railButton('Hóa đơn'))
  await waitFor(() => expect(screen.getByText(/00000412 · Chờ duyệt/)).toBeVisible())
  expect(screen.queryByText(/09:03:00|receipt.pdf|bill_01/)).toBeNull()
})

it('describes an unnumbered system-named document without exposing its id', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/invoices?')
    ? Promise.resolve(new Response(JSON.stringify({items:[{...original,number:'',source:'bill_pay',original_filename:'bill_01M88CMHND5A2ET0YSWY4D3S90.xml',received_at:'2026-11-30T02:03:00Z'}],next_cursor:null}))) : fakeFetch(url,init)))
  setup()
  fireEvent.click(railButton('Hóa đơn'))
  expect(await screen.findByText(/Hóa đơn MoMo · 09:03:00/)).toBeVisible()
  expect(screen.queryByText(/bill_01/)).toBeNull()
})

it('keeps bot navigation available after viewing invoice metadata', async () => {
  const open = setup()
  fireEvent.click(railButton('Hóa đơn'))
  await screen.findByText('Bao bì Mẫu')
  fireEvent.click(railButton('Trò chuyện'))
  fireEvent.click(await screen.findByRole('button', {name:/Thuế/}))
  expect(open).toHaveBeenCalledWith({botId:'tax',conversationId:undefined})
})

it('preserves a UUID-shaped user upload name through merchant mapping', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  const filename = 'manual-entry-6af9eda4-56af-4637-95dd-fca293e9b8e8.pdf'
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/invoices?') ? Promise.resolve(new Response(JSON.stringify({items:[{...original,invoice_id:'inv_other_upload',source:'upload',symbol:'',number:'',original_filename:'another.pdf'},{...original,source:'upload',symbol:'',number:'',original_filename:filename}],next_cursor:null}))) : fakeFetch(url,init)))
  const open = setup()
  fireEvent.click(railButton('Hóa đơn'))
  const row = await screen.findByRole('button',{name:new RegExp(filename)})
  expect(row).toHaveAttribute('data-invoice-id', original.invoice_id)
  expect(screen.getByRole('button',{name:/another.pdf/})).toHaveAttribute('data-invoice-id', 'inv_other_upload')
  fireEvent.click(row)
  expect(open).toHaveBeenCalledWith(expect.objectContaining({invoiceId:original.invoice_id}))
})

it('keeps shared bot rows accessible and navigable without invoice ids', async () => {
  const open = setup()
  fireEvent.click(railButton('Trò chuyện'))
  const row = await screen.findByRole('button', {name:/Thuế/})
  expect(row).not.toHaveAttribute('data-invoice-id')
  fireEvent.click(row)
  expect(open).toHaveBeenCalledWith({botId:'tax',conversationId:undefined})
})

describe('T11c2 purchasing and vendors rail', () => {
  const PO = { ...PO_FIXTURE, purchase_order_id: 'po_1' }
  const page = (items: unknown[]) => new Response(JSON.stringify({ items, next_cursor: null }), { status: 200 })
  const purchasing = (fail = { value: false }) => (url: string, init?: RequestInit) => {
    if (url.startsWith('/m/purchase-orders?')) return Promise.resolve(fail.value ? new Response('{}', { status: 503 }) : page([PO]))
    if (url.startsWith('/m/goods-receipts?')) return Promise.resolve(page([]))
    if (url.startsWith('/m/vendors?')) return Promise.resolve(page([{ vendor_id: 'ven_1', name: 'Công ty Hương Việt', tax_id: '0312345678', phone_on_file_masked: '090***432', status: 'active', created_at: '2026-11-01T00:00:00Z', account_status: 'escrow_only' }]))
    return fakeFetch(url, init)
  }
  afterEach(() => sessionStorage.clear())

  it('lists purchase orders from the merchant API with names, never SKUs, and retries a failed read', async () => {
    const fail = { value: true }
    vi.stubGlobal('fetch', vi.fn(purchasing(fail)))
    const onPane = vi.fn()
    setup(vi.fn(), onPane)
    fireEvent.click(railButton('Nhập hàng'))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Không tải được|kết nối/)
    expect(screen.queryByText('Chưa có đơn nhập hàng.')).toBeNull()
    fail.value = false
    fireEvent.click(screen.getByRole('button', { name: 'Tải lại dữ liệu' }))
    const row = await screen.findByRole('button', { name: /Công ty Hương Việt/ })
    expect(row).toHaveTextContent('Quán Quận 1')
    expect(row).toHaveTextContent('8.424.000đ')
    expect(screen.getByText('Chờ nhận hàng')).toBeInTheDocument()
    expect(screen.queryByText(/SUG-LIQ|po_1|ven_1/)).toBeNull()
    fireEvent.click(row)
    expect(onPane).toHaveBeenCalledWith({ kind: 'purchase_order', purchaseOrderId: 'po_1' })
  })

  it('reads vendors from the merchant API with their account status for the owner', async () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_o', name: 'Chủ', role: 'owner', store_ids: [] } })
    vi.stubGlobal('fetch', vi.fn(purchasing()))
    setup()
    fireEvent.click(railButton('Nhà cung cấp'))
    expect(await screen.findByRole('button', { name: /Công ty Hương Việt/ })).toHaveTextContent('MST 0312345678 · Chỉ cọc tạm giữ')
  })

  it('hides the vendors rail from a store manager, who cannot read vendors', () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_s', name: 'Quản lý', role: 'store_manager', store_ids: ['sto_q1'] } })
    setup()
    expect(screen.queryByRole('button', { name: 'Nhà cung cấp' })).toBeNull()
    expect(railButton('Nhập hàng')).toBeInTheDocument()
    expect(railButton('Hóa đơn')).toBeInTheDocument()
  })

  it('keeps the purchasing and vendor lists on screen when a background refresh fails', async () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_o', name: 'Chủ', role: 'owner', store_ids: [] } })
    const fail = { value: false }
    const base = purchasing()
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => fail.value && /^\/m\/(purchase-orders|vendors)\?/.test(url) ? Promise.resolve(new Response('{}', { status: 503 })) : base(url, init)))
    const client = new QueryClient()
    render(<QueryClientProvider client={client}><Sidebar conversations={conversations} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} /></QueryClientProvider>)
    fireEvent.click(railButton('Nhà cung cấp'))
    await screen.findByRole('button', { name: /Công ty Hương Việt/ })
    fireEvent.click(railButton('Nhập hàng'))
    await screen.findByText('Chờ nhận hàng')
    fail.value = true
    await act(() => client.refetchQueries({ queryKey: ['purchase-orders'] }))
    expect(await screen.findByText(/Không tải lại được; đang hiện dữ liệu lần trước/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Công ty Hương Việt/ })).toHaveTextContent('8.424.000đ')
    fireEvent.click(railButton('Nhà cung cấp'))
    await act(() => client.refetchQueries({ queryKey: ['vendors'] }))
    expect(await screen.findByText(/Không tải lại được; đang hiện dữ liệu lần trước/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Công ty Hương Việt/ })).toHaveTextContent('MST 0312345678')
  })

  it('shows a vendor without a payable account as "Chưa có TK"', async () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_o', name: 'Chủ', role: 'owner', store_ids: [] } })
    const base = purchasing()
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.startsWith('/m/vendors?')
      ? Promise.resolve(page([{ vendor_id: 'ven_2', name: 'Công ty Mới', tax_id: '0399999999', phone_on_file_masked: '090***000', status: 'active', created_at: '2026-11-01T00:00:00Z', account_status: null }]))
      : base(url, init)))
    setup()
    fireEvent.click(railButton('Nhà cung cấp'))
    expect(await screen.findByRole('button', { name: /Công ty Mới/ })).toHaveTextContent('MST 0399999999 · Chưa có TK')
  })
})

it('T18 shows collected invoices in the queue rail while preserving the invoice tab navigation', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const response = await fakeFetch(url, init)
    if (!url.startsWith('/m/invoices?')) return response
    const page = await response.json()
    page.items.push({ ...page.items[0], invoice_id: 'inv_collected', vendor_name: 'Người bán mới nhận', status: 'new', severity: null, reason_codes: ['HIDDEN_INSTRUCTION'] })
    return new Response(JSON.stringify(page))
  }))
  const onOpen = setup()
  fireEvent.click(railButton('Hàng chờ duyệt'))
  const queue = within(screen.getByRole('complementary', { name: 'Hàng chờ duyệt' }))
  fireEvent.click(await queue.findByRole('button', { name: /Người bán mới nhận.*Chưa phân tích/ }))
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ invoiceId: 'inv_collected' }))
  expect(queue.queryByText('HIDDEN_INSTRUCTION')).toBeNull()
  fireEvent.click(railButton('Hóa đơn'))
  const invoices = within(screen.getByRole('complementary', { name: 'Hóa đơn' }))
  fireEvent.click(await invoices.findByRole('button', { name: /Bao bì Mẫu/ }))
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ invoiceId: 'inv_cups_0412' }))
})

it('T20 help leaves existing direct-chat navigation and callbacks intact', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 't20-help-user', name: 'Lan', role: 'owner', store_ids: [] } })
  localStorage.removeItem('paymatch.tour.t20-help-user')
  const open = vi.fn(), pane = vi.fn()
  setup(open, pane)
  expect(open).not.toHaveBeenCalled()
  expect(pane).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Để sau' }))
  fireEvent.mouseEnter(railButton('Trò chuyện'))
  fireEvent.click(await screen.findByRole('button', { name: /Thuế/ }))
  expect(open).toHaveBeenCalledWith({ botId: 'tax', conversationId: undefined })
  expect(railButton('Hóa đơn')).toBeInTheDocument()
  expect(pane).not.toHaveBeenCalled()
  localStorage.removeItem('paymatch.tour.t20-help-user')
  sessionStorage.clear()
})
