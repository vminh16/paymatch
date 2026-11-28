import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { ACCOUNT_CHANGE_INVOICE_ID, CHALLENGE_API, INVESTIGATING_INVOICE_ID, INVESTIGATION_JOB_ID, PERSONAL_ACCOUNT_DETAIL, STEP_UP_PREVIEW_API, VENDOR_API, VERIFICATION_API, VERIFICATIONS_API, VERIFY_API, accountChangeFetch, investigationFetch } from '../test/api-fixtures'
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
  const body = new ReadableStream<Uint8Array>({ start(controller) { stream = controller } })
  closeStream = () => stream.close()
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
  expect(screen.getByRole('img', { name: 'cold-chain' })).toBeVisible()
  expect(screen.queryByText('chờ lượt')).toBeNull()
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
  expect(await screen.findByRole('alert')).toHaveTextContent('Dữ liệu xác minh đã thay đổi.')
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
