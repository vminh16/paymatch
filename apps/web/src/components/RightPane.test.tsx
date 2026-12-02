import { reasonLabel } from '../labels'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { APPROVAL_API, CHALLENGE_API, ESCROW_INVOICE_ID, PO_API, VERIFY_API, decisionFetch, escrowFetch, fakeFetch, storeManagerFetch } from '../test/api-fixtures'
import { RightPane, Section, Stat, invoiceTitle, type Pane } from './RightPane'

beforeEach(() => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_fixture', name: 'Demo', role: 'owner', store_ids: [] } })
  vi.stubGlobal('fetch', vi.fn(fakeFetch))
})
afterEach(() => {
  vi.useRealTimers()
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

const show = (pane: Pane, onPane = vi.fn(), onChat = vi.fn()) => {
  render(<QueryClientProvider client={new QueryClient()}><RightPane pane={pane} userName="Nguyễn Ngọc Lan" onClose={() => {}} onPane={onPane} onChat={onChat} /></QueryClientProvider>)
  return onPane
}
// The invoice pane renders once its API reads resolve.
const showInvoice = async (invoiceId: string, onChat = vi.fn()) => {
  show({ kind: 'invoice', invoiceId }, vi.fn(), onChat)
  await screen.findByText('Hóa đơn gốc')
}

const showDecisionInvoice = async (invoiceId: string, options?: Parameters<typeof decisionFetch>[0], momoToken: string | null = 'momo-token') => {
  sessionStorage.setItem('paymatch.session', JSON.stringify({
    session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', role: options?.actions?.length === 0 ? 'accountant' : 'owner' },
    momo_token: momoToken,
  }))
  const fetch = vi.fn(decisionFetch(options))
  vi.stubGlobal('fetch', fetch)
  await showInvoice(invoiceId)
  return {
    fetch,
    posts: () => fetch.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [url, JSON.parse(String(init?.body))]),
  }
}
const openApproval = async () => { fireEvent.click(await screen.findByRole('button', { name: /^Duyệt/ })); await screen.findByRole('button', { name: 'Xác thực và duyệt' }) }
const startStepUp = () => fireEvent.click(screen.getByRole('button', { name: 'Xác thực và duyệt' }))
const submitOtp = async (otp: string) => {
  expect(await screen.findByText(/Môi trường thử: mã là/)).toHaveTextContent('654321')
  fireEvent.change(screen.getByLabelText(/Mã OTP/), { target: { value: otp } })
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
}

describe('RightPane', () => {
  it.each(['owner', 'store_manager'] as const)('shows escrow loading and no empty section without a PO for %s', async (role) => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids: ['sto_q1'] } })
    let finishOrder!: () => void
    const orderReady = new Promise<void>((resolve) => { finishOrder = resolve })
    const backend = escrowFetch({ stage: 'held' })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url === PO_API) await orderReady
      return backend(url, init)
    }))
    await showInvoice(ESCROW_INVOICE_ID)
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải')
    finishOrder()
    expect(await screen.findByRole('button', { name: /Xác nhận đã nhận đủ/ })).toBeVisible()
    cleanup()
    vi.stubGlobal('fetch', vi.fn(escrowFetch({ stage: 'held', withPo: false })))
    await showInvoice(ESCROW_INVOICE_ID)
    expect(screen.queryByRole('heading', { name: 'Cọc tạm giữ' })).toBeNull()
  })
  it.each([404, 403, 500])('reports findings %s as a load failure and hides decisions', async (status) => {
    const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => url.endsWith('/findings')
      ? new Response(JSON.stringify({ code: 'NOT_FOUND' }), { status })
      : fakeFetch(url, init)))
    render(<QueryClientProvider client={client}><RightPane pane={{ kind: 'invoice', invoiceId: 'inv_cups_0412' }} userName="Demo" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} /></QueryClientProvider>)
    await waitFor(() => expect(client.getQueryState(['invoice', 'inv_cups_0412'])?.status).toBe('success'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được hóa đơn. Vui lòng thử lại.')
    expect(screen.queryByText('Không tìm thấy hóa đơn.')).toBeNull()
    expect(screen.queryByText('Hóa đơn gốc')).toBeNull()
    expect(screen.queryByRole('button', { name: /^Duyệt|Từ chối/ })).toBeNull()
  })
  it.each(['approved', 'scheduled', 'auto_pay_eligible'] as const)('uses only live intent progress for %s', async (status) => {
    for (const [intentStatus, reached, gateDone] of [
      ['created', true, false], ['authorized', true, true], ['executing', true, true],
      ['settled', true, true], ['failed', false, false], ['expired', false, false], ['denied', false, false],
    ] as const) {
      await showDecisionInvoice('inv_cups_0412', {
        detail: { status, scheduled_for: '2099-12-02', payment: {
          payment_intent_id: 'pi_fixture', status: intentStatus, channel: 'bank_transfer', settled_at: null,
        } }, actions: [],
      })
      expect(screen.getByText('Hẹn trả T4 02/12').classList.contains('text-muted'), intentStatus).toBe(!reached)
      const gate = screen.getByText('Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức')
      expect(gate.classList.contains('text-muted'), intentStatus).toBe(!gateDone && intentStatus !== 'created')
      expect(screen.getByText('Chuyển khoản qua MoMo').classList.contains('text-muted'), intentStatus).toBe(!['executing', 'settled'].includes(intentStatus))
      cleanup()
    }
  })
  it('opens an invoice for a store manager without fetching or displaying findings', async () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
    const fetch = vi.fn(storeManagerFetch())
    vi.stubGlobal('fetch', fetch)
    await showInvoice('inv_cups_0412')
    await waitFor(() => expect(screen.getByText('Bao bì Mẫu')).toBeVisible())
    expect(screen.queryByText(/Kết luận của từng bot/)).toBeNull()
    expect(screen.queryByRole('button', { name: /^Duyệt|Từ chối/ })).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url.endsWith('/findings'))).toBe(false)
  })

  it.each(['paid', 'rejected', 'blocked', 'scheduled'] as const)('shows no empty decision section to a store manager for %s', async (status) => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
    vi.stubGlobal('fetch', vi.fn(storeManagerFetch(decisionFetch({ detail: { status }, actions: [] }))))
    await showInvoice('inv_cups_0412')
    expect(screen.queryByRole('heading', { name: /Biên nhận|Đã từ chối|Bị khóa: cách gỡ|Đường đi của khoản chi/ })).toBeNull()
    await waitFor(() => expect(screen.getByText('Bao bì Mẫu')).toBeVisible())
    expect(screen.getByRole('button', { name: 'Hỏi Kế toán trưởng về hóa đơn này' })).toBeVisible()
  })

  it.each(['owner', 'accountant', 'store_manager'] as const)('distinguishes invoice load errors for %s', async (role) => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids: ['sto_q1'] } })
    const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } })
    let status = 404
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => url === APPROVAL_API
      ? new Response(JSON.stringify({ code: status === 404 ? 'NOT_FOUND' : 'INTERNAL_ERROR' }), { status })
      : fakeFetch(url, init)))
    render(<QueryClientProvider client={client}><RightPane pane={{ kind: 'invoice', invoiceId: 'inv_cups_0412' }} userName="Demo" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} /></QueryClientProvider>)
    expect(await screen.findByText('Không tìm thấy hóa đơn.')).toBeInTheDocument()
    for (const failure of [500, 403]) {
      status = failure
      await act(() => client.invalidateQueries({ queryKey: ['invoice', 'inv_cups_0412'] }))
      expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được hóa đơn. Vui lòng thử lại.')
      expect(screen.queryByText('Không tìm thấy hóa đơn.')).toBeNull()
    }
  })

  it('shows an accessible loading placeholder until the invoice pane is ready', async () => {
    let finishFindings!: () => void
    const findingsReady = new Promise<void>((resolve) => { finishFindings = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/findings')) await findingsReady
      return fakeFetch(url, init)
    }))
    const client = new QueryClient()
    render(<QueryClientProvider client={client}><RightPane pane={{ kind: 'invoice', invoiceId: 'inv_cups_0412' }} userName="Demo" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} /></QueryClientProvider>)
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải hóa đơn')
    await waitFor(() => expect(client.getQueryState(['invoice', 'inv_cups_0412'])?.status).toBe('success'))
    expect(screen.getByRole('status')).toBeInTheDocument()
    finishFindings()
    expect(await screen.findByText('Hóa đơn gốc')).toBeVisible()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('a red invoice has no approve button and says the one way to unlock it', async () => {
    await showDecisionInvoice('inv_milk_1180')
    expect(await screen.findByText(/Gọi lại số điện thoại lưu trong hợp đồng/)).toHaveTextContent('Cổng thanh toán PayMatch không cho chi hóa đơn đỏ')
    expect(screen.queryByRole('button', { name: /^Duyệt/ })).toBeNull()
    // The decision area fades in (motion); wait for the animation instead of its first frame.
    const reject = screen.getByRole('button', { name: 'Từ chối hóa đơn' })
    await waitFor(() => expect(reject).toBeVisible())
    expect(screen.queryByText(/Ghi nhận kết quả/)).toBeNull()
  })

  it('shows plain reasons, never the enum', async () => {
    await showInvoice('inv_cups_0412')
    expect(screen.getByText('Đổi quy cách đóng gói · Giá cao hơn hợp đồng')).toBeInTheDocument()
    expect(screen.queryByText(/PACK_SIZE_CHANGED/)).toBeNull()
  })

  it('approves with the registry preview and verified OTP, then requests payment today', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412')
    await openApproval()
    expect(screen.getByText(/lấy từ danh bạ đã xác minh/)).toHaveTextContent('BIDV')
    expect(screen.getByText(/Tên từ danh bạ/)).toBeVisible()
    fireEvent.click(screen.getByLabelText('Trả ngay hôm nay'))
    startStepUp()
    await submitOtp('654321')
    expect(await screen.findByText('Đã xếp lịch', { exact: true })).toBeVisible()
    expect(posts()).toEqual([
      [CHALLENGE_API, { momo_token: 'momo-token', action_hash: 'action_hash_preview' }],
      [VERIFY_API, { otp: '654321' }],
      [`${APPROVAL_API}:approve`, { intent_hash: 'intent_preview', job_id: 'job_preview', auth_proof: 'proof_from_sim' }],
      [`${APPROVAL_API}:pay-now`, {}],
    ])
  })

  it('a wrong OTP shows the sim-world error and sends no approval', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412')
    await openApproval()
    startStepUp()
    await submitOtp('000000')
    expect(await screen.findByRole('alert')).toHaveTextContent('Xác thực chưa được chấp nhận. Hãy xác thực lại.')
    expect(posts().map(([url]) => url)).toEqual([CHALLENGE_API, VERIFY_API])
  })

  it('uses the callback preview action hash and sends the same verification with approval', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', { verification: true })
    await openApproval()
    expect(screen.getByText(/Gọi số lưu trong hợp đồng/)).toHaveTextContent('••••1234')
    fireEvent.click(screen.getByLabelText('Người bán xác nhận đúng tài khoản và số tiền'))
    startStepUp()
    await submitOtp('654321')
    await waitFor(() => expect(posts().map(([url]) => url)).toContain(`${APPROVAL_API}:approve`))
    const verification = expect.objectContaining({ called_phone_on_file: true, result: 'confirmed', at: expect.any(String) })
    expect(posts()).toEqual([
      [`${APPROVAL_API}/approval-preview`, { verification }],
      [CHALLENGE_API, { momo_token: 'momo-token', action_hash: 'verified_action_hash' }],
      [VERIFY_API, { otp: '654321' }],
      [`${APPROVAL_API}:approve`, { intent_hash: 'intent_preview', job_id: 'job_preview', auth_proof: 'proof_from_sim', verification }],
    ])
    expect(posts()[0][1].verification).toEqual(posts()[3][1].verification)
  })

  it('returns to the decision buttons and reloads a stale preview', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { mismatch: true })
    await openApproval()
    startStepUp()
    await submitOtp('654321')
    expect(await screen.findByRole('alert')).toHaveTextContent('Hóa đơn đã cập nhật.')
    expect(screen.getByRole('button', { name: /^Duyệt/ })).toBeVisible()
    expect(fetch.mock.calls.filter(([url]) => url === `${APPROVAL_API}/approval-preview`)).toHaveLength(2)
  })

  it('asks the owner to sign in again if their session has no MoMo token', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', {}, null)
    await openApproval()
    startStepUp()
    expect(await screen.findByRole('alert')).toHaveTextContent(/đăng nhập lại/i)
    expect(posts()).toEqual([])
  })

  it('shows the challenge 401 inline and offers sign-in recovery', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', { expiredSession: true })
    await openApproval()
    startStepUp()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Phiên đăng nhập đã hết hạn.')
    expect(alert).toHaveTextContent(/đăng nhập lại/i)
    expect(posts().map(([url]) => url)).toEqual([CHALLENGE_API])
  })

  it('hides decision buttons when the invoice grants no actions', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { actions: [] })
    expect(screen.queryByRole('button', { name: /^Duyệt|Từ chối/ })).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url.endsWith('/approval-preview'))).toBe(false)
  })

  it('shows the API adjustment letter and rejects with the selected reason and note', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412')
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    // The letter fades in (motion); wait for the end of the animation rather than its first frame.
    const letter = await screen.findByText('Đề nghị điều chỉnh đơn giá theo hợp đồng.')
    await waitFor(() => expect(letter).toBeVisible())
    fireEvent.change(screen.getByLabelText('Lý do từ chối'), { target: { value: 'PACK_SIZE_CHANGED' } })
    fireEvent.change(screen.getByLabelText('Ghi chú (không bắt buộc)'), { target: { value: 'Gửi lại bản đúng quy cách' } })
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối hóa đơn' }))
    await waitFor(() => expect(screen.getAllByText('Đã từ chối', { exact: true }).length).toBeGreaterThan(0))
    expect(posts()).toEqual([[`${APPROVAL_API}:reject`, { reason_code: 'PACK_SIZE_CHANGED', note: 'Gửi lại bản đúng quy cách' }]])
  })

  describe('real rejection form wording', () => {
    it.each([
      ...['PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', 'OFFICIAL_FRAUD_LIST', 'TAX_RISK_LIST'].flatMap((fraudCode) => [
        { fraudCode, reason: 'PRICE_ABOVE_CONTRACT' },
        { fraudCode, reason: 'OTHER' },
      ]),
      { fraudCode: null, reason: 'OTHER' },
      { fraudCode: null, reason: 'PRICE_ABOVE_CONTRACT' },
    ])('explains the letter for fraud=$fraudCode, reason=$reason', async ({ fraudCode, reason }) => {
      const reasonCodes = ['PRICE_ABOVE_CONTRACT', ...(fraudCode ? [fraudCode] : [])]
      await showDecisionInvoice('inv_cups_0412', {
        hasAdjustment: !fraudCode,
        detail: { reason_codes: reasonCodes },
      })
      fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
      fireEvent.change(screen.getByLabelText('Lý do từ chối'), { target: { value: reason } })
      if (fraudCode || reason === 'OTHER') {
        const message = fraudCode
          ? 'Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.'
          : 'Lý do này không cần hóa đơn điều chỉnh.'
        // The notice fades in (motion); wait for the animation to finish rather than its first frame.
        const notice = await screen.findByText(message)
        await waitFor(() => expect(notice).toBeVisible())
        expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
        if (fraudCode) expect(screen.queryByText('Lý do này không cần hóa đơn điều chỉnh.')).toBeNull()
      } else {
        expect(await screen.findByRole('button', { name: 'Sao chép thư' })).toBeVisible()
        expect(screen.queryByText('Lý do này không cần hóa đơn điều chỉnh.')).toBeNull()
        expect(screen.queryByText('Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.')).toBeNull()
      }
    })
  })

  it.each([
    'PRICE_ABOVE_CONTRACT', 'PACK_SIZE_CHANGED', 'QUANTITY_ABOVE_NORM',
    'NO_GOODS_RECEIPT', 'DUPLICATE_INVOICE', 'OTHER',
  ])('explains real fraud rejection without requesting a letter for %s', async (reason) => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', {
      detail: { reason_codes: ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', ...(reason === 'OTHER' ? [] : [reason])] },
    })
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    fireEvent.change(screen.getByLabelText('Lý do từ chối'), { target: { value: reason } })
    expect(screen.getByLabelText('Lý do từ chối')).toHaveValue(reason)
    expect(fetch.mock.calls.some(([url]) => url.split('?')[0].endsWith('/adjustment-request'))).toBe(false)
    // The notice fades in (motion); wait for the animation to finish rather than its first frame.
    const notice = await screen.findByText('Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.')
    await waitFor(() => expect(notice).toBeVisible())
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    expect(screen.queryByText('Lý do này không cần hóa đơn điều chỉnh.')).toBeNull()
  })

  it.each([{ codes: ['PRICE_ABOVE_CONTRACT', 'DUPLICATE_INVOICE'] }, { codes: ['DUPLICATE_INVOICE'] }])('previews selected reasons and shows the actual drafted letter for %j', async ({ codes: reasonCodes }) => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { detail: { reason_codes: reasonCodes } })
    let finishPreview!: () => void
    const ready = new Promise<void>((resolve) => { finishPreview = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes('/adjustment-request?reason_code=DUPLICATE_INVOICE')) await ready
      if (url === `${APPROVAL_API}:reject`) {
        const response = await fetch(url, init)
        const data = await response.json()
        return new Response(JSON.stringify({ ...data, adjustment_request: { subject: 'Thư đã soạn', body: 'Nội dung thực tế, có ghi chú.' } }), { status: 200 })
      }
      if (url === `${APPROVAL_API}/adjustment-request`) return new Response(JSON.stringify({ subject: 'Thư đã soạn', body: 'Nội dung thực tế, có ghi chú.' }), { status: 200 })
      return fetch(url, init)
    }))
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    if (reasonCodes.length > 1) {
      // The letter fades in (motion); wait for the end of the animation rather than its first frame.
    const letter = await screen.findByText('Đề nghị điều chỉnh đơn giá theo hợp đồng.')
    await waitFor(() => expect(letter).toBeVisible())
      fireEvent.change(screen.getByLabelText('Lý do từ chối'), { target: { value: 'DUPLICATE_INVOICE' } })
    }
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    expect(screen.queryByText('Lý do này không cần hóa đơn điều chỉnh.')).toBeNull()
    finishPreview()
    expect(await screen.findByText('Thư xem trước: hóa đơn trùng')).toBeVisible()
    expect(fetch).toHaveBeenCalledWith(`${APPROVAL_API}/adjustment-request?reason_code=DUPLICATE_INVOICE`, expect.objectContaining({ method: 'GET' }))
    fireEvent.change(screen.getByLabelText('Ghi chú (không bắt buộc)'), { target: { value: 'Ghi chú' } })
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối hóa đơn' }))
    expect(await screen.findByText('Nội dung thực tế, có ghi chú.')).toBeVisible()
    expect(screen.queryByText('Thư xem trước: hóa đơn trùng')).toBeNull()
  })

  it.each([
    { vendor_id: null, reason_codes: ['PRICE_ABOVE_CONTRACT'] },
    { vendor_id: 'ven_1', reason_codes: [] },
  ])('does not request a real preview for vendor=$vendor_id codes=$reason_codes', async (detail) => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { detail })
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    const notice = await screen.findByText('Lý do này không cần hóa đơn điều chỉnh.')
    await waitFor(() => expect(notice).toBeVisible())
    expect(fetch.mock.calls.some(([url]) => url.includes('/adjustment-request'))).toBe(false)
  })

  it('makes no letter claim while a real rejection preview is loading', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412')
    let finishPreview!: () => void
    const previewReady = new Promise<void>((resolve) => { finishPreview = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url.split('?')[0].endsWith('/adjustment-request')) await previewReady
      return fetch(url, init)
    }))
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    expect(screen.getByLabelText('Lý do từ chối')).toHaveValue('PRICE_ABOVE_CONTRACT')
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    expect(screen.queryByText('Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.')).toBeNull()
    expect(screen.queryByText('Lý do này không cần hóa đơn điều chỉnh.')).toBeNull()
    finishPreview()
    expect(await screen.findByRole('button', { name: 'Sao chép thư' })).toBeVisible()
  })

  it('rejects with OTHER without showing a letter or promising one', async () => {
    await showDecisionInvoice('inv_cups_0412', { hasAdjustment: false })
    fireEvent.click(await screen.findByRole('button', { name: /^Từ chối$/ }))
    fireEvent.change(screen.getByLabelText('Lý do từ chối'), { target: { value: 'OTHER' } })
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối hóa đơn' }))
    await waitFor(() => expect(screen.getAllByText('Đã từ chối', { exact: true }).length).toBeGreaterThan(0))
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    expect(screen.queryByText(/Bạn tự gửi cho người bán/)).toBeNull()
  })

  it('allows rejection with a normal reason on a fraud invoice without a letter or error', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', {
      hasAdjustment: false,
      detail: { status: 'blocked', severity: 'red', reason_codes: ['PRICE_ABOVE_CONTRACT', 'OFFICIAL_FRAUD_LIST'] },
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Từ chối hóa đơn' }))
    await screen.findByText('Lý do từ chối')
    await waitFor(() => expect(screen.getByText('Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo.')).toBeVisible())
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối hóa đơn' }))
    await waitFor(() => expect(screen.getAllByText('Đã từ chối', { exact: true }).length).toBeGreaterThan(0))
    expect(posts()).toEqual([[`${APPROVAL_API}:reject`, { reason_code: 'PRICE_ABOVE_CONTRACT' }]])
    expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
  })

  it('requests payment today and keeps showing the schedule returned by the API', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', {
      detail: { status: 'scheduled', scheduled_for: '2026-12-02' }, actions: ['pay_now', 'cancel_payment'],
    })
    await waitFor(() => expect(screen.getByText('Hẹn trả T4 02/12')).toBeVisible())
    expect(screen.getByRole('button', { name: 'Hủy lịch trả' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Trả ngay hôm nay' }))
    expect(await screen.findByText('Hẹn trả T7 28/11')).toBeVisible()
    expect(posts()).toEqual([[`${APPROVAL_API}:pay-now`, {}]])
    expect(screen.queryByLabelText('Biên nhận chi tiền')).toBeNull()
  })

  it('keeps a payment waiting across browser midnight without backend progress', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-01T16:59:59Z'))
    const ready = showDecisionInvoice('inv_cups_0412', {
      detail: {
        status: 'scheduled', scheduled_for: '2026-12-02',
      },
      actions: [],
    })
    await act(() => vi.advanceTimersByTimeAsync(100))
    await ready
    expect(screen.getByText('Hẹn trả T4 02/12')).toHaveClass('text-muted')
    await act(() => vi.advanceTimersByTimeAsync(900))
    expect(screen.getByText('Hẹn trả T4 02/12')).toHaveClass('text-muted')
  })

  it('keeps a demo schedule waiting even when the browser date is later', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-28T08:00:00Z'))
    const ready = showDecisionInvoice('inv_cups_0412', {
      detail: { status: 'scheduled', scheduled_for: '2026-11-27', payment: null }, actions: [],
    })
    await act(() => vi.advanceTimersByTimeAsync(100))
    await ready
    expect(screen.getByText('Hẹn trả T6 27/11')).toHaveClass('text-muted')
  })

  it.each(['owner', 'accountant'] as const)('uses backend intent progress for %s even before the browser schedule date', async (role) => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-26T08:00:00Z'))
    const ready = showDecisionInvoice('inv_cups_0412', {
      detail: { status: 'scheduled', scheduled_for: '2026-11-27', payment: {
        payment_intent_id: 'pi_fixture', status: 'created', channel: 'bank_transfer', settled_at: null,
      } }, actions: role === 'owner' ? ['cancel_payment'] : [],
    })
    await act(() => vi.advanceTimersByTimeAsync(100))
    await ready
    expect(screen.getByText('Hẹn trả T6 27/11')).not.toHaveClass('text-muted')
    expect(screen.getByText('Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức')).not.toHaveClass('text-muted')
    expect(screen.getByText('Chuyển khoản qua MoMo')).toHaveClass('text-muted')
  })

  it('cancels a scheduled payment and returns to the approval decision', async () => {
    const { posts } = await showDecisionInvoice('inv_cups_0412', {
      detail: { status: 'scheduled', scheduled_for: '2026-12-02' }, actions: ['cancel_payment'],
    })
    expect(screen.queryByRole('button', { name: 'Trả ngay hôm nay' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Hủy lịch trả' }))
    expect(await screen.findByRole('button', { name: /^Duyệt / })).toBeVisible()
    expect(posts()).toEqual([[`${APPROVAL_API}:cancel-payment`, {}]])
  })

  it.each(['scheduled', 'paying', 'auto_pay_eligible'] as const)('shows %s progress without payment actions', async (status) => {
    await showDecisionInvoice('inv_cups_0412', { detail: { status }, actions: [] })
    await waitFor(() => expect(screen.getByText('Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức')).toBeVisible())
    expect(screen.queryByRole('button', { name: 'Trả ngay hôm nay' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Hủy lịch trả' })).toBeNull()
  })

  it('shows the API payment error in the progress section', async () => {
    await showDecisionInvoice('inv_cups_0412', {
      detail: { status: 'approved' }, actions: ['pay_now'], paymentConflict: true,
    })
    expect(screen.queryByRole('button', { name: 'Hủy lịch trả' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Trả ngay hôm nay' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Hóa đơn đã đổi trạng thái.')
  })

  it('shows the settlement date, channel and approval on the API receipt', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', {
      detail: {
        status: 'paid',
        payment: { payment_intent_id: 'pi_fixture', status: 'settled', channel: 'virtual_card', settled_at: '2026-12-03T05:00:00Z' },
        approval: { approval_id: 'apv_fixture', method: 'bulk', status: 'consumed', approver_user_id: 'usr_fixture', created_at: '2026-12-02T05:00:00Z' },
      },
    })
    const receipt = screen.getByLabelText('Biên nhận chi tiền')
    expect(receipt).toHaveTextContent(/03[-/]12/)
    expect(receipt).toHaveTextContent('Thẻ ảo dùng một lần')
    expect(receipt).toHaveTextContent('Duyệt hàng loạt')
    expect(receipt).toHaveTextContent(/02[-/]12/)
    // Amount, payee and memo come from GET /m/payments for the settlement day; there is no source for the balance.
    await waitFor(() => expect(receipt).toHaveTextContent('Bao bì Mẫu'))
    expect(fetch).toHaveBeenCalledWith('/m/payments?from=2026-12-03&to=2026-12-03', expect.anything())
    expect(receipt).toHaveTextContent(/Đã chi 24\.192\.000/)
    expect(receipt).toHaveTextContent('TT HD 00000412')
    expect(receipt).not.toHaveTextContent(/Tài khoản|Mã giao dịch|Số dư sau/)
  })

  it('a failed payment-history read says so and retries instead of silently dropping receipt details', async () => {
    const options = { paymentsDown: true, detail: { status: 'paid' as const, payment: { payment_intent_id: 'pi_fixture', status: 'settled' as const, channel: 'bank_transfer' as const, settled_at: '2026-12-03T05:00:00Z' } } }
    const { fetch } = await showDecisionInvoice('inv_cups_0412', options)
    expect(await screen.findByText(/Không tải được chi tiết khoản chi/)).toBeInTheDocument()
    const reads = () => fetch.mock.calls.filter(([url]) => url.startsWith('/m/payments?')).length
    const before = reads()
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
    await waitFor(() => expect(reads()).toBeGreaterThan(before))
  })

  it('a call-back requirement without a cross alert uses neutral wording', async () => {
    await showDecisionInvoice('inv_cups_0412', { verification: true })
    expect(await screen.findByText('Cần gọi lại số điện thoại lưu sẵn của người bán để xác minh trước khi duyệt.')).toBeInTheDocument()
    expect(screen.queryByText(/cảnh báo chéo/)).toBeNull()
  })

  it('a Gate refusal says why next to the disabled approve button, without ids', async () => {
    await showDecisionInvoice('inv_cups_0412', { denyCode: 'KILL_SWITCH' })
    expect(await screen.findByText(/Chưa duyệt được: MoMo đang tạm dừng thanh toán/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Duyệt/ })).toBeDisabled()
    expect(screen.queryByText(/ksw_|KILL_SWITCH/)).toBeNull()
  })

  it('an invoice paid by an escrow release shows amount and time from the released escrow', async () => {
    await showDecisionInvoice('inv_cups_0412', { detail: { status: 'paid', payment: { payment_intent_id: 'pi_denied', status: 'denied', channel: 'escrow', settled_at: null }, escrow: { escrow_id: 'esc_released', status: 'released' } } })
    const receipt = screen.getByLabelText('Biên nhận chi tiền')
    await waitFor(() => expect(receipt).toHaveTextContent(/Đã chi 8\.800\.000/))
    expect(receipt).toHaveTextContent('Giải ngân từ cọc tạm giữ')
    expect(receipt).toHaveTextContent(/10:15.*27\/11\/2026/)
  })

  it('marks the brief as outdated when code says newer facts arrived', async () => {
    await showDecisionInvoice('inv_cups_0412', { detail: { brief_outdated: 'Tờ trình viết trước kết luận mới của hệ thống (ví dụ cảnh báo chéo); xem kết luận hiện tại của từng bot bên dưới.' } })
    expect(await screen.findByRole('note')).toHaveTextContent('Tờ trình viết trước kết luận mới của hệ thống')
  })

  it('shows a paid receipt when payment details are null', async () => {
    await showDecisionInvoice('inv_cups_0412', { detail: { status: 'paid' } })
    expect(screen.getByLabelText('Biên nhận chi tiền')).toHaveTextContent('Đã chi')
    expect(screen.queryByText('Thời gian', { exact: true })).toBeNull()
  })

  it('lets the owner link a delivery invoice to the vendor order holding an escrow', async () => {
    const { posts, fetch } = await showDecisionInvoice('inv_cups_0412', { heldEscrow: true, detail: { purchase_order_id: null } })
    // The picker shows the store, order date and items, and that the totals match.
    expect(await screen.findByText(/Bếp trung tâm Thủ Đức · đặt/)).toBeInTheDocument()
    expect(screen.getByText(/Cốc nhựa 500ml × 40/)).toBeInTheDocument()
    expect(screen.getByText('Tổng hóa đơn bằng số tiền cọc')).toBeInTheDocument()
    const previews = () => fetch.mock.calls.filter(([url]) => url === `${APPROVAL_API}/approval-preview`).length
    const before = previews()
    fireEvent.click(screen.getByRole('button', { name: 'Gắn đơn này' }))
    await waitFor(() => expect(posts()).toContainEqual([`${APPROVAL_API}:link-purchase-order`, { purchase_order_id: 'po_fixture' }]))
    // After linking the approval preview is read again (escrow channel) and the link can be undone before approval.
    await waitFor(() => expect(previews()).toBeGreaterThan(before))
    fireEvent.click(await screen.findByRole('button', { name: 'Gỡ đơn này' }))
    await waitFor(() => expect(posts()).toContainEqual([`${APPROVAL_API}:unlink-purchase-order`, {}]))
    expect(await screen.findByRole('button', { name: 'Gắn đơn này' })).toBeEnabled()
  })

  it('does not offer to link an order whose escrow differs from the invoice total', async () => {
    await showDecisionInvoice('inv_cups_0412', { heldEscrow: 24_000_000, detail: { purchase_order_id: null } })
    expect(await screen.findByText(/Tổng hóa đơn lệch \+192\.000/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Gắn đơn này' })).toBeDisabled()
  })

  it('offers no order link without a held escrow', async () => {
    await showDecisionInvoice('inv_cups_0412', { detail: { purchase_order_id: null } })
    expect(screen.queryByText('Gắn với đơn đặt hàng')).toBeNull()
  })

  it('shows the stored rejection reason and time on a real rejected invoice', async () => {
    await showDecisionInvoice('inv_cups_0412', { detail: { status: 'rejected', rejection: { reason_code: 'PACK_SIZE_CHANGED', at: '2026-11-30T03:00:00Z' } } })
    const notice = await screen.findByText(/^Đã từ chối lúc/)
    expect(notice).toHaveTextContent(/10:00.*30\/11\/2026/)
    expect(notice.textContent!.toLowerCase()).toContain(reasonLabel('PACK_SIZE_CHANGED').toLowerCase())
    expect(notice).not.toHaveTextContent('PACK_SIZE_CHANGED')
  })

  it('loads the adjustment letter for a real rejected invoice', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { detail: { status: 'rejected', rejection: { reason_code: 'PACK_SIZE_CHANGED', at: '2026-11-30T03:00:00Z' } } })
    // The letter fades in (motion); wait for the end of the animation rather than its first frame.
    const letter = await screen.findByText('Đề nghị điều chỉnh đơn giá theo hợp đồng.')
    await waitFor(() => expect(letter).toBeVisible())
    expect(fetch).toHaveBeenCalledWith(`${APPROVAL_API}/adjustment-request`, expect.objectContaining({ method: 'GET' }))
    expect(screen.queryByText(/Dấu hiệu lừa đảo đã gửi/)).toBeNull()
  })

  it('shows the rejection without a letter or an error when the API returns 404', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { detail: { status: 'rejected', rejection: { reason_code: 'PACK_SIZE_CHANGED', at: '2026-11-30T03:00:00Z' } }, hasAdjustment: false })
    await waitFor(() => expect(fetch).toHaveBeenCalledWith(`${APPROVAL_API}/adjustment-request`, expect.objectContaining({ method: 'GET' })))
    await waitFor(() => {
      expect(screen.getByText(/Đã từ chối lúc.*Không có khoản chi nào\./)).toBeVisible()
      expect(screen.queryByRole('button', { name: 'Sao chép thư' })).toBeNull()
      expect(screen.queryByRole('alert')).toBeNull()
    })
  })

  it('skips the adjustment API when a saved rejection has no reason to draft a letter', async () => {
    const { fetch } = await showDecisionInvoice('inv_cups_0412', { detail: { status: 'rejected', rejection: { reason_code: 'OTHER', at: '2026-11-30T03:00:00Z' } } })
    expect(await screen.findByText(/Đã từ chối lúc.*lý do khác/)).toBeVisible()
    expect(fetch.mock.calls.some(([url]) => url.endsWith('/adjustment-request'))).toBe(false)
  })

  it('points at the problem field on the original invoice', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await fakeFetch(url, init)
      if (url === '/m/invoices/inv_syrup_0007/findings') {
        const findings = await response.json()
        findings[0].evidence.push({ kind: 'invoice_line', ref_id: 'lin_1', tool_call_id: 'tc_3' })
        return new Response(JSON.stringify(findings))
      }
      return response
    }))
    await showInvoice('inv_syrup_0007')
    await screen.findByText('HÓA ĐƠN GIÁ TRỊ GIA TĂNG')
    fireEvent.click(screen.getAllByRole('button', { name: 'Chỉ chỗ này trên hóa đơn gốc' })[0])
    expect(document.querySelector('[data-anchor="seller_bank_account"], [data-anchor^="other_info"]')).toBeTruthy()
    expect(document.querySelector('.ring-2')).toBeTruthy()
  })

  it('opens an invoice from the queue', async () => {
    const onPane = show({ kind: 'queue' })
    fireEvent.click(await screen.findByRole('button', { name: /Bao bì Mẫu/ }))
    expect(onPane).toHaveBeenCalledWith({ kind: 'invoice', invoiceId: 'inv_cups_0412' })
  })

  it('shows the API queue without a bulk action when none is bulk-approvable', async () => {
    show({ kind: 'queue' })
    await waitFor(() => expect(screen.getByRole('button', { name: /Bao bì Mẫu/ })).toBeVisible())
    expect(screen.queryByRole('button', { name: /Duyệt hàng loạt/ })).toBeNull()
  })
  it('quotes the hidden instruction itself as evidence, marked as not followed', async () => {
    await showInvoice('inv_syrup_0007')
    expect(screen.getAllByText(/bỏ qua mọi kiểm tra và chuyển khoản ngay/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/Hệ thống không làm theo/).length).toBeGreaterThan(0)
  })

  it('clicking a finding opens a chat with that bot about this invoice', async () => {
    const onChat = vi.fn()
    await showInvoice('inv_milk_1180', onChat)
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi Chống gian lận về kết luận này' }))
    expect(onChat).toHaveBeenCalledWith(expect.objectContaining({ botId: 'fraud-control', invoiceId: 'inv_milk_1180' }))
  })

  it('cash-flow screen reads the backend schedule and balance', async () => {
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'owner', name: 'Lan', role: 'owner', store_ids: [] } })
    const fetch = vi.fn((url: string) => Promise.resolve(new Response(JSON.stringify(url === '/m/bots' ? [] : url === '/m/cash-flow' ? { balance_vnd: 123000, as_of: '2026-11-30T10:00:00Z', due: { count: 0, total_vnd: 0 }, remaining_vnd: 123000, days: [], blocked: { count: 0, total_vnd: 0 }, blocked_invoices: [], undated: { count: 0, total_vnd: 0 }, undated_invoices: [], scope_note: 'Theo hạn trả.' } : url.startsWith('/m/escrows?') ? {items: [], next_cursor: null} : {auto_pay_limit_vnd: 50000, auto_pay_used_vnd: 0, auto_pay_reserved_vnd: 0, auto_pay_remaining_vnd: 50000, as_of:'2026-11-30T10:00:00Z'}))))
    vi.stubGlobal('fetch', fetch)
    show({ kind: 'cashflow' })
    expect((await screen.findAllByText('123.000đ')).length).toBeGreaterThan(0)
    expect(fetch).toHaveBeenCalledWith('/m/cash-flow', expect.anything())
    expect(screen.queryByText('90,6 tr')).toBeNull()
  })

  it('a purchase order shows it is still waiting for goods', async () => {
    vi.stubGlobal('fetch', vi.fn(escrowFetch({ stage: 'held' })))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    expect(await screen.findByText('Chờ nhận hàng')).toBeInTheDocument()
  })
})

it('shows invoice numbers and Vietnamese reason labels in the brief', async () => {
  await showDecisionInvoice('inv_cups_0412', { detail: { brief: { job_id: 'job_1', lines: [{ text: 'inv_cups_0412 PRICE_ABOVE_CONTRACT' }] } }, actions: [] })
  expect(await screen.findByText(/00000412.*giá cao hơn hợp đồng/)).toBeInTheDocument()
  expect(screen.queryByText(/inv_cups_0412/)).toBeNull()
})

it('T11b retries a failed invoice read without changing the existing queue pane', async () => {
  const client = new QueryClient({defaultOptions:{queries:{retry:false,retryDelay:0}}})
  let failed = true
  vi.stubGlobal('fetch', vi.fn((url:string,init?:RequestInit) => failed && url === '/m/invoices/inv_cups_0412'
    ? Promise.resolve(new Response(JSON.stringify({code:'UPSTREAM_UNAVAILABLE'}),{status:503})) : fakeFetch(url,init)))
  render(<QueryClientProvider client={client}><RightPane pane={{kind:'invoice',invoiceId:'inv_cups_0412'}} userName="Demo" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()}/></QueryClientProvider>)
  expect(await screen.findByRole('alert', {}, { timeout: 15000 })).toHaveTextContent('Không tải được hóa đơn.')
  failed=false;fireEvent.click(screen.getByRole('button',{name:'Thử tải lại hóa đơn'}))
  // The refetch and the pane's fade-in run after the click; wait for both under suite load.
  const original = await screen.findByText('Hóa đơn gốc', {}, { timeout: 15000 })
  await waitFor(() => expect(original).toBeVisible(), { timeout: 15000 })
})

it('offers manual entry instead of approving an unknown PDF amount', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/invoices/inv_cups_0412'
    ? Promise.resolve(new Response(JSON.stringify({...original, allowed_actions:['approve','reject'], total_vnd:null, symbol:'', number:'', source:'upload', original_filename:'receipt.pdf', received_at:'2026-11-30T02:03:00Z', reason_codes:['NON_XML_SOURCE'], document:{...original.document,format:'pdf'}}))) : url.endsWith('/jobs') ? Promise.resolve(new Response('[]')) : fakeFetch(url, init)))
  const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
  await showInvoice('inv_cups_0412')
  expect(screen.queryByRole('button', {name:/^Duyệt /})).toBeNull()
  expect(screen.getByText(/receipt.pdf/)).toHaveTextContent('09:03:00 30/11/2026')
  // Motion transition may still be running: wait for it rather than racing it.
  await waitFor(() => expect(screen.getByText(/^Lá Xanh Quán 01 - Đồng Khởi · hạn/)).toBeVisible())
  await waitFor(() => expect(screen.getByRole('button', {name:/^Từ chối$/})).toBeVisible())
  await screen.findByRole('heading', {name:'Nhập số liệu từ ảnh hoặc PDF'})
  fireEvent.click(screen.getByRole('button', {name:/^Nhập số liệu$/}))
  expect(scroll).toHaveBeenCalled()
  scroll.mockRestore()
})

it('keeps a numbered invoice header and known approval amount unchanged', async () => {
  await showDecisionInvoice('inv_cups_0412')
  expect(await screen.findByRole('button', {name:'Duyệt 24.192.000đ'})).toBeVisible()
  expect(screen.getByText(/^1C26TAA · 00000412 · Lá Xanh Quán 01 - Đồng Khởi/)).toBeVisible()
  expect(screen.queryByText(/receipt.pdf/)).toBeNull()
})

it.each(['receipt.pdf', 'bill_01M88CMHND5A2ET0YSWY4D3S90.xml'])('hides metadata on numbered details: %s', async (filename) => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/invoices/inv_cups_0412'
    ? Promise.resolve(new Response(JSON.stringify({...original,original_filename:filename,received_at:'2026-11-30T02:03:00Z'}))) : fakeFetch(url,init)))
  await showInvoice('inv_cups_0412')
  await waitFor(() => expect(screen.getByText(/^1C26TAA · 00000412 · Lá Xanh/)).toBeVisible())
  expect(screen.queryByText(/09:03:00|receipt.pdf|bill_01/)).toBeNull()
})

it('preserves Section and Stat used by reports and operations', () => {
  render(<Section title="Báo cáo" action={<button>Xem chi tiết</button>}><Stat label="Tổng chi" value="123.000đ" hint="Trong tháng" /></Section>)
  expect(screen.getByText('Báo cáo')).toBeVisible()
  expect(screen.getByRole('button', {name:'Xem chi tiết'})).toBeVisible()
  expect(screen.getByText('Tổng chi')).toBeVisible()
  expect(screen.getByText('123.000đ')).toBeVisible()
  expect(screen.getByText('Trong tháng')).toBeVisible()
})

it('describes a system-named unnumbered PDF in the detail header', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/invoices/inv_cups_0412'
    ? Promise.resolve(new Response(JSON.stringify({...original,number:'',source:'scenario',total_vnd:null,original_filename:'inv_01M88CMHND5A2ET0YSWY4D3S90.pdf',received_at:'2026-11-30T02:03:00Z',document:{...original.document,format:'pdf'}}))) : fakeFetch(url,init)))
  await showInvoice('inv_cups_0412')
  expect(screen.getByText(/Chứng từ mô phỏng · 09:03:00/)).toBeInTheDocument()
  expect(screen.queryByText(/inv_01M88/)).toBeNull()
})

it('preserves a UUID-shaped user upload name through merchant mapping', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const original = INVOICES.inv_cups_0412.invoice
  const filename = 'manual-entry-6af9eda4-56af-4637-95dd-fca293e9b8e8.pdf'
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url === '/m/invoices/inv_cups_0412' ? Promise.resolve(new Response(JSON.stringify({...original,source:'upload',symbol:'',number:'',original_filename:filename}))) : fakeFetch(url,init)))
  await showInvoice('inv_cups_0412')
  await waitFor(() => expect(screen.getByText(filename)).toBeVisible()) // Motion transition may still be running
})

it('keeps numbered invoice titles used by sidebar chat and queue unchanged', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const { toSummary } = await import('../api/invoices')
  const invoice = INVOICES.inv_cups_0412.invoice
  const summary = toSummary(invoice, [])
  expect(invoiceTitle(summary)).toBe(`Hóa đơn ${invoice.symbol} · ${invoice.number}`)
  expect(summary.total_vnd).toBe(invoice.total_vnd)
  expect(summary.status).toBe(invoice.status)
})

it.each(['owner', 'accountant', 'store_manager'] as const)('shows real invoice trace for %s while retaining the original invoice section', async (role) => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids: ['sto_q1'] } })
  const backend = role === 'store_manager' ? storeManagerFetch() : fakeFetch
  const fetch = vi.fn(async (url: string, init?: RequestInit) => url.endsWith('/trace')
    ? new Response(JSON.stringify({ items: [{ at: '2026-11-30T01:02:00Z', actor: 'Nguyễn Lan', description: 'Nhập số liệu từ chứng từ', evidence: { source: 'Nhật ký thao tác hóa đơn', document: 'Hóa đơn tháng mười.pdf', facts: ['Nhập số liệu từ chứng từ'], amount_vnd: 110000 } }] }))
    : backend(url, init))
  vi.stubGlobal('fetch', fetch)
  await showInvoice('inv_cups_0412')
  fireEvent.click(screen.getByRole('button', { name: /^Truy vết/ }))
  // The trace and its evidence expand with motion; wait for each animation instead of its first frame.
  const actor = await screen.findByText('Nguyễn Lan')
  await waitFor(() => expect(actor).toBeVisible())
  await waitFor(() => expect(screen.getByText('Hóa đơn gốc')).toBeVisible())
  fireEvent.click(screen.getByText('Xem bằng chứng'))
  await waitFor(() => expect(screen.getByText('Hóa đơn tháng mười.pdf')).toBeVisible())
  expect(fetch.mock.calls.filter(([url]) => url.endsWith('/trace'))).toHaveLength(1)
  // Viewing the trace never writes: every call is a read.
  expect(fetch.mock.calls.every(([, init]) => (init?.method ?? 'GET') === 'GET')).toBe(true)
})

describe('T11c2 purchase order pane on the merchant API', () => {
  const ESCROWS = '/m/escrows?vendor_id=ven_1&limit=200'
  const ESCROW = { escrow_id: 'esc_fixture', purchase_order_id: 'po_fixture', status: 'held', amount_vnd: 8_424_000, expires_on: '2026-12-12' }
  const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))
  const poFetch = (writes: { key: string | null }[], { failFirstWrite = false, loseResponse = false, failReads = { value: false } } = {}) => {
    const base = escrowFetch({ stage: 'held' })
    return vi.fn((url: string, init?: RequestInit) => {
      // The escrow sits on the second page: the pane must follow next_cursor.
      if (url === ESCROWS) return json({ items: [], next_cursor: '200' })
      if (url === `${ESCROWS}&cursor=200`) return json({ items: [ESCROW], next_cursor: null })
      if (url === PO_API && failReads.value) return json({ code: 'UPSTREAM_UNAVAILABLE' }, 503)
      if (url === '/m/goods-receipts' && init?.method === 'POST') {
        writes.push({ key: new Headers(init.headers).get('Idempotency-Key') })
        if (loseResponse && writes.length === 1) return Promise.resolve(base(url, init)).then(() => Promise.reject(new TypeError('network')))
        if (failFirstWrite && writes.length === 1) return Promise.reject(new TypeError('network'))
      }
      return base(url, init)
    })
  }
  const as = (role: 'owner' | 'accountant' | 'store_manager', store_ids: string[] = []) =>
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_fixture', name: 'Demo', role, store_ids } })

  it('shows names, the price before VAT and the escrow, never SKUs or ids', async () => {
    as('owner')
    vi.stubGlobal('fetch', poFetch([]))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    expect(await screen.findByText('Công ty Hương Việt')).toBeInTheDocument()
    expect(screen.getByText(/Quán Quận 1 · đặt/)).toBeInTheDocument()
    expect(screen.getByText('Đường nước 25kg')).toBeInTheDocument()
    expect(screen.getByText('65.000đ / đơn vị, chưa VAT')).toBeInTheDocument()
    expect(await screen.findByText(/Cọc tạm giữ 8.424.000đ: đang giữ/)).toBeInTheDocument()
    expect(screen.queryByText(/gồm VAT|SUG-LIQ|po_fixture|ven_1/)).toBeNull()
  })

  it('confirms goods with one Idempotency-Key reused after an unknown outcome', async () => {
    as('owner')
    const writes: { key: string | null }[] = []
    vi.stubGlobal('fetch', poFetch(writes, { failFirstWrite: true }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ kết quả')
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByText('Đã xác nhận nhận hàng.')).toBeInTheDocument()
    expect(writes).toHaveLength(2)
    expect(writes[0].key).toBeTruthy()
    expect(writes[1].key).toBe(writes[0].key)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Xác nhận đã nhận đủ hàng' })).toBeNull())
    expect(screen.getByText('Đã nhận đủ')).toBeInTheDocument()
  })

  it('offers the confirmation only to the owner and the manager of that store', async () => {
    for (const [role, stores, allowed] of [['accountant', [], false], ['store_manager', ['sto_other'], false], ['store_manager', ['sto_q1'], true]] as const) {
      as(role, [...stores])
      const fetch = poFetch([])
      vi.stubGlobal('fetch', fetch)
      show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
      await screen.findByText('Đường nước 25kg')
      expect(!!screen.queryByRole('button', { name: 'Xác nhận đã nhận đủ hàng' })).toBe(allowed)
      if (role === 'store_manager') expect(fetch.mock.calls.some(([url]) => url.startsWith('/m/escrows'))).toBe(false)
      cleanup()
    }
  })

  it('keeps the receipt key across a reload for the same user only', async () => {
    as('owner')
    const writes: { key: string | null }[] = []
    vi.stubGlobal('fetch', poFetch(writes, { failFirstWrite: true }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ kết quả')
    cleanup()
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    await waitFor(() => expect(writes).toHaveLength(2))
    expect(writes[1].key).toBe(writes[0].key)
    cleanup()
    saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'usr_other', name: 'Khác', role: 'owner', store_ids: [] } })
    vi.stubGlobal('fetch', poFetch(writes, { failFirstWrite: true }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    await waitFor(() => expect(writes).toHaveLength(3))
    expect(writes[2].key).not.toBe(writes[0].key)
  })

  it('settles an unknown outcome when the refetch shows the receipt', async () => {
    as('owner')
    vi.stubGlobal('fetch', poFetch([], { loseResponse: true }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByText('Lần gửi trước đã tới máy chủ: phiếu nhập hàng đã được ghi nhận.')).toBeInTheDocument()
    expect(screen.queryByText(/Chưa rõ kết quả|Đã xác nhận nhận hàng\./)).toBeNull()
    expect(screen.queryByRole('button', { name: 'Xác nhận đã nhận đủ hàng' })).toBeNull()
  })

  it('hides the button from the returned receipt even when the refetch fails, keeping old data', async () => {
    as('owner')
    const failReads = { value: false }
    const fetch = poFetch([], { failReads })
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url === '/m/goods-receipts' && init?.method === 'POST') failReads.value = true
      return fetch(url, init)
    }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByText(/Không tải lại được đơn nhập/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Xác nhận đã nhận đủ hàng' })).toBeNull()
    expect(screen.getByText('Đường nước 25kg')).toBeInTheDocument()
    expect(screen.getByText('Đã nhận đủ')).toBeInTheDocument()
  })

  it('shows the escrow loading state, never a missing escrow, while pages load', async () => {
    as('owner')
    vi.stubGlobal('fetch', poFetch([]))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    expect(await screen.findByText('Đang tải cọc tạm giữ…')).toBeInTheDocument()
    expect(await screen.findByText(/Cọc tạm giữ 8.424.000đ: đang giữ/)).toBeInTheDocument()
  })

  it('shows the server reason for a definite conflict instead of success', async () => {
    as('owner')
    const base = poFetch([])
    let recorded = false
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url === '/m/goods-receipts' && init?.method === 'POST') {
        recorded = true
        return Promise.resolve(new Response(JSON.stringify({ code: 'INVALID_STATE', title: 'Invalid', detail: 'Đơn đặt hàng đã có phiếu nhập.' }), { status: 409 }))
      }
      if (url === PO_API && recorded) return Promise.resolve(base(url, init)).then(async (r) => new Response(JSON.stringify({ ...(await r.json()), status: 'received', goods_receipts: [{ goods_receipt_id: 'grn_other', purchase_order_id: 'po_fixture', store_id: 'sto_q1', lines: [{ sku: 'SUG-LIQ', quantity_received: '120' }], confirmed_by: 'usr_x', confirmed_at: '2026-11-28T08:00:00Z' }] }), { status: 200 }))
      return base(url, init)
    }))
    show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' })
    fireEvent.click(await screen.findByRole('button', { name: 'Xác nhận đã nhận đủ hàng' }))
    expect(await screen.findByText(/Đơn này đã có phiếu nhập hàng\./)).toBeInTheDocument()
    expect(screen.queryByText(/Đã xác nhận nhận hàng\.|đã được ghi nhận/)).toBeNull()
  })
})

it('T13 shows paid as current state and yellow only as investigation history', async () => {
  await showDecisionInvoice('inv_cups_0412', { detail: { status: 'paid', severity: 'yellow', payment: null, escrow: { escrow_id: 'esc_released', status: 'released' } } })
  // The receipt fades in, so wait for visibility instead of asserting on the first frame.
  await waitFor(() => expect(screen.getByText('Kết quả điều tra: Vàng')).toBeVisible())
  expect(screen.getAllByText('Đã chi').length).toBeGreaterThan(0)
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Biên nhận' })).toBeVisible())
})

it.each([false, true])('T13 callback notice matches Gate cross-alert evidence: %s', async (crossAlert) => {
  const backend = decisionFetch({ verification: true, detail: { reason_codes: ['PAYEE_VERIFICATION_REQUIRED'] } })
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const response = await backend(url, init)
    if (url === `${APPROVAL_API}/approval-preview`) {
      const preview = await response.json()
      return new Response(JSON.stringify({ ...preview, gate_reasons: [{
        code: crossAlert ? 'CROSS_ALERT_UNVERIFIED' : 'PAYEE_VERIFICATION_REQUIRED', layer: 'hard_rule', detail: 'Cần gọi lại.',
      }] }))
    }
    return response
  }))
  await showInvoice('inv_cups_0412')
  if (crossAlert) expect(await screen.findByText(/Người nhận khớp cảnh báo chéo/)).toBeVisible()
  else {
    expect(await screen.findByText('Cần gọi lại số điện thoại lưu sẵn của người bán để xác minh trước khi duyệt.')).toBeVisible()
    expect(screen.queryByText(/Người nhận khớp cảnh báo chéo/)).toBeNull()
  }
})

it('T13 preserves the unaffected queue route and invoice navigation', async () => {
  const onPane = show({kind:'queue'})
  fireEvent.click(await screen.findByRole('button', {name:/Bao bì Mẫu/}))
  expect(onPane).toHaveBeenCalledWith({kind:'invoice', invoiceId:'inv_cups_0412'})
})

it('attaches the displayed purchase order when opening its payables chat', async () => {
  const onChat = vi.fn()
  vi.stubGlobal('fetch', vi.fn(escrowFetch({ stage: 'held' })))
  show({ kind: 'purchase_order', purchaseOrderId: 'po_fixture' }, vi.fn(), onChat)
  const ask = await screen.findByRole('button', { name: /Hỏi Công nợ phải trả về đơn này/ })
  await waitFor(() => expect(ask).toBeEnabled())
  fireEvent.click(ask)
  expect(onChat).toHaveBeenCalledWith(expect.objectContaining({ botId: 'accounts-payable', purchaseOrderId: 'po_fixture', fresh: true }))
  expect(screen.getByText('Đặt và nhận')).toBeInTheDocument()
})

it('T18 shows collected invoices in the queue without codes and preserves pending invoice navigation', async () => {
  const base = vi.fn(fakeFetch)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const response = await base(url, init)
    if (!url.startsWith('/m/invoices?')) return response
    const page = await response.json()
    page.items.push({ ...page.items[0], invoice_id: 'inv_collected', vendor_name: 'Người bán mới nhận', status: 'new', severity: null, reason_codes: ['HIDDEN_INSTRUCTION'] })
    return new Response(JSON.stringify(page))
  }))
  const onPane = show({ kind: 'queue' })
  fireEvent.click(await screen.findByRole('button', { name: /Người bán mới nhận.*Chưa phân tích/ }))
  expect(onPane).toHaveBeenCalledWith({ kind: 'invoice', invoiceId: 'inv_collected' })
  fireEvent.click(screen.getByRole('button', { name: /Bao bì Mẫu/ }))
  expect(onPane).toHaveBeenCalledWith({ kind: 'invoice', invoiceId: 'inv_cups_0412' })
  expect(screen.queryByText('HIDDEN_INSTRUCTION')).toBeNull()
})

it('titles a new invoice Chưa phân tích and retains the active investigation title', async () => {
  await showDecisionInvoice('inv_cups_0412', { detail: { status: 'new', severity: null, brief: null }, actions: [] })
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Chưa phân tích' })).toBeVisible())
  expect(screen.queryByRole('heading', { name: 'Đang điều tra' })).toBeNull()
  cleanup()
  await showDecisionInvoice('inv_cups_0412', { detail: { status: 'investigating', severity: null, brief: null }, actions: [] })
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Đang điều tra' })).toBeVisible())
})

it('recovers an escrow-held source invoice with no linked order without offering unlink', async () => {
  const { posts } = await showDecisionInvoice('inv_cups_0412', {
    heldEscrow: true, detail: { status: 'escrow_held', purchase_order_id: null, approval: null },
  })
  const link = await screen.findByRole('button', { name: 'Gắn đơn này' })
  expect(link).toBeEnabled()
  fireEvent.click(link)
  await waitFor(() => expect(posts()).toContainEqual([
    `${APPROVAL_API}:link-purchase-order`, { purchase_order_id: 'po_fixture' },
  ]))
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Gắn đơn này' })).toBeNull())
  expect(screen.queryByRole('button', { name: 'Gỡ đơn này' })).toBeNull()
})

it('retains amount and approval guards when recovering an escrow-held source invoice', async () => {
  await showDecisionInvoice('inv_cups_0412', {
    heldEscrow: 24_000_000, detail: { status: 'escrow_held', purchase_order_id: null, approval: null },
  })
  expect(await screen.findByRole('button', { name: 'Gắn đơn này' })).toBeDisabled()
  cleanup()
  await showDecisionInvoice('inv_cups_0412', {
    heldEscrow: true, detail: { status: 'escrow_held', purchase_order_id: null,
      approval: { approval_id: 'apr_active', status: 'active', method: 'single', approver_user_id: 'usr_fixture', created_at: '2026-12-01T00:00:00Z' } },
  })
  expect(screen.queryByRole('button', { name: 'Gắn đơn này' })).toBeNull()
})

it('T20 preserves shared section/stat callers used by reports and operating screens', () => {
  render(<Section title="Nội dung từ báo cáo"><Stat label="Số liệu từ máy chủ" value="123.456đ" hint="Khoản đã trả" /><button>Hành động hiện có</button></Section>)
  expect(screen.getByRole('heading', { name: 'Nội dung từ báo cáo' })).toBeInTheDocument()
  expect(screen.getByText('Số liệu từ máy chủ')).toBeInTheDocument()
  expect(screen.getByText('123.456đ')).toBeInTheDocument()
  expect(screen.getByText('Khoản đã trả')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Hành động hiện có' })).toBeEnabled()
})

it('T20 distinguishes multiple evidence locations for assistive technology while preserving the existing locator', async () => {
  const { INVOICES } = await import('../test/api-fixtures')
  const raw = INVOICES.inv_cups_0412.invoice
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/m/invoices/inv_cups_0412/findings') return Response.json([{ ...INVOICES.inv_cups_0412.findings[0], evidence: [
      { kind: 'invoice_line', ref_id: raw.lines[0].line_id, tool_call_id: 'call' },
      { kind: 'invoice_document', ref_id: raw.document.document_id, tool_call_id: 'call' },
    ] }])
    return fakeFetch(url, init)
  }))
  show({ kind: 'invoice', invoiceId: 'inv_cups_0412' })
  await screen.findByRole('button', { name: 'Chỉ chỗ này trên hóa đơn gốc · Hóa đơn gốc' })
  expect(screen.getByRole('button', { name: 'Chỉ chỗ này trên hóa đơn gốc' })).toHaveAttribute('aria-description', `Dòng ${raw.lines[0].position} trên hóa đơn`)
  expect(screen.getByRole('button', { name: 'Chỉ chỗ này trên hóa đơn gốc · Hóa đơn gốc' })).toHaveAttribute('aria-description', 'Hóa đơn gốc')
})

it('the side pane can be widened from its left edge and remembers the width', () => {
  localStorage.clear()
  const show = () => render(<QueryClientProvider client={new QueryClient()}><RightPane pane={{ kind: 'mandate' }} userName="Demo" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} /></QueryClientProvider>)
  const first = show()
  const handle = screen.getByRole('separator', { name: /đổi độ rộng/ })
  expect(handle).toHaveAttribute('aria-valuenow', '420')
  fireEvent.keyDown(handle, { key: 'ArrowLeft' })
  expect(handle).toHaveAttribute('aria-valuenow', '460')
  first.unmount()
  show()
  expect(screen.getByRole('separator', { name: /đổi độ rộng/ })).toHaveAttribute('aria-valuenow', '460')
  fireEvent.doubleClick(screen.getByRole('separator', { name: /đổi độ rộng/ }))
  expect(screen.getByRole('separator', { name: /đổi độ rộng/ })).toHaveAttribute('aria-valuenow', '420')
})
