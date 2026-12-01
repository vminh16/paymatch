import { StrictMode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../App'
import { ApiError } from '../api/http'
import type { ConversationDetail, Message } from '../api/types'
import { saveSession } from '../lib/session'
import { fakeFetch } from '../test/api-fixtures'

const ts = '2026-11-29T09:00:00Z'
const base: ConversationDetail = { conversation_id: 'cnv_live', user_id: 'usr_live', title: 'Hỏi dữ liệu', status: 'open', context: null, created_at: ts, updated_at: ts, messages: [] }
const question: Message = { message_id: 'msg_user', conversation_id: base.conversation_id, role: 'user', text: 'Cần trả gì?', status: null, citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: 'job_live', created_at: ts }
const pending: Message = { ...question, message_id: 'msg_reply', role: 'assistant', status: 'pending', text: '' }
const response = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))
const frame = (event: string, data: object, id = event) => new TextEncoder().encode(`event: ${event}\nid: ${id}\ndata: ${JSON.stringify({ job_id: 'job_live', at: ts, ...data })}\n\n`)

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); sessionStorage.clear() })
function session(role: 'owner' | 'accountant' | 'store_manager') {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_live', name: 'Lan', role, store_ids: ['sto_q1'] } })
}
function mount() { return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}><App /></QueryClientProvider>) }

it.each(['owner', 'accountant', 'store_manager'] as const)('recovers pending after reload, streams a draft, then reads only the verified reply for %s', async (role) => {
  session(role)
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let current = { ...base, messages: [question, pending] }
  let stream!: ReadableStreamDefaultController<Uint8Array>
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(current)
    if (url === '/m/jobs/job_live/events') return Promise.resolve(new Response(new ReadableStream<Uint8Array>({ start(c) { stream = c } })))
    if (url === '/m/jobs/job_live') return response({ job_id: 'job_live', bot_states: [] })
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeDisabled()
  await waitFor(() => expect(stream).toBeDefined())
  act(() => { stream.enqueue(frame('bot.started', { bot_id: 'tax' })); stream.enqueue(frame('bot.tool_called', { bot_id: 'tax', tool_id: 'tax_id_lookup' })); stream.enqueue(frame('answer.delta', { text_delta: 'Chưa kiểm 999' })); stream.enqueue(frame('answer.delta', { text_delta: 'Chưa kiểm 999' })) })
  expect(await screen.findByText('Bản nháp chưa kiểm nguồn')).toBeInTheDocument()
  expect(screen.getByText('Chưa kiểm 999')).toBeInTheDocument()
  expect(screen.queryByText(/Đã hỏi/)).toBeNull()
  current = { ...base, messages: [question, { ...pending, status: 'completed', text: 'Đã đối chiếu 42 [?]', unverified_values: ['999'], citations: [{ tool_call_id: 'tcl_source', values: ['42'] }] }] }
  act(() => { stream.enqueue(frame('bot.finished', { bot_id: 'tax' })); stream.enqueue(frame('job.completed', {})); stream.close() })
  expect(await screen.findByText('42', { selector: 'mark' })).toBeInTheDocument()
  expect(screen.queryByText('Chưa kiểm 999')).toBeNull()
  expect(screen.queryByText('Bản nháp chưa kiểm nguồn')).toBeNull()
  expect(screen.getByText(/1 giá trị.*ẩn/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Đã hỏi 1 bot/ })).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeEnabled()
  if (role === 'store_manager') expect(fetch.mock.calls.some(([url]) => /approval-queue|\/findings|\/vendors|\/invoice.*\/jobs/.test(url))).toBe(false)
})

it.each([403, 404, 409, 422, 500, 'network'] as const)('keeps the question and explains send refusal %s', async (status) => {
  session('store_manager')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url === '/m/conversations/cnv_live/messages') return status === 'network' ? Promise.reject(new TypeError('offline')) : response({ code: status === 403 ? 'ROLE_NOT_ALLOWED' : status === 409 ? 'INVALID_STATE' : status === 422 ? 'VALIDATION_FAILED' : 'NOT_FOUND' }, status)
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Giữ câu hỏi này' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  expect(await screen.findByRole('alert')).not.toBeEmptyDOMElement()
  expect(input).toHaveValue('Giữ câu hỏi này')
  if (status === 409) expect(input).toBeDisabled()
  if (status === 500 || status === 'network') expect(screen.getByRole('alert')).toHaveTextContent('Chưa rõ')
})

it('blocks double submission and archives through the server without invoking the model', async () => {
  session('accountant')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let resolve!: (response: Response) => void
  let current = base
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [current], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(current)
    if (url === '/m/conversations/cnv_live/messages') return new Promise<Response>((r) => { resolve = r })
    if (url === '/m/conversations/cnv_live:archive') { current = { ...base, status: 'archived' }; return response(current) }
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Thử chậm' } })
  fireEvent.keyDown(input, { key: 'Enter' })
  fireEvent.keyDown(input, { key: 'Enter' })
  await waitFor(() => expect(resolve).toBeDefined())
  expect(fetch.mock.calls.filter(([url]) => url.endsWith('/messages'))).toHaveLength(1)
  await act(async () => resolve(new Response(JSON.stringify({ message_id: 'u', reply_message_id: 'a', job_id: 'job_live' }), { status: 202 })))
  fireEvent.click(await screen.findByRole('button', { name: 'Lưu trữ' }))
  expect(await screen.findByText(/Cuộc trò chuyện đã lưu trữ/)).toBeInTheDocument()
  expect(input).toBeDisabled()
})

it('offers only active question-capable bots, including a tenant bot, with its manifest name', async () => {
  session('store_manager')
  const bot = { bot_id: 'tenant-helper', scope: 'tenant', enabled: true, archived: false, active_version: 1, versions: [{ version: 1, status: 'active', manifest: { id: 'tenant-helper', name: 'Trợ lý riêng', description: 'Tra cứu của quán', task_types: ['question'] } }] }
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [{ ...base, title: null }], next_cursor: null })
    if (url === '/m/bots') return response([bot, { ...bot, bot_id: 'disabled', enabled: false }, { ...bot, bot_id: 'archived', archived: true }, { ...bot, bot_id: 'no-version', active_version: null }, { ...bot, bot_id: 'draft', versions: [{ ...bot.versions[0], status: 'draft' }] }, { ...bot, bot_id: 'investigator', versions: [{ ...bot.versions[0], manifest: { ...bot.versions[0].manifest, task_types: ['investigate_invoice'] } }] }])
    if (url === '/m/conversations' && init?.method === 'POST') return response({ code: 'VALIDATION_FAILED', detail: 'Bot không tồn tại hoặc không hoạt động.', errors: [{ field: 'context.bot_id', code: 'invalid' }] }, 400)
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  const panel = within(await screen.findByRole('complementary', { name: 'Trò chuyện' }))
  expect(await panel.findByRole('button', { name: /Trợ lý riêng/ })).toBeInTheDocument()
  expect(panel.getAllByRole('button').filter((b) => b.textContent?.includes('Trợ lý riêng'))).toHaveLength(1)
  expect(panel.getByText('Cuộc trò chuyện')).toBeInTheDocument()
  fireEvent.click(panel.getByRole('button', { name: /Trợ lý riêng/ }))
  expect(await screen.findByRole('heading', { level: 1, name: 'Trợ lý riêng' })).toBeInTheDocument()
  const input = screen.getByRole('textbox', { name: 'Nhắn Trợ lý riêng' })
  fireEvent.change(input, { target: { value: 'Tra cứu' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Bot không tồn tại hoặc không hoạt động.')
  const post = fetch.mock.calls.find(([url, init]) => url === '/m/conversations' && init?.method === 'POST')
  expect(JSON.parse(String(post?.[1]?.body)).context).toEqual({ bot_id: 'tenant-helper' })
})

it('falls back to stored messages after an SSE drop and refreshes pending work when the tab returns', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let current = { ...base, messages: [question, pending] }
  let stream!: ReadableStreamDefaultController<Uint8Array>
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(current)
    if (url === '/m/jobs/job_live/events') return stream ? Promise.reject(new TypeError('dropped')) : Promise.resolve(new Response(new ReadableStream<Uint8Array>({ start(c) { stream = c } })))
    if (url === '/m/jobs/job_live') return response({ job_id: 'job_live', bot_states: [] })
    return fakeFetch(url, init)
  }))
  mount()
  await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  await waitFor(() => expect(stream).toBeDefined())
  current = { ...base, messages: [question, { ...pending, status: 'completed', text: 'Kết quả lưu trên máy chủ' }] }
  act(() => stream.error(new TypeError('dropped')))
  expect(await screen.findByText('Kết quả lưu trên máy chủ', {}, { timeout: 6500 })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Đã hỏi/ })).toBeNull()
  fireEvent(document, new Event('visibilitychange'))
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeEnabled()
}, 10000)

it.each(['owner', 'accountant', 'store_manager'] as const)('opens proposed actions in normal panes and never writes on navigation for %s', async (role) => {
  session(role)
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  const actions: Message['proposed_actions'] = [
    { kind: 'open_invoice', target_ids: ['inv_milk_1180'], label: 'Mở hóa đơn' },
    { kind: 'open_approval_queue', target_ids: [], label: 'Mở hàng chờ duyệt' },
    { kind: 'preview_bulk_approval', target_ids: ['inv_milk_1180'], label: 'Xem trước duyệt hàng loạt' },
    { kind: 'open_vendor', target_ids: ['ven_1'], label: 'Mở nhà cung cấp' },
    { kind: 'open_account_change', target_ids: ['ven_1'], label: 'Mở yêu cầu đổi tài khoản' },
    { kind: 'reinvestigate_invoice', target_ids: ['inv_milk_1180'], label: 'Điều tra lại hóa đơn' },
  ]
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, messages: [question, { ...pending, status: 'completed', text: 'Hãy xem dữ liệu gốc.', job_id: null, proposed_actions: actions }] })
    if (url === '/m/vendors/ven_1') return response({ name: 'Nhà cung cấp từ API', phone_on_file_masked: '••1234', accounts: [] })
    if (url.startsWith('/m/vendor-verifications?')) return response({ items: [], next_cursor: null })
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  const article = within((await screen.findByText('Hãy xem dữ liệu gốc.')).closest('article')!)
  for (const action of actions) {
    if (role === 'store_manager' && action.kind !== 'open_invoice' || role === 'accountant' && action.kind === 'preview_bulk_approval') {
      expect(article.queryByRole('button', { name: action.label })).toBeNull()
      continue
    }
    fireEvent.click(article.getByRole('button', { name: action.label }))
    const title = action.kind === 'open_vendor' || action.kind === 'open_account_change' ? 'Nhà cung cấp' : action.kind === 'preview_bulk_approval' ? 'Duyệt hàng loạt' : action.kind === 'open_approval_queue' ? 'Hàng chờ duyệt' : 'Hóa đơn'
    expect(await screen.findByRole('complementary', { name: title })).toBeInTheDocument()
    if (action.kind === 'open_account_change') expect(await screen.findByText('Yêu cầu đổi tài khoản')).toBeInTheDocument()
    expect(fetch.mock.calls.filter(([url, init]) => init?.method === 'POST' && url !== '/m/approval-batches:preview')).toHaveLength(0)
    fireEvent.click(within(screen.getByRole('complementary', { name: title })).getByRole('button', { name: /^Đóng$/ }))
    await waitFor(() => expect(screen.queryByRole('complementary', { name: title })).toBeNull())
  }
})

for (const role of ['owner', 'accountant', 'store_manager'] as const) {
  it.each([403, 404, 409, 422, 500, 'network'] as const)(`shows readable conversation and list errors for ${role}: %s`, async (status) => {
    session(role)
    sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url.startsWith('/m/conversations')) return status === 'network' ? Promise.reject(new TypeError('offline')) : response({ code: status === 403 ? 'ROLE_NOT_ALLOWED' : status === 409 ? 'INVALID_STATE' : status === 422 ? 'VALIDATION_FAILED' : 'NOT_FOUND', detail: 'English server failure' }, status)
      return fakeFetch(url, init)
    }))
    mount()
    const main = within(screen.getByRole('main'))
    expect(await main.findByRole('alert')).not.toHaveTextContent(/English|NOT_FOUND|ROLE_NOT_ALLOWED|INVALID_STATE|VALIDATION_FAILED/)
    expect(main.queryByRole('textbox')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
    const list = within(await screen.findByRole('complementary', { name: 'Trò chuyện' }))
    expect(await list.findByRole('alert')).not.toHaveTextContent(/English|NOT_FOUND|ROLE_NOT_ALLOWED|INVALID_STATE|VALIDATION_FAILED/)
    expect(list.getByRole('button', { name: 'Tải lại dữ liệu' })).toBeEnabled()
  })
}

it.each(['owner', 'accountant', 'store_manager'] as const)('announces loading and offers only meaningful empty-chat suggestions for %s', async (role) => {
  session(role)
  let finish!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return new Promise<Response>((r) => { finish = r })
    return fakeFetch(url, init)
  }))
  mount()
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  expect(await screen.findByText('Đang tải hội thoại…')).toBeInTheDocument()
  await waitFor(() => expect(finish).toBeDefined())
  await act(async () => finish(new Response(JSON.stringify({ items: [], next_cursor: null }))))
  expect(await screen.findByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Mặt hàng nào tăng giá?' })).toBeEnabled()
  expect(screen.queryByRole('button', { name: 'Số dư có đủ trả các khoản đang chờ không?' }) === null).toBe(role === 'store_manager')
})

it('clears text only when a reread confirms an uncertain send was stored', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let current = base
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(current)
    if (url === '/m/conversations/cnv_live/messages') {
      current = { ...base, messages: [question, pending] }
      return Promise.reject(new TypeError('response lost'))
    }
    return fakeFetch(url, init)
  }))
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: question.text } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  expect(await screen.findByText(question.text, { selector: 'p' })).toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue(''))
  expect(screen.getByRole('button', { name: 'Gửi' })).toBeDisabled()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('A6 clears a send error after a successful explicit refresh', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url.endsWith('/messages')) return response({ code: 'VALIDATION_FAILED' }, 422)
    return fakeFetch(url, init)
  }))
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Câu hỏi' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  expect(input).toHaveValue('Câu hỏi')
})

it('A7 distinguishes a failed bot catalog from an unsupported bot and retries', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let failed = true
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, context: { bot_id: 'tax' } })
    if (url === '/m/bots' && failed) return response({ code: 'UNAVAILABLE' }, 503)
    return fakeFetch(url, init)
  }))
  mount()
  expect(await screen.findByText(/Không tải được danh sách bot/)).toBeInTheDocument()
  expect(screen.queryByText(/Bot này hiện không nhận/)).toBeNull()
  failed = false
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Thuế' })).toBeEnabled())
})

it('A9 reuses a created conversation after a definitive send refusal', async () => {
  session('owner')
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return response(base, 201)
    if (url.endsWith('/messages')) return response({ code: 'VALIDATION_FAILED' }, 422)
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Câu hỏi một' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await screen.findByRole('alert')
  await waitFor(() => expect(input).toBeEnabled())
  fireEvent.change(input, { target: { value: 'Câu hỏi đã sửa' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(fetch.mock.calls.filter(([url]) => url.endsWith('/messages'))).toHaveLength(2))
  expect(fetch.mock.calls.filter(([url, init]) => url === '/m/conversations' && init?.method === 'POST')).toHaveLength(1)
})

it('A8 keeps late archive errors and drafts with their conversation', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  const other = { ...base, conversation_id: 'cnv_other', title: 'Hội thoại khác' }
  let reject!: (error: Error) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base, other], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url === '/m/conversations/cnv_other') return response(other)
    if (url.endsWith(':archive')) return new Promise<Response>((_, r) => { reject = r })
    return fakeFetch(url, init)
  }))
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Nháp riêng' } })
  fireEvent.click(screen.getByRole('button', { name: 'Lưu trữ' }))
  await waitFor(() => expect(reject).toBeDefined())
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  fireEvent.click(await screen.findByRole('button', { name: /Hội thoại khác$/ }))
  await waitFor(() => expect(screen.getByRole('main')).toHaveTextContent('Hội thoại khác'))
  await act(async () => reject(new ApiError(422, 'VALIDATION_FAILED', 'Không thể lưu trữ')))
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeEnabled())
  expect(within(screen.getByRole('main')).queryByRole('alert')).toBeNull()
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('')
  fireEvent.click(screen.getAllByText('Hỏi dữ liệu').at(-1)!.closest('button')!)
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Nháp riêng'))
  expect(within(screen.getByRole('main')).getByRole('alert')).toHaveTextContent('Không thể lưu trữ')
})

it('A3 navigates during a hung send, survives reload, rereads and resends with the same key', async () => {
  vi.stubEnv('VITE_HTTP_TIMEOUT_MS', '250')
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let hang = true
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url.endsWith('/messages')) return hang ? new Promise<Response>(() => {}) : response({ message_id: 'msg', job_id: 'job_live', reply_message_id: 'reply' }, 202)
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  const r = mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Câu hỏi không mất' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.endsWith('/messages'))).toBe(true))
  fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  expect(await screen.findByRole('heading', { name: 'Nhắn Kế toán trưởng' })).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeEnabled()
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  fireEvent.click(screen.getAllByText('Hỏi dữ liệu').at(-1)!.closest('button')!)
  expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ')
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Câu hỏi không mất')
  r.unmount()
  mount()
  expect(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Câu hỏi không mất')
  hang = false
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Gửi' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(fetch.mock.calls.filter(([url]) => url.endsWith('/messages'))).toHaveLength(2))
  const keys = fetch.mock.calls.filter(([url]) => url.endsWith('/messages')).map(([, init]) => (init!.headers as Record<string, string>)['Idempotency-Key'])
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
  vi.unstubAllEnvs()
})

it('keeps an unknown send outcome explicit when the reread also fails', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let failed = false
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return failed ? Promise.reject(new TypeError('offline')) : response(base)
    if (url.endsWith('/messages')) { failed = true; return Promise.reject(new TypeError('offline')) }
    return fakeFetch(url, init)
  }))
  mount()
  const input = await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' })
  fireEvent.change(input, { target: { value: 'Giữ nguyên' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/Chưa rõ.*Không tải/))
  expect(input).toHaveValue('Giữ nguyên')
})

it.each(['bot', 'invoice'] as const)('T10c4 archived %s drafts never become a send target again, including after reload', async (target) => {
  session('owner')
  let current: ConversationDetail = { ...base, context: target === 'bot' ? { bot_id: 'tax' } : { invoice_id: 'inv_milk_1180' } }
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: fetch.mock.calls.some(([u, i]) => u === '/m/conversations' && i?.method === 'POST') ? [current] : [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') { current = { ...current, conversation_id: fetch.mock.calls.filter(([u, i]) => u === '/m/conversations' && i?.method === 'POST').length === 1 ? 'cnv_live' : 'cnv_new', status: 'open' }; return response(current, 201) }
    if (url === '/m/conversations/cnv_live' || url === '/m/conversations/cnv_new') return response(current)
    if (url.endsWith('/messages')) return response({ message_id: 'u', reply_message_id: 'a', job_id: 'j' }, 202)
    if (url.endsWith(':archive')) { current = { ...current, status: 'archived' }; return response(current) }
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  const r = mount()
  const botName = target === 'bot' ? 'Thuế' : 'Kế toán trưởng'
  const openTarget = async () => {
    const panel = target === 'bot' ? 'Trò chuyện' : 'Hóa đơn'
    if (!screen.queryAllByRole('complementary', { name: panel }).length) fireEvent.click(screen.getByRole('button', { name: panel }))
    if (target === 'bot') fireEvent.click(await screen.findByRole('button', { name: /^Thuế/ }))
    else fireEvent.click(await screen.findByRole('button', { name: /Công ty Sữa Mẫu.*00001180/ }))
  }
  await openTarget()
  fireEvent.change(await screen.findByRole('textbox', { name: `Nhắn ${botName}` }), { target: { value: 'Hỏi thuế' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 30)) })
  const archiveButton = await screen.findByRole('button', { name: 'Lưu trữ' })
  await waitFor(() => expect(archiveButton).toBeEnabled())
  fireEvent.click(archiveButton)
  await screen.findByText(/Cuộc trò chuyện đã lưu trữ/)
  await openTarget()
  expect(await screen.findByRole('textbox', { name: `Nhắn ${botName}` })).toBeEnabled()
  fireEvent.change(screen.getByRole('textbox', { name: `Nhắn ${botName}` }), { target: { value: 'Hỏi mới' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(fetch.mock.calls.filter(([url, init]) => url === '/m/conversations' && init?.method === 'POST')).toHaveLength(2))
  r.unmount()
  mount()
  await waitFor(() => expect(screen.getByRole('textbox', { name: `Nhắn ${botName}` })).toBeEnabled())
})

it.each(['refused', 'timeout'] as const)('T10c4 surfaces a late %s in a new draft and reopens its question after reload', async (kind) => {
  vi.stubEnv('VITE_HTTP_TIMEOUT_MS', '100')
  session('owner')
  let finish!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return response(base, 201)
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url.endsWith('/messages')) return new Promise<Response>((r) => { finish = r })
    return fakeFetch(url, init)
  }))
  const r = mount()
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: 'Câu hỏi bị bỏ lại' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(finish).toBeDefined())
  fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  if (kind === 'refused') await act(async () => finish(new Response(JSON.stringify({ code: 'VALIDATION_FAILED' }), { status: 422 })))
  const back = await screen.findByRole('button', { name: /Quay lại câu hỏi/ })
  expect(back.closest('[role="alert"]')).toHaveTextContent(kind === 'timeout' ? 'Chưa rõ' : 'câu hỏi')
  r.unmount()
  mount()
  fireEvent.click(await screen.findByRole('button', { name: /Quay lại câu hỏi/ }))
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Câu hỏi bị bỏ lại')
  if (kind === 'timeout') {
    expect(screen.getByRole('alert')).toHaveTextContent('Chưa rõ')
    fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Gửi' })).toBeEnabled())
    expect(screen.getByRole('alert')).not.toHaveTextContent('Hãy làm mới')
  }
})

it('T10c4 replays confirmed bot participation under StrictMode on reload and reopen', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, messages: [{ ...pending, status: 'completed', text: '42', citations: [{ tool_call_id: 't', values: ['42'] }] }] })
    if (url === '/m/jobs/job_live') return response({ job_id: 'job_live', status: 'completed', bot_states: [] })
    if (url === '/m/jobs/job_live/events') return Promise.resolve(new Response(new ReadableStream<Uint8Array>({ start(c) { c.enqueue(frame('bot.started', { bot_id: 'tax' })); c.enqueue(frame('bot.finished', { bot_id: 'tax' })); c.enqueue(frame('job.completed', {})); c.close() } })))
    return fakeFetch(url, init)
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  render(<StrictMode><QueryClientProvider client={client}><App /></QueryClientProvider></StrictMode>)
  expect(await screen.findByRole('button', { name: /Đã hỏi 1 bot/ })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  fireEvent.click((await screen.findAllByRole('button', { name: /Hỏi dữ liệu$/ })).at(-1)!)
  expect(await screen.findByRole('button', { name: /Đã hỏi 1 bot/ })).toBeInTheDocument()
})

it('T10c4 refresh retries failed invoice context before enabling questions', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  let failed = true
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, context: { invoice_id: 'inv_milk_1180' } })
    if (url === '/m/invoices/inv_milk_1180' && failed) return response({ code: 'ROLE_NOT_ALLOWED' }, 403)
    return fakeFetch(url, init)
  }))
  mount()
  expect(await screen.findByText(/Chưa tải được hóa đơn trong bối cảnh/)).toBeInTheDocument()
  failed = false
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeEnabled())
  expect(screen.queryByText(/Chưa tải được hóa đơn trong bối cảnh/)).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('T10c4 restores focus when the first reply enables the replacement composer', async () => {
  session('owner')
  let sent = false
  let done = false
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: sent ? [base] : [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return response(base, 201)
    if (url === '/m/conversations/cnv_live') return response({ ...base, messages: sent ? [question, { ...pending, status: done ? 'completed' : 'pending', text: done ? 'Xong' : '' }] : [] })
    if (url.endsWith('/messages')) { sent = true; return response({ message_id: 'u', reply_message_id: 'a', job_id: 'job_live' }, 202) }
    return fakeFetch(url, init)
  }))
  mount()
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: question.text } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toBeDisabled())
  await screen.findByText(question.text, { selector: 'p' })
  done = true
  fireEvent.click(screen.getByRole('button', { name: 'Làm mới hội thoại' }))
  await screen.findByText('Xong')
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveFocus())
})

it('T10c4 sign-out clears saved drafts and late failures cannot restore them', async () => {
  session('owner')
  let finish!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return new Promise<Response>((r) => { finish = r })
    return fakeFetch(url, init)
  }))
  mount()
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: 'Thông tin riêng' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(finish).toBeDefined())
  fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
  fireEvent.click(await screen.findByRole('menuitem', { name: 'Đăng xuất' }))
  await waitFor(() => expect(Object.keys(sessionStorage).filter((k) => k.startsWith('paymatch.chat'))).toEqual([]))
  await act(async () => finish(new Response(JSON.stringify({ code: 'VALIDATION_FAILED' }), { status: 422 })))
  expect(Object.keys(sessionStorage).filter((k) => k.startsWith('paymatch.chat'))).toEqual([])
})

it('T10c4 successful reread replaces the refresh instruction with same-key recovery', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url.endsWith('/messages')) return response({ code: 'UNAVAILABLE' }, 500)
    return fakeFetch(url, init)
  }))
  mount()
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: 'Câu hỏi chưa xác nhận' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Gửi' })).toBeEnabled())
  expect(screen.getByRole('alert')).toHaveTextContent('Chưa rõ')
  expect(screen.getByRole('alert')).not.toHaveTextContent('Hãy làm mới')
  expect(screen.getByRole('alert')).toHaveTextContent('cùng mã yêu cầu')
})

it('T10c4 discards an archived send target restored from an older saved draft', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  sessionStorage.setItem('paymatch.chat-work.usr_live', JSON.stringify({ 'draft-tax--': { text: '', createdId: 'cnv_live' } }))
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [{ ...base, status: 'archived', context: { bot_id: 'tax' } }], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, status: 'archived', context: { bot_id: 'tax' } })
    if (url === '/m/conversations' && init?.method === 'POST') return response({ ...base, conversation_id: 'cnv_new', context: { bot_id: 'tax' } }, 201)
    if (url.endsWith('/messages')) return response({ code: 'VALIDATION_FAILED' }, 422)
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  mount()
  await screen.findByText(/Cuộc trò chuyện đã lưu trữ/)
  fireEvent.click(screen.getByRole('button', { name: 'Trò chuyện' }))
  fireEvent.click(await screen.findByRole('button', { name: /^Thuế/ }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Nhắn Thuế' }), { target: { value: 'Câu hỏi mới' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await screen.findByRole('alert')
  expect(fetch.mock.calls.some(([url, init]) => url === '/m/conversations' && init?.method === 'POST')).toBe(true)
  expect(fetch.mock.calls.some(([url]) => url === '/m/conversations/cnv_live/messages')).toBe(false)
})

it('T10c5 clamps a 2000-character failed question preview and restores its full text', async () => {
  session('owner')
  let finish!: (r: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return response(base, 201)
    if (url.endsWith('/messages')) return new Promise<Response>((r) => { finish = r })
    return fakeFetch(url, init)
  }))
  mount()
  const text = 'Q'.repeat(2000)
  fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(finish).toBeDefined())
  fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  await act(async () => finish(new Response('{"code":"VALIDATION_FAILED"}', { status: 422 })))
  const back = await screen.findByRole('button', { name: /Quay lại câu hỏi/ })
  expect(back.textContent!.length).toBeLessThan(150)
  expect(back).toHaveClass('max-w-full')
  expect(back.querySelector('span')).toHaveClass('truncate')
  fireEvent.click(back)
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue(text)
})

it('T10c5 names the conversation when an archive error has no question', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(base)
    if (url.endsWith(':archive')) return response({ code: 'VALIDATION_FAILED' }, 422)
    return fakeFetch(url, init)
  }))
  mount()
  fireEvent.click(await screen.findByRole('button', { name: 'Lưu trữ' }))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  const back = await screen.findByRole('button', { name: 'Quay lại hội thoại: Hỏi dữ liệu' })
  fireEvent.click(back)
  expect(await screen.findByRole('button', { name: 'Lưu trữ' })).toBeInTheDocument()
  expect(within(screen.getByRole('main')).getByRole('alert')).toBeInTheDocument()
})

it('T10c5 groups background errors with a count and dismisses them without losing questions', async () => {
  session('owner')
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [], next_cursor: null })
    if (url === '/m/conversations' && init?.method === 'POST') return response({ code: 'VALIDATION_FAILED' }, 422)
    return fakeFetch(url, init)
  }))
  mount()
  for (const text of ['Câu đầu', 'Câu thứ hai', 'Câu thứ ba']) {
    fireEvent.change(await screen.findByRole('textbox', { name: 'Nhắn Kế toán trưởng' }), { target: { value: text } })
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
    await waitFor(() => expect(within(screen.getByRole('main')).getByRole('alert')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Cuộc trò chuyện mới với Kế toán trưởng' }))
  }
  expect(screen.getAllByRole('alert')).toHaveLength(1)
  expect(screen.getByRole('alert')).toHaveTextContent('3 thông báo')
  fireEvent.click(screen.getByRole('button', { name: 'Ẩn thông báo' }))
  expect(screen.getByRole('alert')).toHaveTextContent('2 thông báo')
  fireEvent.click(screen.getByRole('button', { name: 'Quay lại câu hỏi: Câu thứ hai' }))
  expect(screen.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' })).toHaveValue('Câu thứ hai')
})

it('T10c5 wraps unbroken source values and proposed action labels within the chat', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat.usr_live', 'cnv_live')
  const source = 'S'.repeat(2000)
  const label = 'A'.repeat(2000)
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.startsWith('/m/conversations?')) return response({ items: [base], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response({ ...base, messages: [{ ...pending, status: 'completed', job_id: null, text: 'Đã kiểm tra', citations: [{ tool_call_id: 'tcl_source', values: [source] }], proposed_actions: [{ kind: 'open_invoice', target_ids: ['inv_milk_1180'], label }] }] })
    return fakeFetch(url, init)
  }))
  mount()
  const sources = await screen.findByText('Giá trị có nguồn (1)')
  fireEvent.click(sources)
  expect(screen.getByText(source).closest('details')).toHaveClass('[overflow-wrap:anywhere]')
  const action = screen.getByRole('button', { name: label })
  expect(action).toHaveClass('max-w-full', 'h-auto', 'whitespace-normal', '[overflow-wrap:anywhere]')
  fireEvent.click(action)
  expect(await screen.findByRole('complementary', { name: 'Hóa đơn' })).toBeInTheDocument()
})

it('sends the attached order and restores it from the saved conversation on reload', async () => {
  session('owner')
  sessionStorage.setItem('paymatch.chat-target.usr_live', JSON.stringify({ botId: 'accounts-payable', purchaseOrderId: 'po_fixture', title: 'Đơn nhập', fresh: true }))
  const saved: ConversationDetail = { ...base, context: { bot_id: 'accounts-payable', purchase_order_id: 'po_fixture' } }
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url === '/m/conversations' && init?.method === 'POST') return response(saved, 201)
    if (url.startsWith('/m/conversations?')) return response({ items: [saved], next_cursor: null })
    if (url === '/m/conversations/cnv_live') return response(saved)
    if (url.endsWith('/messages')) return response({ message_id: 'msg', reply_message_id: 'reply', job_id: 'job' }, 202)
    if (url === '/m/purchase-orders/po_fixture') return response({ purchase_order_id: 'po_fixture', vendor_id: 'ven_1', store_id: 'sto_q1', created_at: ts, vendor_name: 'Bao bì Xanh Việt', store_name: 'Quán Quận 1', total_vnd: 5750000, status: 'received', lines: [], goods_receipts: [], invoices: [] })
    return fakeFetch(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  const view = mount()
  const composer = await screen.findByRole('textbox', { name: 'Nhắn Công nợ phải trả' })
  fireEvent.change(composer, { target: { value: 'tình trạng đơn này thế nào' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi' }))
  await waitFor(() => expect(fetch.mock.calls.some(([url, init]) => url === '/m/conversations' && init?.method === 'POST')).toBe(true))
  const create = fetch.mock.calls.find(([url, init]) => url === '/m/conversations' && init?.method === 'POST')!
  expect(JSON.parse(String(create[1]?.body)).context).toEqual({ bot_id: 'accounts-payable', purchase_order_id: 'po_fixture' })
  await waitFor(() => expect(sessionStorage.getItem('paymatch.chat.usr_live')).toBe('cnv_live'))
  view.unmount()
  sessionStorage.removeItem('paymatch.chat-target.usr_live')
  mount()
  const card = await screen.findByRole('article', { name: 'Đơn nhập hàng trong cuộc trò chuyện' })
  await waitFor(() => expect(card).toHaveTextContent('Bao bì Xanh Việt'))
  fireEvent.click(within(card).getByRole('button', { name: 'Mở chi tiết đơn nhập hàng' }))
  expect(await screen.findByText('Đặt và nhận')).toBeInTheDocument()
})
