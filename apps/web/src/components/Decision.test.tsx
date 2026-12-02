import * as scrolling from '../lib/scroll'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { ACCOUNT_CHANGE_INVOICE_ID, CHALLENGE_API, ESCROW_INVOICE_ID, ESCROW_NOTE, INVESTIGATING_INVOICE_ID, INVESTIGATION_JOB_ID, PERSONAL_ACCOUNT_DETAIL, PO_FIXTURE, STEP_UP_PREVIEW_API, VENDOR_API, VERIFICATION_API, VERIFICATIONS_API, VERIFY_API, accountChangeFetch, escrowFetch, investigationFetch, storeManagerFetch } from '../test/api-fixtures'
import { DecisionArea } from './Decision'

let closeStream: (() => void) | undefined
afterEach(() => {
  cleanup()
  sessionStorage.clear()
  closeStream?.()
  closeStream = undefined
  vi.unstubAllGlobals()
})

function showInvestigation(botStates: Parameters<typeof investigationFetch>[0]) {
  let stream!: ReadableStreamDefaultController<Uint8Array>
  let cancelled = false
  const body = new ReadableStream<Uint8Array>({ start(controller) { stream = controller }, cancel() { cancelled = true } })
  closeStream = () => { if (!cancelled) stream.close() }
  const fetch = vi.fn(investigationFetch(botStates, body))
  vi.stubGlobal('fetch', fetch)
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const view = render(
    <QueryClientProvider client={client}>
      <DecisionArea invoiceId={INVESTIGATING_INVOICE_ID} />
    </QueryClientProvider>,
  )
  const emit = (event: string, payload: object) => {
    const data = { job_id: INVESTIGATION_JOB_ID, at: '2026-11-28T08:00:00Z', ...payload }
    stream.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
  }
  return { ...view, emit, fetch, invalidate }
}

it('shows the latest job’s bots and updates running and finished rows from SSE', async () => {
  const { emit, fetch, unmount } = showInvestigation([
    { bot_id: 'chief-accountant', state: 'running', severity: null },
    { bot_id: 'procurement', state: 'pending', severity: null },
  ])
  expect(await screen.findByRole('img', { name: 'Thu mua' })).toBeVisible()
  expect(screen.queryByRole('img', { name: 'Kế toán trưởng' })).toBeNull()
  emit('bot.started', { bot_id: 'procurement' })
  emit('bot.tool_called', { bot_id: 'procurement', tool_id: 'vendor_contracts' })
  expect(await screen.findByText('xem hợp đồng nhà cung cấp…')).toBeVisible()

  emit('bot.started', { bot_id: 'tax' })
  emit('bot.tool_called', { bot_id: 'tax', tool_id: 'unknown_tool' })
  expect(await screen.findByText('tra cứu dữ liệu…')).toBeVisible()
  emit('bot.finished', { bot_id: 'procurement', severity: 'green' })
  emit('bot.finished', { bot_id: 'tax', severity: 'yellow' })
  const procurement = screen.getByRole('img', { name: 'Thu mua' }).parentElement!
  const tax = screen.getByRole('img', { name: 'Thuế' }).parentElement!
  expect(await within(procurement).findByLabelText('Không có vấn đề')).toBeVisible()
  expect(await within(tax).findByLabelText('Có điểm cần xem')).toBeVisible()

  const request = fetch.mock.calls.find(([url]) => url === `/m/jobs/${INVESTIGATION_JOB_ID}/events`)
  expect(request?.[1]?.signal?.aborted).toBe(false)
  unmount()
  expect(request?.[1]?.signal?.aborted).toBe(true)
})

it('shows completed bot states when the stream has no events', async () => {
  showInvestigation([
    { bot_id: 'procurement', state: 'done', severity: 'green' },
    { bot_id: 'tax', state: 'timeout', severity: null },
    { bot_id: 'cold-chain', state: 'done', severity: 'yellow' },
  ])
  expect(await screen.findByLabelText('Không có vấn đề')).toBeVisible()
  expect(screen.getAllByLabelText('Có điểm cần xem')).toHaveLength(2)
  expect(screen.getByRole('img', { name: 'Trợ lý' })).toBeVisible()
  expect(screen.queryByText('chờ lượt')).toBeNull()
})

it('replaces a bot’s previous tool with its latest tool from SSE', async () => {
  const { emit } = showInvestigation([{ bot_id: 'procurement', state: 'running', severity: null }])
  expect(await screen.findByRole('img', { name: 'Thu mua' })).toBeVisible()
  emit('bot.tool_called', { bot_id: 'procurement', tool_id: 'vendor_contracts' })
  expect(await screen.findByText('xem hợp đồng nhà cung cấp…')).toBeVisible()
  emit('bot.tool_called', { bot_id: 'procurement', tool_id: 'purchase_orders' })
  expect(await screen.findByText('xem đơn đặt hàng…')).toBeVisible()
  expect(screen.queryByText('xem hợp đồng nhà cung cấp…')).toBeNull()
})

it('says the chief accountant is picking bots for a queued job and invalidates invoice views on completion', async () => {
  const { emit, fetch, invalidate } = showInvestigation([])
  expect(await screen.findByText(/đang nhận hóa đơn và chọn bot cần hỏi/)).toBeVisible()
  expect(screen.queryByRole('img')).toBeNull()
  const path = `/m/jobs/${INVESTIGATION_JOB_ID}/events`
  await waitFor(() => expect(fetch).toHaveBeenCalledWith(path, expect.anything()))

  emit('job.completed', { invoice_id: INVESTIGATING_INVOICE_ID })
  await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['findings', INVESTIGATING_INVOICE_ID] }))
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['invoice', INVESTIGATING_INVOICE_ID] })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['invoices'] })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['job', INVESTIGATION_JOB_ID] })
})

function showAccountChange(role: 'owner' | 'accountant', options?: Parameters<typeof accountChangeFetch>[0]) {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids: [] }, momo_token: 'momo-token' })
  const fetch = vi.fn(accountChangeFetch(options))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><DecisionArea invoiceId={ACCOUNT_CHANGE_INVOICE_ID} /></QueryClientProvider>)
  return {
    fetch,
    posts: () => fetch.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [url, JSON.parse(String(init?.body))]),
  }
}

const confirmedButton = 'Người bán xác nhận có đổi tài khoản'
const deniedButton = 'Người bán nói không hề yêu cầu đổi'
const approveButton = 'Xác thực đổi tài khoản'
const keepButton = 'Ghi nhận và giữ tài khoản cũ'

async function signAccountChange() {
  fireEvent.click(await screen.findByRole('button', { name: approveButton }))
  expect(await screen.findByText(/Môi trường thử: mã là/)).toHaveTextContent('654321')
  fireEvent.change(screen.getByLabelText(/Mã OTP/), { target: { value: '654321' } })
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
}

async function submitAccount(accountName: string) {
  expect(await screen.findByText(/Chưa có yêu cầu đổi tài khoản/)).toBeVisible()
  fireEvent.change(screen.getByLabelText('Mã ngân hàng'), { target: { value: 'ACB' } })
  fireEvent.change(screen.getByLabelText('Số tài khoản'), { target: { value: '00123456' } })
  fireEvent.change(screen.getByLabelText('Tên chủ tài khoản'), { target: { value: accountName } })
  fireEvent.click(screen.getByRole('button', { name: 'Ghi nhận yêu cầu đổi tài khoản' }))
}

it('records the requested account and shows the API detail when a personal account is refused', async () => {
  const { posts } = showAccountChange('owner')
  await submitAccount('Nguyễn Văn A')
  expect(await screen.findByRole('alert')).toHaveTextContent(PERSONAL_ACCOUNT_DETAIL)
  expect(screen.getByRole('button', { name: 'Từ chối hóa đơn' })).toBeEnabled()
  expect(posts()).toEqual([[`${VENDOR_API}/account-changes`, {
    target_status: 'verified',
    proposed_account: { bank_code: 'ACB', account_number: '00123456', account_name: 'Nguyễn Văn A' },
    origin: { kind: 'invoice', ref_id: ACCOUNT_CHANGE_INVOICE_ID },
  }]])
})

it('lets an accountant create a request and shows callback controls after the refetch', async () => {
  showAccountChange('accountant', { acceptAccount: true })
  await submitAccount('Công ty Sữa Mẫu')
  expect(await screen.findByText('ACB 00123456, Công ty Sữa Mẫu')).toBeVisible()
  expect(screen.getByRole('button', { name: deniedButton })).toBeVisible()
})

it('records a retryable callback, then lets the owner reject a denied change', async () => {
  const { posts } = showAccountChange('owner', { callback: null })
  expect(await screen.findByText('Vietcombank ••••1234')).toBeVisible()
  expect(screen.getByText('ACB 2468135791, Công ty Sữa Mẫu')).toBeVisible()
  expect(screen.getByText('Gọi số lưu trong hợp đồng: 090***432')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Không liên lạc được' }))
  expect(await screen.findByText(/Lần gọi trước không liên lạc được/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: deniedButton }))
  fireEvent.click(await screen.findByRole('button', { name: keepButton }))
  expect(await screen.findByText(/Bạn đã không chấp nhận tài khoản mới/)).toBeVisible()
  expect(posts()).toEqual([
    [`${VERIFICATION_API}:record-callback`, { result: 'not_reachable' }],
    [`${VERIFICATION_API}:record-callback`, { result: 'denied_by_vendor' }],
    [`${VERIFICATION_API}:reject`, { note: 'Người bán xác nhận không yêu cầu đổi' }],
  ])
})

it('previews the confirmed verification, verifies the OTP and approves with the resulting proof', async () => {
  const { posts } = showAccountChange('owner', { callback: 'confirmed' })
  await signAccountChange()
  await waitFor(() => expect(posts()).toEqual([
    [STEP_UP_PREVIEW_API, { action: 'approve_vendor_verification', resource_id: 'vvf_fixture', payload: {} }],
    [CHALLENGE_API, { momo_token: 'momo-token', action_hash: 'verification_preview_hash' }],
    [VERIFY_API, { otp: '654321' }],
    [`${VERIFICATION_API}:approve`, { auth_proof: 'proof_from_sim' }],
  ]))
})

it('refetches vendor and invoice data and restores callback controls after STEP_UP_INVALID', async () => {
  const { fetch } = showAccountChange('owner', { callback: 'confirmed', stale: true })
  await signAccountChange()
  expect(await screen.findByRole('alert')).toHaveTextContent('Xác thực chưa được chấp nhận')
  expect(await screen.findByRole('button', { name: confirmedButton })).toBeEnabled()
  expect(screen.queryByLabelText(/Mã OTP/)).toBeNull()
  for (const path of [VENDOR_API, VERIFICATIONS_API, `/m/invoices/${ACCOUNT_CHANGE_INVOICE_ID}`]) {
    expect(fetch.mock.calls.filter(([url]) => url === path)).toHaveLength(2)
  }
})

it.each([['confirmed', confirmedButton, approveButton], ['denied_by_vendor', deniedButton, keepButton]] as const)(
  'lets accountants record %s without showing owner-only actions',
  async (result, callbackButton, ownerButton) => {
    const { posts } = showAccountChange('accountant', { callback: null })
    fireEvent.click(await screen.findByRole('button', { name: callbackButton }))
    await waitFor(() => expect(screen.queryByRole('button', { name: callbackButton })).toBeNull())
    expect(screen.queryByRole('button', { name: ownerButton })).toBeNull()
    expect(posts()).toEqual([[`${VERIFICATION_API}:record-callback`, { result }]])
  },
)

function showEscrow(options: Parameters<typeof escrowFetch>[0], role: 'owner' | 'accountant' = 'owner', override?: (url: string, init?: RequestInit) => Promise<Response> | undefined) {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids: [] }, momo_token: 'momo-token' })
  const baseFetch = escrowFetch(options)
  const fetch = vi.fn((url: string, init?: RequestInit) => override?.(url, init) ?? baseFetch(url, init))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><DecisionArea invoiceId={ESCROW_INVOICE_ID} /></QueryClientProvider>)
  return { fetch, posts: () => fetch.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [url, JSON.parse(String(init?.body))]) }
}

async function signWithOtp() {
  expect(await screen.findByText(/Môi trường thử: mã là/)).toHaveTextContent('654321')
  fireEvent.change(screen.getByLabelText(/Mã OTP/), { target: { value: '654321' } })
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
}

it('records the escrow_only evidence note, previews it, signs and approves the verification', async () => {
  const { posts } = showEscrow({ stage: 'pending_account' })
  expect(await screen.findByText('BIDV 31410009988776, Công ty Hương Việt')).toBeVisible()
  const button = screen.getByRole('button', { name: 'Xác thực ghi nhận tài khoản' })
  expect(button).toBeDisabled()
  fireEvent.change(screen.getByPlaceholderText(/Ví dụ/), { target: { value: ESCROW_NOTE } })
  fireEvent.click(button)
  await signWithOtp()
  await waitFor(() => expect(posts()).toEqual([
    [STEP_UP_PREVIEW_API, { action: 'approve_vendor_verification', resource_id: 'vvf_fixture', payload: { evidence_note: ESCROW_NOTE } }],
    [CHALLENGE_API, { momo_token: 'momo-token', action_hash: 'verification_preview_hash' }],
    [VERIFY_API, { otp: '654321' }],
    [`${VERIFICATION_API}:approve`, { auth_proof: 'proof_from_sim', evidence_note: ESCROW_NOTE }],
  ]))
  expect(await screen.findByRole('button', { name: /Đặt cọc tạm giữ/ })).toBeVisible()
})

it('offers the company-account form as escrow_only when no account or verification exists', async () => {
  const { posts } = showEscrow({ stage: 'no_account' })
  fireEvent.change(await screen.findByLabelText('Mã ngân hàng'), { target: { value: 'BIDV' } })
  fireEvent.change(screen.getByLabelText('Số tài khoản'), { target: { value: '3141' } })
  fireEvent.change(screen.getByLabelText('Tên chủ tài khoản'), { target: { value: 'Công ty Hương Việt' } })
  fireEvent.click(screen.getByRole('button', { name: 'Ghi nhận tài khoản công ty (chỉ nhận cọc)' }))
  await waitFor(() => expect(posts()).toEqual([[`${VENDOR_API}/account-changes`, {
    target_status: 'escrow_only',
    proposed_account: { bank_code: 'BIDV', account_number: '3141', account_name: 'Công ty Hương Việt' },
    origin: { kind: 'invoice', ref_id: ESCROW_INVOICE_ID },
  }]]))
})

it('previews the escrow, signs with its action_hash and creates it with the chosen expiry', async () => {
  const { posts } = showEscrow({ stage: 'account' })
  const deposit = await screen.findByRole('button', { name: 'Đặt cọc tạm giữ 8.424.000đ' })
  expect(deposit).toBeDisabled()
  fireEvent.change(screen.getByLabelText(/Ngày hết hạn cọc/), { target: { value: '2099-12-12' } })
  fireEvent.click(deposit)
  await signWithOtp()
  await waitFor(() => expect(posts()).toEqual([
    [CHALLENGE_API, { momo_token: 'momo-token', action_hash: 'escrow_preview_hash' }],
    [VERIFY_API, { otp: '654321' }],
    ['/m/escrows', {
      purchase_order_id: 'po_fixture', vendor_account_id: 'vac_fixture', amount_vnd: 8_424_000, expires_on: '2099-12-12',
      source_invoice_id: ESCROW_INVOICE_ID, auth_proof: 'proof_from_sim',
    }],
  ]))
})

it('shows the Gate reason and blocks the deposit when the escrow preview is denied', async () => {
  showEscrow({ stage: 'account', deny: true })
  expect(await screen.findByText('Ví không đủ số dư để đặt cọc.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Đặt cọc tạm giữ 8.424.000đ' })).toBeDisabled()
})

it('explains a missing purchase order or an unregistered vendor instead of offering a deposit', async () => {
  showEscrow({ stage: 'no_account', withPo: false })
  expect(await screen.findByText(/Cần một đơn đặt hàng/)).toBeVisible()
  cleanup()
  showEscrow({ stage: 'no_account', unknownVendor: true })
  expect(await screen.findByText(/Người bán chưa có trong danh bạ/)).toBeVisible()
})

it('confirms the goods receipt for the held escrow and enables the release approval', async () => {
  const { posts } = showEscrow({ stage: 'held' })
  expect(await screen.findByText(/Đang giữ cọc 8.424.000đ tại MoMo/)).toBeVisible()
  await waitFor(() => expect(screen.getByRole('button', { name: 'Duyệt giải ngân 8.424.000đ' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: /Xác nhận đã nhận đủ 120 Đường nước 25kg/ }))
  await waitFor(() => expect(posts()).toEqual([['/m/goods-receipts', {
    purchase_order_id: 'po_fixture', store_id: 'sto_q1', lines: [{ sku: 'SUG-LIQ', quantity_received: '120.000000' }],
  }]]))
  await waitFor(() => expect(screen.queryByRole('button', { name: /Xác nhận đã nhận đủ/ })).toBeNull())
  expect(screen.queryByText(/SUG-LIQ/)).toBeNull()
})

it('lets a store manager confirm goods for their store without reading escrow or exposing payment controls', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
  const fetch = vi.fn(storeManagerFetch(escrowFetch({ stage: 'held' })))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><DecisionArea invoiceId={ESCROW_INVOICE_ID} /></QueryClientProvider>)
  const name = /Xác nhận đã nhận đủ 120 Đường nước 25kg/
  fireEvent.click(await screen.findByRole('button', { name }))
  await waitFor(() => expect(screen.queryByRole('button', { name })).toBeNull())
  const writes = fetch.mock.calls.filter(([, init]) => init?.method === 'POST')
  expect(writes.map(([url, init]) => [url, JSON.parse(String(init?.body))])).toEqual([['/m/goods-receipts', {
    purchase_order_id: 'po_fixture', store_id: 'sto_q1', lines: [{ sku: 'SUG-LIQ', quantity_received: '120.000000' }],
  }]])
  expect(fetch.mock.calls.some(([url]) => url.startsWith('/m/escrows') || url.endsWith('/approval-preview'))).toBe(false)
  expect(screen.queryByText(/giải ngân|giữ cọc|8\.424\.000đ|Từ chối/)).toBeNull()
})

it('T9d-scan vendor refusal feedback scrolls into view beside the verification action', async () => {
  const scroll = vi.spyOn(scrolling, 'scrollWithin')
  showAccountChange('owner')
  await submitAccount('Nguyễn Văn A')
  const alert = await screen.findByRole('alert')
  expect(scroll).toHaveBeenCalledWith(alert)
  scroll.mockRestore()
})

it.each([['server error', () => Promise.resolve(new Response('{"code":"INTERNAL_ERROR","detail":"Internal Server Error"}', { status: 500 }))], ['network failure', () => Promise.reject(new TypeError('Failed to fetch'))]])(
  'a failed verification read (%s) never implies an unknown write outcome',
  async (_, fail) => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'owner', store_ids: [] }, momo_token: 'momo-token' })
    const base = accountChangeFetch()
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => (url === VERIFICATIONS_API ? fail() : base(url, init))))
    render(<QueryClientProvider client={new QueryClient()}><DecisionArea invoiceId={ACCOUNT_CHANGE_INVOICE_ID} /></QueryClientProvider>)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Không tải được dữ liệu')
    expect(alert).not.toHaveTextContent(/kết quả thao tác|Failed to fetch|Internal Server Error/)
  },
)


it('A4 stops the invoice investigation stream when REST reports a terminal job', async () => {
  const path = `/m/jobs/${INVESTIGATION_JOB_ID}`
  const backend = investigationFetch([{ bot_id: 'tax', state: 'done', severity: 'green' }], new ReadableStream({ start(c) { c.close() } }))
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if (url === path) return Promise.resolve(new Response(JSON.stringify({ job_id: INVESTIGATION_JOB_ID, status: 'completed', bot_states: [{ bot_id: 'tax', state: 'done', severity: 'green' }] })))
    if (url === `${path}/events`) return Promise.resolve(new Response(''))
    return backend(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><DecisionArea invoiceId={INVESTIGATING_INVOICE_ID} /></QueryClientProvider>)
  await screen.findByLabelText('Không có vấn đề')
  await act(async () => { await new Promise((r) => setTimeout(r, 2300)) })
  expect(fetch.mock.calls.filter(([url]) => url === `${path}/events`).length).toBeLessThanOrEqual(1)
})

it('T11c2 the escrow confirm shares the purchasing caches and the stored receipt key', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
  vi.stubGlobal('fetch', vi.fn(storeManagerFetch(escrowFetch({ stage: 'held' }))))
  const client = new QueryClient()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(<QueryClientProvider client={client}><DecisionArea invoiceId={ESCROW_INVOICE_ID} /></QueryClientProvider>)
  fireEvent.click(await screen.findByRole('button', { name: /Xác nhận đã nhận đủ 120 Đường nước 25kg/ }))
  await waitFor(() => expect(screen.queryByRole('button', { name: /Xác nhận đã nhận đủ/ })).toBeNull())
  const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
  for (const key of ['["purchase-order","po_fixture"]', '["purchase-orders"]', '["goods-receipts"]']) expect(keys).toContain(key)
  expect(Object.keys(sessionStorage).some((k) => k.startsWith('paymatch.goods-receipt-key.'))).toBe(false)
})


it('registers contact without trusting seller account details and reaches escrow-only account setup without an order', async () => {
  let registered = false
  const base = escrowFetch({ stage: 'no_account', withPo: false })
  const { posts } = showEscrow({ stage: 'no_account', unknownVendor: true, withPo: false }, 'owner', (url, init) => {
    if (url === '/m/vendors' && init?.method === 'POST') {
      registered = true
      return Promise.resolve(Response.json({ vendor_id: 'ven_1' }, { status: 201 }))
    }
    if (registered && url === `/m/invoices/${ESCROW_INVOICE_ID}`) return base(url, init)
  })
  fireEvent.change(await screen.findByLabelText('Số điện thoại lưu trong hợp đồng'), { target: { value: '0901234567' } })
  fireEvent.change(screen.getByLabelText('Email liên hệ (không bắt buộc)'), { target: { value: 'owner@example.com' } })
  fireEvent.click(screen.getByRole('button', { name: 'Thêm nhà cung cấp để đặt cọc' }))
  expect(await screen.findByRole('button', { name: 'Ghi nhận tài khoản công ty (chỉ nhận cọc)' })).toBeVisible()
  expect(screen.getByText(/Chưa có hợp đồng đang hiệu lực/)).toBeVisible()
  expect(posts()).toEqual([['/m/vendors', { invoice_id: ESCROW_INVOICE_ID, phone_on_file: '0901234567', email: 'owner@example.com' }]])
  expect(screen.queryByRole('button', { name: /^Đặt cọc tạm giữ/ })).not.toBeInTheDocument()
})

it('keeps vendor registration owner-only', async () => {
  const { posts } = showEscrow({ stage: 'no_account', unknownVendor: true }, 'accountant')
  expect(await screen.findByText('Chủ chuỗi cần thêm nhà cung cấp trước khi tiếp tục.')).toBeVisible()
  expect(screen.queryByLabelText('Số điện thoại lưu trong hợp đồng')).not.toBeInTheDocument()
  expect(posts()).toEqual([])
})

it('offers re-investigation and rejection when no reason has a documented unlock route', async () => {
  const { posts } = showEscrow({ stage: 'no_account' }, 'owner', (url) => {
    if (url === `/m/invoices/${ESCROW_INVOICE_ID}`) return escrowFetch({ stage: 'no_account' })(url).then(async (response) => Response.json({ ...await response.json(), reason_codes: ['FUTURE_FAILURE'] }))
    if (url === `/m/invoices/${ESCROW_INVOICE_ID}/findings`) return Promise.resolve(Response.json([{ finding_id: 'fin_unknown', bot_id: 'tax', severity: 'red', reason_codes: ['FUTURE_FAILURE'], reason: { text: 'check failed' }, evidence: [] }]))
    if (url === `/m/invoices/${ESCROW_INVOICE_ID}:reinvestigate`) return Promise.resolve(Response.json({}))
  })
  expect(await screen.findByText(/Chưa kiểm tra đủ để chi tiền/)).toBeVisible()
  expect(screen.getByRole('button', { name: 'Từ chối hóa đơn' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Ghi nhận tài khoản công ty (chỉ nhận cọc)' })).not.toBeInTheDocument()
  expect(screen.queryByText('FUTURE_FAILURE')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Điều tra lại hóa đơn' }))
  await waitFor(() => expect(posts()).toEqual([[`/m/invoices/${ESCROW_INVOICE_ID}:reinvestigate`, {}]]))
})


it.each(['held', 'pending'] as const)('selects a matching open order and retries a failed link after a %s deposit without another escrow', async (status) => {
  let links = 0
  const base = escrowFetch({ stage: 'account', withPo: false })
  const { posts } = showEscrow({ stage: 'account', withPo: false }, 'owner', (url, init) => {
    if (url === `/m/invoices/${ESCROW_INVOICE_ID}`) return base(url, init).then(async (response) => Response.json({ ...await response.json(), total_vnd: PO_FIXTURE.total_vnd }))
    if (url === '/m/escrows' && init?.method === 'POST') return Promise.resolve(Response.json({ escrow_id: 'esc_fixture', status, amount_vnd: 8_424_000, expires_on: '2026-12-12' }, { status: 201 }))
    if (url === '/m/purchase-orders?limit=200') return Promise.resolve(Response.json({ items: [PO_FIXTURE, { ...PO_FIXTURE, purchase_order_id: 'po_wrong_store', store_id: 'other_store', store_name: 'Other store' }], next_cursor: null }))
    if (url === `/m/invoices/${ESCROW_INVOICE_ID}:link-purchase-order`) {
      links += 1
      return Promise.resolve(links === 1 ? Response.json({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Try later' }, { status: 503 }) : Response.json({}))
    }
  })
  fireEvent.click(await screen.findByRole('button', { name: /Quán Quận 1.*8.424.000đ/ }))
  expect(screen.queryByRole('button', { name: /Other store/ })).not.toBeInTheDocument()
  fireEvent.change(await screen.findByLabelText('Ngày hết hạn cọc, quá hạn tự hoàn về ví'), { target: { value: '2026-12-12' } })
  fireEvent.click(screen.getByRole('button', { name: 'Đặt cọc tạm giữ 8.424.000đ' }))
  await signWithOtp()
  expect(await screen.findByRole('button', { name: 'Kiểm tra cọc và tiếp tục' })).toBeVisible()
  if (status === 'pending') {
    expect(links).toBe(0)
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra cọc và tiếp tục' }))
  }
  await waitFor(() => expect(links).toBe(1))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Kiểm tra cọc và tiếp tục' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra cọc và tiếp tục' }))
  await waitFor(() => expect(links).toBe(2))
  expect(posts().filter(([url]) => url === '/m/escrows')).toHaveLength(1)
  expect(posts().filter(([url]) => url === `/m/invoices/${ESCROW_INVOICE_ID}:link-purchase-order`)).toEqual([
    [`/m/invoices/${ESCROW_INVOICE_ID}:link-purchase-order`, { purchase_order_id: PO_FIXTURE.purchase_order_id }],
    [`/m/invoices/${ESCROW_INVOICE_ID}:link-purchase-order`, { purchase_order_id: PO_FIXTURE.purchase_order_id }],
  ])
})

it('creates a multi-line PO from the latest effective price for each SKU across active contracts', async () => {
  const base = escrowFetch({ stage: 'no_account', withPo: false })
  const { posts } = showEscrow({ stage: 'no_account', withPo: false }, 'owner', (url, init) => {
    if (url === VENDOR_API) return base(url, init).then(async (response) => Response.json({ ...await response.json(), contracts: [
      { status: 'active', valid_from: '2020-01-01', valid_to: null, items: [{ sku: 'one', name: 'First old', pack_spec: 'Thùng', unit_price: '100' }, { sku: 'two', name: 'Second item', pack_spec: 'Kiện', unit_price: '200' }] },
      { status: 'active', valid_from: '2021-01-01', valid_to: null, items: [{ sku: 'one', name: 'First current', pack_spec: 'Thùng', unit_price: '150' }] },
      { status: 'draft', valid_from: '2022-01-01', valid_to: null, items: [{ sku: 'draft', name: 'Unapproved item', pack_spec: 'Thùng', unit_price: '1' }] },
    ] }))
    if (url === '/m/purchase-orders' && init?.method === 'POST') return Promise.resolve(Response.json(PO_FIXTURE, { status: 201 }))
  })
  expect(await screen.findByRole('option', { name: /First current/ })).toBeVisible()
  expect(screen.queryByRole('option', { name: /First old|Unapproved item/ })).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Hàng theo hợp đồng'), { target: { value: 'one' } })
  fireEvent.change(screen.getByLabelText('Số lượng kiện'), { target: { value: '2.5' } })
  fireEvent.click(screen.getByRole('button', { name: 'Thêm mặt hàng' }))
  fireEvent.change(screen.getAllByLabelText('Hàng theo hợp đồng')[1], { target: { value: 'two' } })
  fireEvent.change(screen.getAllByLabelText('Số lượng kiện')[1], { target: { value: '3' } })
  fireEvent.click(screen.getByRole('button', { name: 'Tạo đơn theo giá hợp đồng' }))
  await waitFor(() => expect(posts()).toContainEqual(['/m/purchase-orders', { vendor_id: 'ven_1', store_id: 'sto_q1', lines: [{ sku: 'one', quantity: '2.5' }, { sku: 'two', quantity: '3' }] }]))
  expect(await screen.findByRole('button', { name: 'Chọn đơn đặt hàng khác' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Chọn đơn đặt hàng khác' }))
  expect(await screen.findByRole('button', { name: 'Tạo đơn theo giá hợp đồng' })).toBeVisible()
})
