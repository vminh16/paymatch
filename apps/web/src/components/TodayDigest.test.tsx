import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DailyDigest } from '../api/digest'
import { useTenantEvents } from '../api/queries'
import App from '../App'
import { saveSession } from '../lib/session'
import { CHALLENGE_API, VERIFY_API, fakeFetch } from '../test/api-fixtures'
import { RightPane } from './RightPane'
import { ChatView } from './ChatView'
import { TodayDigestCard, TodayDigestPane } from './TodayDigest'

const DIGEST_OWNER: DailyDigest = {
  date: '2026-11-26',
  as_of: '2026-11-26T09:00:00+07:00',
  new_today: { count: 3, total_vnd: 47_000_000 },
  new_by_source: [
    { source: 'email', source_label: 'Email', count: 2, total_vnd: 41_000_000 },
    { source: 'bill_pay', source_label: 'Hóa đơn điện nước', count: 1, total_vnd: 6_000_000 },
    { source: 'upload', source_label: 'Tải lên', count: 0, total_vnd: 0 },
  ],
  by_severity: [
    { severity: 'green', label: 'Xanh (không có vấn đề)', count: 1, total_vnd: 10_000_000, share_pct: 33.33 },
    { severity: 'yellow', label: 'Vàng (cần xem xét)', count: 1, total_vnd: 6_000_000, share_pct: 33.33 },
    { severity: 'red', label: 'Đỏ (bị chặn)', count: 1, total_vnd: 31_000_000, share_pct: 33.33 },
    { severity: 'pending', label: 'Đang kiểm tra', count: 0, total_vnd: 0, share_pct: 0 },
  ],
  auto_paid_today: { count: 1, total_vnd: 10_000_000 },
  auto_paid_payments: [
    {
      invoice_id: 'inv_paid_1',
      vendor_name: 'Cà Phê Tây Nguyên',
      number: '00001425',
      amount_vnd: 10_000_000,
      settled_at: '2026-11-26T08:15:00+07:00',
      source_label: 'Thanh toán qua PayMatch',
    },
  ],
  blocked: { count: 1, total_vnd: 31_000_000 },
  blocked_invoices: [
    {
      invoice_id: 'inv_blk_1',
      vendor_name: 'Sữa Đồng Xanh',
      symbol: '1C26TSD',
      number: '00001180',
      amount_vnd: 31_000_000,
      received_on: '2026-11-26',
      due_on: '2026-11-28',
      store_name: 'Quán 01',
      reason_labels: ['Yêu cầu đổi tài khoản thụ hưởng'],
    },
  ],
  awaiting_approval: { count: 1, total_vnd: 6_000_000 },
  awaiting_approval_invoices: [
    {
      invoice_id: 'inv_pend_1',
      vendor_name: 'Cấp nước TP',
      symbol: '1C26TCN',
      number: '00000088',
      amount_vnd: 6_000_000,
      severity: 'green',
      received_on: '2026-11-26',
      due_on: '2026-11-27',
      store_name: 'Quán 03',
      reason_labels: [],
      bulk_eligible: true,
    },
  ],
  bulk_eligible: { count: 1, total_vnd: 6_000_000 },
  bulk_eligible_invoice_ids: ['inv_pend_1'],
  approval_guidance: 'Bạn là Chủ chuỗi: có thể duyệt từng hóa đơn hoặc duyệt hàng loạt phần đủ điều kiện (cần xác thực mạnh).',
  can_approve: true,
  can_bulk_approve: true,
  due_vs_balance: {
    window_days: 7,
    from: '2026-11-26',
    to: '2026-12-02',
    due: { count: 1, total_vnd: 6_000_000 },
    undated: { count: 0, total_vnd: 0 },
    wallet_balance_vnd: 40_000_000,
    wallet_as_of: '2026-11-26T09:00:00+07:00',
    remaining_vnd: 34_000_000,
    sufficient: true,
    days: [
      { date: '2026-11-26', count: 0, total_vnd: 0, height_pct: 0 },
      { date: '2026-11-27', count: 1, total_vnd: 6_000_000, height_pct: 100 },
    ],
  },
  summary_lines: ['Ngày 26/11/2026: nhận mới 3 hóa đơn (47.000.000đ).'],
  scope_note: 'Hóa đơn mới, màu sắc và tự chi tính theo ngày nghiệp vụ 26/11/2026.',
  suggested_actions: [],
}

const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))

function setRole(role: 'owner' | 'accountant' | 'store_manager') {
  saveSession({
    session_jwt: 'jwt',
    momo_token: 'momo',
    expires_at: '2099-01-01T00:00:00Z',
    user: { user_id: `usr_${role}`, name: role, role, store_ids: role === 'store_manager' ? ['sto_1'] : [] },
  })
}

afterEach(() => {
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

describe('TodayDigestCard and TodayDigestPane', () => {
  it('reports money about to leave, flags what the auto-pay rule approved, and opens the list', async () => {
    setRole('owner')
    const upcoming = {
      upcoming: { count: 2, total_vnd: 31_500_000 },
      upcoming_payments: [
        { invoice_id: 'inv_auto', vendor_name: 'Cà Phê Tây Nguyên', number: '00000001', amount_vnd: 26_500_000, scheduled_for: '2026-11-27', by_mandate: true, store_name: null },
        { invoice_id: 'inv_late', vendor_name: 'Bao bì Việt', number: '00000002', amount_vnd: 5_000_000, scheduled_for: '2026-11-30', by_mandate: false, store_name: null },
      ],
    }
    vi.stubGlobal('fetch', vi.fn(() => reply({ ...DIGEST_OWNER, ...upcoming })))
    const openDetail = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TodayDigestCard onAskAssistant={vi.fn()} onOpenDetail={openDetail} onAction={vi.fn()} />
      </QueryClientProvider>,
    )
    const note = await screen.findByRole('note', { name: 'Sắp trừ tiền' })
    expect(note).toHaveTextContent('2 khoản · 31.500.000đ · sớm nhất ngày 27/11/2026 · 1 khoản do quy tắc tự chi duyệt')
    expect(note).toHaveTextContent('Bạn vẫn hủy được từng khoản trước ngày chi.')
    fireEvent.click(within(note).getByRole('button', { name: 'Xem các khoản sắp chi' }))
    expect(openDetail).toHaveBeenCalled()
  })

  it('shows honest loading and error with working retry, never fake zeros', async () => {
    setRole('owner')
    let calls = 0
    vi.stubGlobal('fetch', vi.fn(() => {
      calls += 1
      return calls === 1 ? reply({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Lỗi tải' }, 503) : reply(DIGEST_OWNER)
    }))

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TodayDigestCard onAskAssistant={vi.fn()} onOpenDetail={vi.fn()} onAction={vi.fn()} />
      </QueryClientProvider>,
      { reactStrictMode: true },
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được tóm tắt hôm nay')
    expect(screen.queryByText('0đ')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
    expect(await screen.findByText('Hôm nay · 26/11/2026')).toBeInTheDocument()
    expect(screen.getByText('47.000.000đ')).toBeInTheDocument()
  })

  it('respects P1/P2 role controls for owner, accountant and store_manager', async () => {
    const onAsk = vi.fn()
    const onAction = vi.fn()

    // Owner sees queue, blocked, and bulk approval buttons + wallet balance
    setRole('owner')
    vi.stubGlobal('fetch', vi.fn(() => reply(DIGEST_OWNER)))
    const r1 = render(
      <QueryClientProvider client={new QueryClient()}>
        <TodayDigestCard onAskAssistant={onAsk} onOpenDetail={vi.fn()} onAction={onAction} />
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('button', { name: /Xem trước duyệt hàng loạt/ })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: /Mở danh sách bị chặn/ }))
    expect(onAction).toHaveBeenCalledWith({ kind: 'open_blocked_list', target_ids: [], label: 'Mở danh sách bị chặn' })
    fireEvent.click(screen.getByRole('button', { name: 'Nhờ trợ lý nhận xét hôm nay' }))
    expect(onAsk).toHaveBeenCalledWith('Hôm nay 26/11/2026', expect.stringContaining('26/11/2026'))
    r1.unmount()

    // Accountant sees queue & blocked, NOT bulk approval (P1)
    setRole('accountant')
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        reply({
          ...DIGEST_OWNER,
          can_approve: false,
          can_bulk_approve: false,
          approval_guidance: 'Bạn là Kế toán: rà soát chứng từ và chuyển Chủ chuỗi duyệt chi.',
        }),
      ),
    )
    const r2 = render(
      <QueryClientProvider client={new QueryClient()}>
        <TodayDigestCard onAskAssistant={vi.fn()} onOpenDetail={vi.fn()} onAction={vi.fn()} />
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('button', { name: /Mở hàng chờ duyệt/ })).toBeEnabled()
    expect(screen.queryByRole('button', { name: /Xem trước duyệt hàng loạt/ })).toBeNull()
    r2.unmount()

    // Store manager sees store-scoped due only, NO wallet balance and NO queue/bulk buttons
    setRole('store_manager')
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        reply({
          ...DIGEST_OWNER,
          can_approve: false,
          can_bulk_approve: false,
          due_vs_balance: {
            ...DIGEST_OWNER.due_vs_balance,
            wallet_balance_vnd: null,
            wallet_as_of: null,
            remaining_vnd: null,
            sufficient: null,
          },
        }),
      ),
    )
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TodayDigestCard onAskAssistant={vi.fn()} onOpenDetail={vi.fn()} onAction={vi.fn()} />
      </QueryClientProvider>,
    )
    expect(await screen.findByText(/thuộc quán được giao/)).toBeInTheDocument()
    expect(screen.queryByText(/Số dư ví/)).toBeNull()
    expect(screen.queryByRole('button', { name: /Mở hàng chờ duyệt/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Xem trước duyệt hàng loạt/ })).toBeNull()
  })

  it('renders full TodayDigestPane with chart, Vietnamese blocked reasons, exact bulk invoiceIds, and assistant hand-off', async () => {
    setRole('owner')
    vi.stubGlobal('fetch', vi.fn(() => reply(DIGEST_OWNER)))
    const onPane = vi.fn()
    const onChat = vi.fn()

    render(
      <QueryClientProvider client={new QueryClient()}>
        <TodayDigestPane onPane={onPane} onChat={onChat} />
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Yêu cầu đổi tài khoản thụ hưởng')).toBeInTheDocument()
    expect(screen.getByRole('figure', { name: 'Lịch đến hạn theo ngày' })).toBeInTheDocument()
    expect(screen.queryByText(/PAYEE_CHANGE_REQUEST|BLOCKED_INVOICE|inv_blk_1/)).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Nhờ trợ lý nhận xét hôm nay' }))
    expect(onChat).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', fresh: true }))

    fireEvent.click(screen.getByRole('button', { name: 'Mở danh sách' }))
    expect(onPane).toHaveBeenCalledWith({ kind: 'queue', filter: 'blocked' })

    fireEvent.click(screen.getByRole('button', { name: /Xem trước duyệt hàng loạt/ }))
    expect(onPane).toHaveBeenCalledWith({ kind: 'bulk', invoiceIds: ['inv_pend_1'] })
  })

  it('sends EXACT server-supplied invoiceIds to /m/approval-batches:preview without substituting queue pending list (P2)', async () => {
    setRole('owner')
    const previewBodies: unknown[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        if (url === '/m/approval-batches:preview' && init?.method === 'POST') {
          previewBodies.push(JSON.parse(String(init.body)))
          return reply(
            {
              preview_id: 'prv_1',
              mandate_version: 1,
              action_hash: 'hash_1',
              expires_at: '2026-11-26T09:15:00Z',
              eligible_total_vnd: 6_000_000,
              items: [{ invoice_id: 'inv_server_only', intent_hash: 'ih_1', eligible: true, excluded_reason: null, amount_vnd: 6_000_000 }],
            },
            201,
          )
        }
        if (url === '/m/approval-queue') {
          return reply({
            groups: [
              {
                key: 'g1',
                label: 'Hàng chờ',
                count: 3,
                total_vnd: 18_000_000,
                bulk_approvable_count: 1,
                invoices: [
                  { invoice_id: 'inv_q_1', store_id: 'sto_1', vendor_id: 'ven_1', vendor_name: 'NCC 1', seller_tax_id: '01', symbol: '1C', number: '001', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 6_000_000, status: 'pending_approval', severity: 'green', reason_codes: ['OK'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                  { invoice_id: 'inv_server_only', store_id: 'sto_1', vendor_id: 'ven_2', vendor_name: 'NCC Server', seller_tax_id: '02', symbol: '1C', number: '002', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 6_000_000, status: 'pending_approval', severity: 'green', reason_codes: ['OK'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                  { invoice_id: 'inv_q_3', store_id: 'sto_1', vendor_id: 'ven_3', vendor_name: 'NCC 3', seller_tax_id: '03', symbol: '1C', number: '003', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 6_000_000, status: 'pending_approval', severity: 'yellow', reason_codes: ['PRICE_ABOVE_CONTRACT'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                ],
              },
            ],
          })
        }
        if (url === '/m/vendors' || url === '/m/stores') return reply([])
        return reply({ items: [], next_cursor: null })
      }),
    )

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RightPane
          pane={{ kind: 'bulk', invoiceIds: ['inv_server_only'] }}
          userName="Lan"
          onClose={vi.fn()}
          onPane={vi.fn()}
          onChat={vi.fn()}
        />
      </QueryClientProvider>,
    )

    expect(await screen.findByRole('button', { name: /Xác thực và duyệt 1 khoản/ })).toBeInTheDocument()
    expect(previewBodies).toEqual([{ invoice_ids: ['inv_server_only'] }])
  })

  it('isolates bulk approval result and Idempotency-Key per exact id set: approving A then opening B previews B (Round-2 P1 #2)', async () => {
    setRole('owner')
    const previewCalls: { ids: string[]; idemKey: string | null }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        if (url === '/m/approval-batches:preview' && init?.method === 'POST') {
          const body = JSON.parse(String(init.body)) as { invoice_ids: string[] }
          const headers = new Headers(init.headers)
          previewCalls.push({ ids: body.invoice_ids, idemKey: headers.get('Idempotency-Key') })
          const invId = body.invoice_ids[0]
          return reply(
            {
              preview_id: `prv_${invId}`,
              mandate_version: 1,
              action_hash: `hash_${invId}`,
              expires_at: '2099-01-01T00:00:00Z',
              eligible_total_vnd: invId === 'inv_batch_a' ? 5_000_000 : 8_000_000,
              items: [{ invoice_id: invId, intent_hash: `ih_${invId}`, eligible: true, excluded_reason: null, amount_vnd: invId === 'inv_batch_a' ? 5_000_000 : 8_000_000 }],
            },
            201,
          )
        }
        if (url === CHALLENGE_API && init?.method === 'POST') {
          return reply({ challenge_id: 'chl_1', expires_at: '2099-01-01T00:00:00Z' }, 201)
        }
        if (url === VERIFY_API && init?.method === 'POST') {
          return reply({ auth_proof: 'proof_ok' }, 200)
        }
        if (url === '/m/approval-batches' && init?.method === 'POST') {
          return reply(
            {
              batch_id: 'bat_a',
              preview_id: 'prv_inv_batch_a',
              mandate_version: 1,
              created_by: 'usr_owner',
              created_at: '2026-11-26T09:05:00Z',
              items: [{ invoice_id: 'inv_batch_a', intent_hash: 'ih_inv_batch_a', result: 'approved', excluded_reason: null, approval_id: 'apr_1' }],
            },
            201,
          )
        }
        if (url === '/m/approval-queue') {
          return reply({
            groups: [
              {
                key: 'g1',
                label: 'Hàng chờ',
                count: 2,
                total_vnd: 13_000_000,
                bulk_approvable_count: 2,
                invoices: [
                  { invoice_id: 'inv_batch_a', store_id: 'sto_1', vendor_id: 'ven_1', vendor_name: 'NCC A', seller_tax_id: '01', symbol: '1C', number: '001', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 5_000_000, status: 'pending_approval', severity: 'green', reason_codes: ['OK'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                  { invoice_id: 'inv_batch_b', store_id: 'sto_1', vendor_id: 'ven_2', vendor_name: 'NCC B', seller_tax_id: '02', symbol: '1C', number: '002', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 8_000_000, status: 'pending_approval', severity: 'green', reason_codes: ['OK'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                ],
              },
            ],
          })
        }
        if (url === '/m/vendors' || url === '/m/stores') return reply([])
        return reply({ items: [], next_cursor: null })
      }),
    )

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const view = render(
      <QueryClientProvider client={qc}>
        <RightPane
          pane={{ kind: 'bulk', invoiceIds: ['inv_batch_a'] }}
          userName="Lan"
          onClose={vi.fn()}
          onPane={vi.fn()}
          onChat={vi.fn()}
        />
      </QueryClientProvider>,
    )

    // 1. Approve Batch A
    fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt 1 khoản.*5\.000\.000đ/ }))
    const otpInput = await screen.findByLabelText(/Mã OTP/)
    fireEvent.change(otpInput, { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
    expect(await screen.findByText('Đã duyệt')).toBeInTheDocument()

    // 2. Open Batch B in the SAME QueryClient — must NOT show A's 'Đã duyệt' and MUST preview B!
    view.rerender(
      <QueryClientProvider client={qc}>
        <RightPane
          pane={{ kind: 'bulk', invoiceIds: ['inv_batch_b'] }}
          userName="Lan"
          onClose={vi.fn()}
          onPane={vi.fn()}
          onChat={vi.fn()}
        />
      </QueryClientProvider>,
    )

    expect(await screen.findByRole('button', { name: /Xác thực và duyệt 1 khoản.*8\.000\.000đ/ })).toBeInTheDocument()
    expect(screen.queryByText('Đã duyệt', { exact: true })).toBeNull()
    expect(previewCalls).toHaveLength(2)
    expect(previewCalls[0].ids).toEqual(['inv_batch_a'])
    expect(previewCalls[1].ids).toEqual(['inv_batch_b'])
    expect(previewCalls[0].idemKey).toBeTruthy()
    expect(previewCalls[1].idemKey).toBeTruthy()
    expect(previewCalls[0].idemKey).not.toBe(previewCalls[1].idemKey)
  })

  it('preserves existing unsent draft when clicking Nhờ trợ lý nhận xét hôm nay (Finding 6)', async () => {
    setRole('owner')
    vi.stubGlobal('fetch', vi.fn(fakeFetch))

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <App />
      </QueryClientProvider>,
    )

    const composer = await screen.findByPlaceholderText(/Nhắn Kế toán trưởng/)
    fireEvent.change(composer, { target: { value: 'Bản nháp quan trọng của tôi' } })

    const askBtn = await screen.findByRole('button', { name: 'Nhờ trợ lý nhận xét hôm nay' })
    fireEvent.click(askBtn)

    // New fresh composer has the prepared digest prompt, AND previous draft is preserved!
    await waitFor(() =>
      expect((screen.getByPlaceholderText(/Nhắn Kế toán trưởng/) as HTMLTextAreaElement).value).toContain('Hôm nay có gì?'),
    )
    const restoreBtn = screen.getByRole('button', { name: /Quay lại bản nháp: Bản nháp quan trọng của tôi/ })
    expect(restoreBtn).toBeInTheDocument()
    fireEvent.click(restoreBtn)
    await waitFor(() => expect(screen.getByPlaceholderText(/Nhắn Kế toán trưởng/)).toHaveValue('Bản nháp quan trọng của tôi'))
  })

  it('invalidates digest and sources queries on /m/events SSE updates (Finding 6)', async () => {
    setRole('owner')
    let pushChunk!: (chunk: string) => void
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        pushChunk = (chunk: string) => controller.enqueue(new TextEncoder().encode(chunk))
      },
    })
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url === '/m/events') {
          return Promise.resolve(new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }))
        }
        return reply({})
      }),
    )

    const qc = new QueryClient()
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries')
    function Probe() {
      useTenantEvents()
      return null
    }

    render(
      <QueryClientProvider client={qc}>
        <Probe />
      </QueryClientProvider>,
    )

    await act(async () => {
      pushChunk('id: 1\nevent: invoice.status_changed\ndata: {"invoice_id":"inv_1"}\n\n')
      await Promise.resolve()
    })

    await waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['digest'] })
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['sources'] })
    })
  })

  it('filters RightPane queue to blocked invoices when opened via open_blocked_list', async () => {
    setRole('owner')
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url === '/m/approval-queue') {
          return reply({
            groups: [
              {
                key: 'g1',
                label: 'Hàng chờ',
                count: 2,
                total_vnd: 37_000_000,
                bulk_approvable_count: 1,
                invoices: [
                  { invoice_id: 'inv_blk_1', store_id: 'sto_1', vendor_id: 'ven_1', vendor_name: 'Sữa Đồng Xanh', seller_tax_id: '01', symbol: '1C', number: '1180', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 31_000_000, status: 'blocked', severity: 'red', reason_codes: ['PAYEE_CHANGE_REQUEST'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                  { invoice_id: 'inv_ok_1', store_id: 'sto_1', vendor_id: 'ven_2', vendor_name: 'Bao bì Mẫu', seller_tax_id: '02', symbol: '1C', number: '0412', issued_on: '2026-11-26', invoice_type: 'goods', total_vnd: 6_000_000, status: 'pending_approval', severity: 'yellow', reason_codes: ['PRICE_ABOVE_CONTRACT'], verification_required: false, due_on: null, scheduled_for: null, updated_at: '2026-11-26T09:00:00Z' },
                ],
              },
            ],
          })
        }
        return reply({ items: [], next_cursor: null })
      }),
    )
    const onPane = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RightPane pane={{ kind: 'queue', filter: 'blocked' }} userName="Lan" onClose={vi.fn()} onPane={onPane} onChat={vi.fn()} />
      </QueryClientProvider>,
    )
    const pane = await screen.findByRole('complementary', { name: 'Hàng chờ duyệt' })
    expect(await within(pane).findByText('Sữa Đồng Xanh')).toBeInTheDocument()
    expect(within(pane).queryByText('Bao bì Mẫu')).toBeNull()
    fireEvent.click(within(pane).getByRole('button', { name: 'Xem toàn bộ hàng chờ' }))
    await waitFor(() => expect(onPane).toHaveBeenCalledWith({ kind: 'queue' }))
  })

  it('renders AssistantMessage daily_digest tables with exact VND amounts and zero undefined (Blocking 1)', async () => {
    setRole('owner')
    vi.stubGlobal('fetch', vi.fn(fakeFetch))

    const conversation = {
      conversation_id: 'cnv_digest_1',
      user_id: 'usr_owner',
      title: 'Hôm nay có gì?',
      status: 'open' as const,
      context: { bot_id: 'chief-accountant' as const },
      created_at: '2026-11-26T09:00:00+07:00',
      updated_at: '2026-11-26T09:00:10+07:00',
      messages: [
        {
          message_id: 'cmg_u1',
          conversation_id: 'cnv_digest_1',
          job_id: null,
          role: 'user' as const,
          text: 'Hôm nay có gì?',
          status: 'completed' as const,
          citations: [],
          unverified_values: [],
          tables: [],
          proposed_actions: [],
          created_at: '2026-11-26T09:00:00+07:00',
        },
        {
          message_id: 'cmg_a1',
          conversation_id: 'cnv_digest_1',
          job_id: null,
          role: 'assistant' as const,
          text: 'Hóa đơn điện nước: 1 hóa đơn, 4.214.333đ. Xanh: 2 hóa đơn, 38.500.000đ. Số dư ví: 276.085.667đ.',
          status: 'completed' as const,
          citations: [{ tool_call_id: 'tcl_1', values: ['4.214.333', '38.500.000', '276.085.667'] }],
          unverified_values: [],
          tables: [
            {
              title: 'Hóa đơn mới theo nguồn',
              columns: ['Nguồn', 'Số hóa đơn', 'Tổng tiền'],
              rows: [
                ['Email', '14', 'Chưa đủ dữ liệu'],
                ['Hóa đơn điện nước', '1', '4.214.333đ'],
                ['Tải lên', '0', '0đ'],
              ],
              tool_call_id: 'tcl_1',
            },
            {
              title: 'Tổng quan trong ngày',
              columns: ['Nội dung', 'Số lượng', 'Tổng tiền'],
              rows: [
                ['Xanh (không có vấn đề)', '2', '38.500.000đ'],
                ['Đỏ (bị chặn)', '5', '83.120.000đ'],
                ['Tự chi hôm nay', '2', '38.500.000đ'],
                ['Bị chặn hiện tại', '5', '83.120.000đ'],
                ['Số dư ví', '—', '276.085.667đ'],
              ],
              tool_call_id: 'tcl_1',
            },
          ],
          proposed_actions: [],
          created_at: '2026-11-26T09:00:10+07:00',
        },
      ],
    }

    const view = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ChatView
          conversation={conversation}
          bot="chief-accountant"
          sending={false}
          onSend={vi.fn()}
          onNew={vi.fn()}
          onAction={vi.fn()}
          onUpload={vi.fn()}
          onOpenInvoice={vi.fn()}
        />
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Hóa đơn mới theo nguồn')).toBeInTheDocument()
    expect(screen.getAllByText('4.214.333đ').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('38.500.000đ').length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText('83.120.000đ').length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText('276.085.667đ').length).toBeGreaterThanOrEqual(1)
    expect(view.container.textContent).not.toContain('undefined')
    expect(view.container.textContent).not.toMatch(/[\uE000\uE001]/)
  })
})
