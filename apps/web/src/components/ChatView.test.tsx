import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { decisionFetch, storeManagerFetch, fakeFetch } from '../test/api-fixtures'
import { ChatView } from './ChatView'
import type { Message } from '../api/types'

afterEach(() => {
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

it('gives a store manager an investigation status in the chat card without a brief', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
  const fetch = vi.fn(storeManagerFetch(decisionFetch({ detail: { status: 'investigating', brief: null }, actions: [] })))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{
      conversation_id: 'con_fixture', user_id: 'usr_fixture', title: 'Hóa đơn',
      context: { invoice_id: 'inv_cups_0412' }, status: 'open', created_at: '', updated_at: '',
      messages: [{ message_id: 'msg_fixture', conversation_id: 'con_fixture', role: 'user', text: 'Kiểm tra hóa đơn', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }],
    }}
    bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()}
    onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  const card = await screen.findByRole('article', { name: 'Hóa đơn trong cuộc trò chuyện' })
  expect(within(card).getByRole('status')).toHaveTextContent('Đang điều tra')
  expect(within(card).getByRole('button', { name: 'Mở chi tiết hóa đơn' })).toBeEnabled()
  expect(within(card).queryByRole('button', { name: /^Duyệt|Từ chối/ })).toBeNull()
  expect(fetch.mock.calls.some(([url]) => /findings|jobs/.test(url))).toBe(false)
})

it('explains every hidden value, removes markup and labels untrusted codes, and hides the trace and actions on failed replies', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('[]'))))
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: '<img src=x onerror=alert(1)> PRICE_ABOVE_CONTRACT [?]', status: 'completed', citations: [{ tool_call_id: 'tool', values: ['đã kiểm'] }], unverified_values: ['999'], tables: [], proposed_actions: [], job_id: null, created_at: '' },
      { message_id: 'failed', conversation_id: 'con', role: 'assistant', text: 'Chưa trả lời được.', status: 'failed', citations: [], unverified_values: [], tables: [], proposed_actions: [{ kind: 'open_approval_queue', target_ids: [], label: 'Không được hiện' }], job_id: 'job_failed', created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(screen.getByText(/1 giá trị.*không.*nguồn.*ẩn/i)).toBeInTheDocument()
  expect(screen.getByText(/giá cao hơn hợp đồng chưa xác minh/)).toBeInTheDocument()
  expect(screen.queryByText(/\[\?\]/)).toBeNull()
  expect(screen.queryByText('999')).toBeNull()
  expect(screen.getByRole('button', { name: 'Hỏi lại' })).toBeEnabled()
  expect(screen.queryByRole('button', { name: 'Không được hiện' })).toBeNull()
  expect(document.querySelector('img')).toBeNull()
  expect(screen.queryByText(/<img src=x/)).toBeNull()
  expect(screen.getByText(/giá cao hơn hợp đồng/)).toBeInTheDocument()
  expect(screen.getByText('0/2000 ký tự')).toBeInTheDocument()
})

it('shows the stored citation values even when the answer formats a number differently', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('[]'))))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: 'Tổng 125.400.000đ.', status: 'completed', citations: [{ tool_call_id: 'tool', values: ['125400000'] }], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  // T15: no "Giá trị có nguồn" box; the formatted number itself is the clickable source.
  expect(screen.queryByText(/Giá trị có nguồn/)).toBeNull()
  expect(screen.getByRole('button', { name: /^125\.400\.000đ · / })).toBeInTheDocument()
  expect(screen.queryByText('tool')).toBeNull()
})

it('A1 counts only visible placeholders, never rejected citation metadata', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('[]'))))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: 'Đã kiểm tra', status: 'completed', citations: [], unverified_values: ['123', '456'], tables: [], proposed_actions: [], job_id: null, created_at: '' },
      { message_id: 'table', conversation_id: 'con', role: 'assistant', text: '[?]', status: 'completed', citations: [], unverified_values: ['1', '2', '3', '4'], tables: [{ title: 'Bảng', columns: ['Giá'], rows: [['[?]'], ['“Nguyên văn [?]”']], tool_call_id: 't' }], proposed_actions: [], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(screen.getAllByText(/giá trị.*ẩn/)).toHaveLength(1)
  expect(screen.getByText(/2 giá trị.*ẩn/)).toBeInTheDocument()
  expect(screen.getAllByText('chưa xác minh')).toHaveLength(2)
  expect(screen.getByText('“Nguyên văn [?]”')).toBeInTheDocument()
})

it('labels duplicate invoice actions using real invoice data and never underlines inside a longer number', async () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: '420042 inv_cups_0412 PRICE_ABOVE_CONTRACT', status: 'completed', citations: [{ tool_call_id: 't', values: ['42'] }], unverified_values: [], tables: [], proposed_actions: [
        { kind: 'open_invoice', target_ids: ['inv_cups_0412'], label: 'Mở hóa đơn' },
        { kind: 'open_invoice', target_ids: ['inv_milk_1180'], label: 'Mở hóa đơn' },
      ], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(await screen.findByRole('button', { name: /Mở hóa đơn.*00000412/ })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Mở hóa đơn.*00001180/ })).toBeInTheDocument()
  expect([...document.querySelectorAll('button[aria-label*=" · "]')]).toEqual([])
  expect(screen.queryByText(/inv_cups_0412/)).toBeNull()
  expect(screen.getByText(/420042/)).toHaveTextContent('giá cao hơn hợp đồng')
  expect(document.querySelector('article')).not.toHaveAttribute('aria-atomic', 'true')
})

it('restores composer focus after a send and offers no generic questions in a bot channel', async () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const qc = new QueryClient()
  const view = (sending: boolean) => <QueryClientProvider client={qc}><ChatView conversation={null} bot="tax" sending={sending} onSend={async () => false} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>
  const r = render(view(false))
  const input = screen.getByRole('textbox', { name: 'Nhắn Thuế' })
  input.focus()
  fireEvent.change(input, { target: { value: 'Câu hỏi' } })
  fireEvent.keyDown(input, { key: 'Enter' })
  r.rerender(view(true))
  r.rerender(view(false))
  await waitFor(() => expect(input).toHaveFocus())
  expect(screen.queryByRole('button', { name: 'Mặt hàng nào tăng giá?' })).toBeNull()
})

it('T10c4 underlines formatted numbers and translated reasons without citing longer numbers', () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: '7333333đ 7.333.333đ 7,333,333VND 73333330đ PRICE_ABOVE_CONTRACT', status: 'completed', citations: [{ tool_call_id: 'tool', values: ['7333333', 'PRICE_ABOVE_CONTRACT'] }], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect([...document.querySelectorAll('button[aria-label*=" · "]')].map((el) => el.textContent)).toEqual(['7333333đ', '7.333.333đ', '7,333,333VND', 'giá cao hơn hợp đồng'])
})

it('T10c4 joins a bot description without a double period', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/bots' ? Promise.resolve(new Response(JSON.stringify([{ bot_id: 'tax', active_version: 1, versions: [{ version: 1, status: 'active', manifest: { name: 'Thuế', description: 'Kiểm tra thuế.' } }] }]))) : fakeFetch(url, init)))
  render(<QueryClientProvider client={new QueryClient()}><ChatView conversation={null} bot="tax" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>)
  expect(await screen.findByText(/Kiểm tra thuế.*Câu trả lời/)).toHaveTextContent('Kiểm tra thuế. Câu trả lời')
})

it('T10c4 confines wrapping to prose and keeps badges and table amounts intact', async () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: { invoice_id: 'inv_milk_1180' }, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'answer', conversation_id: 'con', role: 'assistant', text: 'Nội dung rất dài', status: 'completed', citations: [], unverified_values: [], tables: [{ title: 'Bảng rộng', columns: ['Một', 'Hai', 'Ba', 'Bốn'], rows: [['7.333.333đ', 7333333, 'Đỏ', 'Dòng dài']], tool_call_id: 't' }], proposed_actions: [], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(screen.getByRole('main').className).not.toContain('[overflow-wrap:anywhere]')
  const card = await screen.findByRole('article', { name: 'Hóa đơn trong cuộc trò chuyện' })
  expect(within(card).getByText('Đỏ', { exact: true })).toHaveClass('shrink-0', 'whitespace-nowrap')
  expect(screen.getByRole('table')).not.toHaveClass('table-fixed')
  expect(screen.getByRole('figure')).toHaveClass('overflow-x-auto')
  for (const cell of screen.getAllByRole('cell')) expect(cell).toHaveClass('whitespace-nowrap')
})

it('T10c4 reserves header chip space for the complete money amount', async () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  render(<QueryClientProvider client={new QueryClient()}><ChatView conversation={null} invoiceId="inv_milk_1180" bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>)
  const header = screen.getByRole('main').querySelector('header')!
  const money = await within(header).findByText('33.480.000đ', { exact: true })
  expect(money).toHaveClass('shrink-0', 'whitespace-nowrap')
  expect(money.parentElement).not.toHaveClass('overflow-hidden')
  expect(within(header).getByText('Công ty Sữa Mẫu', { exact: true })).toHaveClass('truncate')
})

it('T10c6 keeps new chats at the top and scrolls only the message viewport on arrival', () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const intoView = vi.spyOn(Element.prototype, 'scrollIntoView')
  const focus = vi.spyOn(HTMLElement.prototype, 'focus')
  const qc = new QueryClient()
  const base = { conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open' as const, created_at: '', updated_at: '' }
  const message = { message_id: 'first', conversation_id: 'con', role: 'user' as const, text: 'First question', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }
  const view = (messages: Message[], id = 'con') => <QueryClientProvider client={qc}><ChatView conversation={{ ...base, conversation_id: id, messages }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>
  const r = render(view([]))
  expect(focus.mock.calls.length).toBeGreaterThan(0)
  for (const args of focus.mock.calls) expect(args).toEqual([{ preventScroll: true }])
  expect(screen.getByRole('main')).toHaveClass('min-h-0')
  expect(screen.getByRole('textbox').closest('form')!.parentElement!.parentElement).toHaveClass('overflow-y-auto', 'min-h-0')
  r.rerender(view([message]))
  const viewport = screen.getByText('First question').closest('ol')!.parentElement!
  Object.defineProperty(viewport, 'scrollHeight', { configurable: true, value: 900 })
  const target = screen.getByText('First question').closest('li')!
  vi.spyOn(target, 'getBoundingClientRect').mockReturnValue({ top: 140, bottom: 160 } as DOMRect)
  // The asked question stays pinned to the top while its answer arrives, whatever follows it.
  viewport.scrollTop = 100
  r.rerender(view([{ ...message, status: 'completed' }]))
  expect(viewport.scrollTop).toBe(240)
  viewport.scrollTop = 100
  r.rerender(view([message, { ...message, message_id: 'second', text: 'Second question' }]))
  expect(viewport.scrollTop).toBe(100)
  const scroll = vi.fn()
  viewport.scrollTo = scroll
  viewport.scrollTop = 100
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Các câu hỏi trong cuộc trò chuyện' })).getByRole('button', { name: 'First question' }))
  expect(scroll).toHaveBeenCalledWith({ top: 240, behavior: 'smooth' })
  viewport.scrollTop = 100
  r.rerender(view([message], 'another-chat'))
  expect(viewport.scrollTop).toBe(900)
  expect(intoView).not.toHaveBeenCalled()
  intoView.mockRestore()
  focus.mockRestore()
})

it('restores the attached order above messages, preserves business names and opens its pane', async () => {
  const po = { purchase_order_id: 'po_private', vendor_id: 'ven_private', vendor_name: 'Công ty Gate Foods', store_id: 'sto_private', store_name: 'Quán new goods', total_vnd: 5750000, status: 'received', lines: [{ sku: 'SKU_SECRET', name: 'Ly nhựa PP 500ml', quantity: '10', unit_price: '575000' }], goods_receipts: [{ purchase_order_id: 'po_private', lines: [{ sku: 'SKU_SECRET', quantity_received: '10' }] }], invoices: [] }
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/purchase-orders/po_private' ? Promise.resolve(new Response(JSON.stringify(po))) : fakeFetch(url, init)))
  const open = vi.fn()
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'con', user_id: 'usr', title: 'Đơn nhập', context: { bot_id: 'accounts-payable', purchase_order_id: 'po_private' }, status: 'open', created_at: '', updated_at: '', messages: [{ message_id: 'msg', conversation_id: 'con', role: 'user', text: 'tình trạng đơn này thế nào', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }] }}
    bot="accounts-payable" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} onOpenPurchaseOrder={open}
  /></QueryClientProvider>)
  const card = await screen.findByRole('article', { name: 'Đơn nhập hàng trong cuộc trò chuyện' })
  await waitFor(() => expect(card).toHaveTextContent('Công ty Gate Foods'))
  expect(card).toHaveTextContent('Quán new goods')
  expect(card).toHaveTextContent('5.750.000')
  expect(card).toHaveTextContent('Đặt 10 · Đã nhận 10')
  expect(card.textContent).not.toMatch(/po_private|sto_private|SKU_SECRET|received/)
  expect(card.compareDocumentPosition(screen.getByText('tình trạng đơn này thế nào')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  fireEvent.click(within(card).getByRole('button', { name: 'Mở chi tiết đơn nhập hàng' }))
  expect(open).toHaveBeenCalledWith('po_private')
})

it('lets the user retry an attached order read without losing the question', async () => {
  let fail = true
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/purchase-orders/po_retry'
    ? Promise.resolve(new Response(JSON.stringify(fail ? { code: 'UPSTREAM_UNAVAILABLE' } : { vendor_name: 'Bao bì Việt', store_name: 'Quán Một', total_vnd: 5750000, status: 'open', lines: [], goods_receipts: [] }), { status: fail ? 503 : 200 }))
    : fakeFetch(url, init)))
  render(<QueryClientProvider client={new QueryClient()}><ChatView conversation={null} purchaseOrderId="po_retry" bot="accounts-payable" sending={false} draftText="Câu hỏi đang soạn" onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} onOpenPurchaseOrder={vi.fn()} /></QueryClientProvider>)
  const retry = await screen.findByRole('button', { name: 'Thử tải lại đơn nhập hàng' })
  expect(screen.getByRole('textbox', { name: 'Nhắn Công nợ phải trả' })).toHaveValue('Câu hỏi đang soạn')
  fail = false
  fireEvent.click(retry)
  expect(await screen.findByText('Bao bì Việt')).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'Nhắn Công nợ phải trả' })).toHaveValue('Câu hỏi đang soạn')
})

it('T18 keeps specialist chats unchanged and never offers a coordinator analysis command there', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Lan', role: 'owner', store_ids: [] } })
  const fetch = vi.fn(fakeFetch)
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'cnv_tax', user_id: 'usr_fixture', title: 'Hỏi Thuế', context: { bot_id: 'tax' }, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'q', conversation_id: 'cnv_tax', role: 'user', text: 'Tuần sau chi gì cho quán 3?', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' },
    ] }} bot="tax" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(await screen.findByRole('heading', { name: 'Thuế', level: 1 })).toBeVisible()
  expect(screen.getByRole('textbox', { name: 'Nhắn Thuế' })).toBeEnabled()
  expect(screen.queryByRole('region', { name: 'Đề xuất phân tích' })).toBeNull()
  expect(fetch.mock.calls.some(([url]) => url.includes('/analysis'))).toBe(false)
})

it('T18 offers exactly one code-built start action for the latest daily answer', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Lan', role: 'owner', store_ids: [] } })
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.endsWith('/analysis') ? Promise.resolve(new Response(JSON.stringify({ proposal: { invoice_ids: ['inv_a'], count: 1, summary: '1 hóa đơn chưa phân tích.', label: 'Phân tích 1 hóa đơn mới' }, batches: [] }))) : fakeFetch(url, init)))
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'cnv_day', user_id: 'usr_fixture', title: 'Hôm nay', context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'q', conversation_id: 'cnv_day', role: 'user', text: 'Hôm nay có gì?', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' },
      { message_id: 'a', conversation_id: 'cnv_day', role: 'assistant', text: 'Đã nhận hóa đơn.', status: 'completed', citations: [], unverified_values: [], tables: [], proposed_actions: [{kind: 'open_approval_queue', target_ids: [], label: 'Mở hàng chờ duyệt'}], job_id: null, created_at: '' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(await screen.findByRole('button', { name: 'Phân tích 1 hóa đơn mới' })).toBeEnabled()
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Mở hàng chờ duyệt' })).toBeNull())
  expect(screen.getByText('Đã nhận hóa đơn.')).toBeVisible()
})

it('T20 dates saved answer tables and leaves the original figures and composer available', () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const r = render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'saved', user_id: 'u', title: 'Hôm nay', context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'saved', conversation_id: 'saved', role: 'assistant', text: 'Đang kiểm tra 18', status: 'completed', citations: [], unverified_values: [], tables: [{ title: 'Hóa đơn', columns: ['Trạng thái', 'Số lượng'], rows: [['investigating', 18]], tool_call_id: 'call' }], proposed_actions: [], job_id: null, created_at: '2026-12-01T01:24:00Z' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  expect(screen.getByText(/Bản lưu lúc 08:24.*01\/12/)).toBeVisible()
  expect(screen.getByText('Đang kiểm tra 18')).toBeVisible()
  expect(within(screen.getByRole('table')).getByText('18')).toBeVisible()
  expect(r.container.querySelector('form')?.parentElement).toHaveClass('shrink-0')
})

it('T20 follows an asynchronously growing batch without pulling a reader away from older messages', () => {
  let resize: (() => void) | undefined
  vi.stubGlobal('ResizeObserver', class { constructor(callback: () => void) { resize = callback } observe() {} disconnect() {} })
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const r = render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{ conversation_id: 'grow', user_id: 'u', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [
      { message_id: 'result', conversation_id: 'grow', role: 'assistant', text: 'Kết quả đã lưu', status: 'completed', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '2026-12-01T01:24:00Z' },
    ] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  const viewport = r.container.querySelector('ol')!.parentElement!
  Object.defineProperty(viewport, 'scrollHeight', { value: 300, configurable: true })
  Object.defineProperty(viewport, 'clientHeight', { value: 100 })
  resize!()
  expect(viewport.scrollTop).toBe(300)
  viewport.scrollTop = 0
  fireEvent.scroll(viewport)
  Object.defineProperty(viewport, 'scrollHeight', { value: 500 })
  resize!()
  expect(viewport.scrollTop).toBe(0)
  viewport.scrollTop = 400
  fireEvent.scroll(viewport)
  resize!()
  expect(viewport.scrollTop).toBe(500)
})

it('shows the question with a sending status from the click until the server echoes it', () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const qc = new QueryClient()
  const view = (sending: boolean, messages: Message[] = []) => <QueryClientProvider client={qc}><ChatView conversation={messages.length ? { conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open' as const, created_at: '', updated_at: '', messages } : null} bot="chief-accountant" sending={sending} sendingText="Tuần sau chi gì cho quán 3?" onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>
  const r = render(view(true))
  expect(screen.getByText('Tuần sau chi gì cho quán 3?')).toBeInTheDocument()
  expect(screen.getByRole('status', { name: '' })).toHaveTextContent('Đang gửi câu hỏi…')
  r.rerender(view(true, [{ message_id: 'm1', conversation_id: 'con', role: 'user', text: 'Tuần sau chi gì cho quán 3?', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }]))
  expect(screen.getAllByText('Tuần sau chi gì cho quán 3?')).toHaveLength(1)
  expect(screen.queryByText('Đang gửi câu hỏi…')).toBeNull()
})

it('does not add a top status bar while an answer is being written', () => {
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
  const base = { message_id: 'q', conversation_id: 'con', role: 'user' as const, text: 'Hỏi', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }
  render(<QueryClientProvider client={new QueryClient()}><ChatView conversation={{ conversation_id: 'con', user_id: 'usr', title: null, context: null, status: 'open', created_at: '', updated_at: '', messages: [base, { ...base, message_id: 'a', role: 'assistant', text: '', status: 'pending' }] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()} onUpload={vi.fn()} onOpenInvoice={vi.fn()} /></QueryClientProvider>)
  expect(screen.queryByText('Đang chờ câu trả lời. Bạn có thể làm mới tiến trình.')).toBeNull()
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' }).closest('form')!.querySelector('button[type="submit"]')).toBeDisabled()
})
