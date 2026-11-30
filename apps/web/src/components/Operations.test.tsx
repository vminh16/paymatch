import * as scrolling from '../lib/scroll'
import { useState } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { MandateView, BulkView } from './Operations'
import { CHALLENGE_API, VERIFY_API, decisionFetch } from '../test/api-fixtures'

const response = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))
export const mandate = { mandate_id: 'man_fixture', version: 2, mode: 'ask_first', limits: { per_invoice_vnd: 8000000, per_day_vnd: 20000000 }, auto_pay_vendor_ids: ['ven_fixture'], channel_rules: [{ invoice_type: 'goods', channel: 'bank_transfer' }], bulk_approvable: [{ reason_codes: ['PRICE_ABOVE_CONTRACT'], max_amount_vnd: 4000000 }, { reason_codes: ['NON_XML_SOURCE'], max_amount_vnd: 2000000 }], auto_pay_window: { start: '08:00', end: '17:00' }, signed: { at: '2026-11-28T08:00:00Z' }, created_at: '2026-11-28T08:00:00Z' }
const setup = (role: 'owner' | 'accountant' | 'store_manager' = 'owner', component = <MandateView />, override?: (url: string, init?: RequestInit) => Promise<Response> | undefined) => {
  saveSession({ session_jwt: 'jwt', momo_token: 'momo', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Owner', role, store_ids: [] } })
  const fallback = decisionFetch()
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    const custom = override?.(url, init)
    if (custom) return custom
    if (url === '/m/mandate') return response(mandate)
    if (url === '/m/platform-limits') return response({ auto_pay_per_invoice_vnd: 9000000, auto_pay_per_day_vnd: 22000000, updated_at: mandate.created_at })
    if (url.startsWith('/m/vendors?')) return response({ items: [{ vendor_id: 'ven_fixture', name: 'NCC thật', status: 'active' }], next_cursor: null })
    if (url === '/m/auto-pay-suspensions') return response([])
    if (url === '/m/me') return response({ tenant: { tenant_id: 'ten_fixture' } })
    if (url === '/m/step-up-previews') return response({ action_hash: 'server_hash' })
    if (url === '/m/mandates') return response({ ...mandate, ...JSON.parse(String(init?.body)), version: 3 })
    return fallback(url, init)
  })
  vi.stubGlobal('fetch', fetch)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const view = render(<QueryClientProvider client={client}>{component}</QueryClientProvider>)
  return { fetch, invalidate, client, ...view }
}
afterEach(() => { cleanup(); sessionStorage.clear(); vi.unstubAllGlobals() })
const otp = async () => {
  await screen.findByText(/Môi trường thử/)
  fireEvent.change(screen.getByLabelText('Mã OTP gửi tới số của chủ chuỗi'), { target: { value: '654321' } })
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
}
it('reads the real mandate and ceilings; preserves all unedited rules when signing', async () => {
  const { fetch } = setup()
  const input = await screen.findByLabelText('Mỗi hóa đơn (triệu)')
  expect(input).toHaveValue('8')
  expect(screen.getByText(/9.000.000đ mỗi hóa đơn/)).toBeInTheDocument()
  fireEvent.change(input, { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu phiên bản 3/ }))
  await otp()
  await screen.findByText(/Đã lưu phiên bản 3/)
  const body = JSON.parse(String(fetch.mock.calls.find(([u]) => u === '/m/mandates')?.[1]?.body))
  expect(body.channel_rules).toEqual(mandate.channel_rules)
  expect(body.bulk_approvable).toEqual(mandate.bulk_approvable)
  expect(body.auth_proof).toBe('proof_from_sim')
  expect(fetch.mock.calls.find(([u]) => u === '/m/step-up-previews')?.[1]?.body).toContain('sign_mandate')
})
it('allows an owner to sign the first version after mandate 404', async () => {
  setup('owner', <MandateView />, (url) => url === '/m/mandate' ? response({}, 404) : undefined)
  expect(await screen.findByText(/Chưa ký.*Chỉ đối soát/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Xác thực và lưu phiên bản 1/ })).toBeInTheDocument()
})
it('accountant reads without edit controls and store manager makes no mandate requests', async () => {
  setup('accountant')
  await screen.findByText('Hỏi trước khi chi')
  expect(screen.queryByRole('button', { name: /Xác thực/ })).toBeNull()
  expect(screen.queryByRole('spinbutton')).toBeNull()
  cleanup()
  const { fetch } = setup('store_manager')
  expect(fetch).not.toHaveBeenCalled()
})
it('bulk previews pending ids and uses the server hash; shows only confirmed per-invoice results', async () => {
  const { fetch, invalidate } = setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response({ groups: [{ key: 'v', label: 'Vendor', count: 2, total_vnd: 2000, bulk_approvable_count: 1, invoices: [{ invoice_id: 'inv_a', status: 'pending_approval', vendor_name: 'NCC thật' }, { invoice_id: 'inv_b', status: 'blocked' }] }] })
    if (url === '/m/approval-batches:preview') return response({ preview_id: 'preview', mandate_version: 2, action_hash: 'batch_hash', expires_at: '2099-01-01T00:00:00Z', eligible_total_vnd: 1000, items: [{ invoice_id: 'inv_a', intent_hash: 'hash', eligible: true, excluded_reason: null, amount_vnd: 1000 }] }, 201)
    if (url === '/m/approval-batches') return response({ batch_id: 'batch', preview_id: 'preview', mandate_version: 2, created_by: 'usr_fixture', created_at: mandate.created_at, items: [{ invoice_id: 'inv_a', intent_hash: 'hash', result: 'excluded', excluded_reason: 'GATE_DENIED', approval_id: null }] }, 201)
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  expect(await screen.findByText('Cổng thanh toán PayMatch chặn')).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('Không có khoản nào được duyệt.')
  expect(screen.queryByText('Đã duyệt', { exact: true })).toBeNull()
  expect(fetch.mock.calls.find(([u]) => u === '/m/approval-batches:preview')?.[1]?.body).toBe('{"invoice_ids":["inv_a"]}')
  expect(fetch.mock.calls.find(([u]) => u === CHALLENGE_API)?.[1]?.body).toContain('batch_hash')
  expect(fetch.mock.calls.filter(([u]) => u === VERIFY_API)).toHaveLength(1)
  await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['approval-queue'] }))
})
it('sidebar mandate is real and bulk entry is owner-only and follows queue eligibility', async () => {
  const { Sidebar } = await import('./Sidebar')
  const onPane = vi.fn()
  setup('owner', <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={onPane} />, (url) => url === '/m/approval-queue' ? response({ groups: [{ key: 'v', label: 'V', count: 1, total_vnd: 1, bulk_approvable_count: 1, invoices: [] }] }) : undefined)
  fireEvent.mouseEnter(screen.getByRole('button', { name: 'Hàng chờ duyệt' }))
  const entry = await screen.findByRole('button', { name: /Xem trước duyệt hàng loạt/ })
  await waitFor(() => expect(entry).toBeEnabled())
  fireEvent.click(entry)
  expect(onPane).toHaveBeenCalledWith({ kind: 'bulk' })
  fireEvent.mouseEnter(screen.getByRole('button', { name: 'Quy tắc chi tiền' }))
  expect(await screen.findByText('8.000.000đ')).toBeInTheDocument()
})
it('lifting a suspension signs an empty payload and refreshes the real suspension list', async () => {
  let lifted = false
  const { fetch } = setup('owner', <MandateView />, (url, init) => {
    if (url === '/m/auto-pay-suspensions') return response(lifted ? [] : [{ vendor_id: 'ven_fixture', reason_codes: ['PAYEE_CHANGE_REQUEST'], source_invoice_id: 'inv_fixture', suspended_at: mandate.created_at, lifted_at: null, lifted_by: null }])
    if (url === '/m/auto-pay-suspensions/ven_fixture:lift') { lifted = true; return response({ vendor_id: 'ven_fixture', lifted_at: mandate.created_at, lifted_by: 'usr_fixture' }) }
    if (url === '/m/step-up-previews') {
      expect(JSON.parse(String(init?.body))).toEqual({ action: 'lift_auto_pay_suspension', resource_id: 'ven_fixture', payload: {} })
      return response({ action_hash: 'lift_hash' })
    }
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Mở lại tự chi' }))
  await otp()
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Mở lại tự chi' })).toBeNull())
  expect(fetch.mock.calls.filter(([u]) => u.endsWith(':lift'))).toHaveLength(1)
})

it.each([403, 409, 422, 500, 'network'] as const)('mandate and panel explain %s without edit controls or fabricated data', async (status) => {
  const { Sidebar } = await import('./Sidebar')
  for (const role of ['owner', 'accountant'] as const) {
    for (const panel of [false, true]) {
      const fail = (url: string) => url === '/m/mandate' ? status === 'network' ? Promise.reject(new TypeError('offline')) : response({ code: 'INVALID_STATE', detail: 'Internal Server Error' }, status) : undefined
      setup(role, panel ? <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} /> : <MandateView />, fail)
      if (panel) fireEvent.mouseEnter(screen.getByRole('button', { name: 'Quy tắc chi tiền' }))
      expect(await screen.findByRole('alert')).toHaveTextContent(/quyền|thay đổi|chấp nhận|dữ liệu|kết nối/i)
      expect(screen.queryByRole('spinbutton')).toBeNull()
      expect(screen.queryByRole('button', { name: /Xác thực và lưu/ })).toBeNull()
      cleanup()
    }
  }
})
it.each(['owner', 'accountant', 'store_manager'] as const)('role %s has safe loading, empty queue and mandate access', async (role) => {
  const { Sidebar } = await import('./Sidebar')
  const { RightPane } = await import('./RightPane')
  let resolve!: (r: Response) => void
  const pending = new Promise<Response>((r) => { resolve = r })
  const { fetch } = setup(role, <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} />, (url) => url === '/m/approval-queue' ? pending : undefined)
  fireEvent.mouseEnter(screen.getByRole('button', { name: 'Hàng chờ duyệt' }))
  if (role !== 'store_manager') {
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải')
    resolve(new Response('{"groups":[]}'))
    await screen.findByText('Không còn hóa đơn nào chờ bạn.')
  } else expect(screen.queryByRole('button', { name: 'Quy tắc chi tiền' })).toBeNull()
  expect(screen.queryByRole('button', { name: /Xem trước duyệt hàng loạt/ })?.hasAttribute('disabled') ?? true).toBe(true)
  if (role !== 'owner') expect(fetch.mock.calls.some(([u]) => u === '/m/approval-batches:preview')).toBe(false)
  cleanup()
  if (role === 'store_manager') {
    const manager = setup(role, <RightPane pane={{ kind: 'mandate' }} userName="Manager" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} />)
    expect(screen.queryByRole('complementary')).toBeNull()
    expect(manager.fetch).not.toHaveBeenCalled()
  }
})
const bulkQueue = { groups: [{ key: 'v', label: 'V', count: 1, total_vnd: 1000, bulk_approvable_count: 1, invoices: [{ invoice_id: 'inv_a', status: 'pending_approval', vendor_name: 'NCC thật' }] }] }
const bulkPreview = { preview_id: 'preview', mandate_version: 2, action_hash: 'hash', expires_at: '2099-01-01T00:00:00Z', eligible_total_vnd: 1000, items: [{ invoice_id: 'inv_a', intent_hash: 'hash', eligible: true, excluded_reason: null, amount_vnd: 1000 }] }
it.each([404, 403, 409, 422, 500, 'network'] as const)('bulk explains %s and offers a fresh preview, with no claimed approval', async (status) => {
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return status === 'network' ? Promise.reject(new TypeError('offline')) : response({ code: 'INVALID_STATE', detail: 'Lỗi từ máy chủ' }, status)
  })
  await screen.findByRole('alert')
  expect(screen.getByRole('button', { name: /xem trước mới/ })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Xác thực và duyệt/ })).toBeNull()
  expect(screen.queryByText('Đã duyệt', { exact: true })).toBeNull()
})
it.each(['owner', 'accountant', 'store_manager'] as const)('bulk %s loading/empty and forbidden access make no preview writes', async (role) => {
  let finish!: (r: Response) => void
  const { fetch } = setup(role, <BulkView onPane={vi.fn()} />, (url) => url === '/m/approval-queue' ? new Promise((r) => { finish = r }) : undefined)
  if (role === 'owner') {
    expect(screen.getByRole('status')).toHaveTextContent('Đang tải')
    finish(new Response('{"groups":[]}'))
    await screen.findByText('Không có hóa đơn chờ duyệt hàng loạt.')
  } else expect(fetch).not.toHaveBeenCalled()
  expect(fetch.mock.calls.some(([u]) => u === '/m/approval-batches:preview')).toBe(false)
})
it.each([
  [409, 'INVALID_STATE', 'MANDATE_CHANGED'], [409, 'INVALID_STATE', 'PREVIEW_CONSUMED'],
  [409, 'INVALID_STATE', 'PREVIEW_EXPIRED'], [422, 'GATE_DENIED', 'GATE_DENIED'], [503, 'UPSTREAM_UNAVAILABLE', ''],
] as const)('batch failure %s/%s/%s never claims approval and offers recovery', async (status, code, detail) => {
  let attempts = 0
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') { attempts++; return response(bulkPreview) }
    if (url === '/m/invoices/inv_a') return response({ ...bulkQueue.groups[0].invoices[0], status: 'pending_approval' })
    if (url === '/m/approval-batches') return response({ code, detail: detail || 'Gate tạm ngưng', errors: [{ field: 'mandate', code: detail }] }, status)
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  await screen.findByRole('alert')
  expect(screen.queryByText('Đã duyệt', { exact: true })).toBeNull()
  if (status >= 500) {
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra kết quả' }))
    await screen.findByText(/Đã tải lại hàng chờ/)
  }
  fireEvent.click(screen.getByRole('button', { name: /xem trước mới/ }))
  await screen.findByRole('button', { name: /Xác thực và duyệt/ })
  await waitFor(() => expect(attempts).toBeGreaterThan(1))
})
it('explains every exclusion code, including unknown amounts, without an empty eligible card', async () => {
  const codes = ['INTENT_HASH_MISMATCH', 'NOT_BULK_APPROVABLE', 'INVALID_STATE', 'VERIFICATION_REQUIRED', 'GATE_DENIED']
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response({ ...bulkPreview, eligible_total_vnd: 0, items: codes.map((code, i) => ({ invoice_id: `inv_${i}`, intent_hash: null, eligible: false, excluded_reason: code, amount_vnd: null })) })
  })
  await screen.findByText('Không có khoản nào đủ điều kiện.')
  for (const text of ['Hóa đơn vừa thay đổi', 'Không đủ điều kiện duyệt hàng loạt theo quy tắc hiện tại', 'Hóa đơn không còn ở trạng thái được duyệt', 'Cần gọi xác minh trước', 'Cổng thanh toán PayMatch chặn']) expect(screen.getByText(text)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Xác thực và duyệt/ })).toBeNull()
})
it('limits previews to 200 pending invoices and tells the owner about truncation', async () => {
  const { fetch } = setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: Array.from({ length: 201 }, (_, n) => ({ invoice_id: `inv_${n}`, status: 'pending_approval' })) }] })
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
  })
  await screen.findByText(/Chỉ xem trước 200 hóa đơn/)
  expect(JSON.parse(String(fetch.mock.calls.find(([u]) => u === '/m/approval-batches:preview')?.[1]?.body)).invoice_ids).toHaveLength(200)
})
it('slow double click on OTP confirmation sends only one batch', async () => {
  let finish!: (r: Response) => void
  const { fetch } = setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
    if (url === '/m/approval-batches') return new Promise((r) => { finish = r })
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  const confirm = screen.getByRole('button', { name: 'Xác nhận' })
  fireEvent.click(confirm)
  await waitFor(() => expect(fetch.mock.calls.filter(([u]) => u === '/m/approval-batches')).toHaveLength(1))
  expect(confirm).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Lấy bản xem trước mới' })).toBeDisabled()
  finish(new Response(JSON.stringify({ batch_id: 'batch', preview_id: 'preview', mandate_version: 2, created_by: 'usr_fixture', created_at: mandate.created_at, items: [{ invoice_id: 'inv_a', intent_hash: 'hash', result: 'approved', excluded_reason: null, approval_id: 'apr' }] }), { status: 201 }))
  await screen.findByText('Đã duyệt', { exact: true })
})

it.each(['owner', 'accountant', 'store_manager'] as const)('proposed bulk action is gated by the real queue for %s', async (role) => {
  const { ChatView } = await import('./ChatView')
  const action = { kind: 'preview_bulk_approval' as const, target_ids: [], label: 'Xem trước lô đề xuất' }
  const onAction = vi.fn()
  const { fetch } = setup(role, <ChatView conversation={{ conversation_id: 'con', user_id: 'usr_fixture', title: 'Chat', context: null, status: 'open', created_at: '', updated_at: '', messages: [{ message_id: 'msg', conversation_id: 'con', role: 'assistant', text: 'Các khoản chờ duyệt', status: 'completed', citations: [], unverified_values: [], tables: [], proposed_actions: [action], job_id: null, created_at: '' }] }} bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={onAction} onUpload={vi.fn()} onOpenInvoice={vi.fn()} />, (url) => url === '/m/approval-queue' ? response(bulkQueue) : undefined)
  if (role === 'owner') {
    fireEvent.click(await screen.findByRole('button', { name: action.label }))
    expect(onAction).toHaveBeenCalledWith(action)
  } else {
    expect(screen.queryByRole('button', { name: action.label })).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url === '/m/approval-queue')).toBe(false)
  }
})
it.each(['owner', 'accountant'] as const)('mandate %s explains empty vendors and unsigned 404 without empty cards', async (role) => {
  setup(role, <MandateView />, (url, init) => url === '/m/mandate' ? response({}, 404) : url.startsWith('/m/vendors?') ? response({ items: [], next_cursor: null }) : url === '/m/mandates' ? response({ ...mandate, ...JSON.parse(String(init?.body)), version: 1 }, 201) : undefined)
  await screen.findByText('Chưa ký · Chỉ đối soát')
  if (role === 'owner') {
    expect(screen.getByText('Chưa có nhà cung cấp.')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Tự chi từ (giờ VN)'), { target: { value: '08:00' } })
    fireEvent.change(screen.getByLabelText('đến'), { target: { value: '17:00' } })
    fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu phiên bản 1/ }))
    await otp()
    await screen.findByText(/Đã lưu phiên bản 1/)
  } else expect(screen.queryByRole('button', { name: /Xác thực/ })).toBeNull()
})
it.each(['mandate', 'lift'] as const)('slow double clicks on %s preview and OTP cannot write twice', async (action) => {
  let release!: (r: Response) => void
  const { fetch } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/step-up-previews') return new Promise((r) => { release = r })
    if (url === '/m/auto-pay-suspensions') return response(action === 'lift' ? [{ vendor_id: 'ven_fixture', reason_codes: ['PAYEE_CHANGE_REQUEST'], source_invoice_id: 'inv_fixture', suspended_at: mandate.created_at, lifted_at: null, lifted_by: null }] : [])
    if (url.endsWith(':lift')) return response({ vendor_id: 'ven_fixture', lifted_at: mandate.created_at, lifted_by: 'usr_fixture' })
  })
  const input = await screen.findByLabelText('Mỗi hóa đơn (triệu)')
  fireEvent.change(input, { target: { value: '7' } })
  const begin = screen.getByRole('button', { name: action === 'lift' ? 'Mở lại tự chi' : /Xác thực và lưu/ })
  fireEvent.click(begin); fireEvent.click(begin)
  expect(begin).toBeDisabled()
  expect(fetch.mock.calls.filter(([u]) => u === '/m/step-up-previews')).toHaveLength(1)
  release(new Response('{"action_hash":"hash"}'))
  await otp()
  fireEvent.click(screen.getByRole('button', { name: 'Xác nhận' }))
  await waitFor(() => expect(fetch.mock.calls.filter(([u]) => action === 'lift' ? u.endsWith(':lift') : u === '/m/mandates')).toHaveLength(1))
})

it.each([
  ['Mỗi hóa đơn (triệu)', 'per_invoice_vnd'],
  ['Mỗi ngày (triệu)', 'per_day_vnd'],
  ['Quy tắc duyệt hàng loạt đầu tiên (triệu)', 'bulk'],
])('T9c-1 validates decimal limits and shows exact VND including zero: %s', async (label, field) => {
  const { fetch } = setup()
  const input = await screen.findByLabelText(label)
  if (field === 'per_day_vnd') fireEvent.change(screen.getByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '0' } })
  const limit = within(input.closest('label')!)
  for (const value of ['', 'abc', '-1', '1,2.3']) {
    fireEvent.change(input, { target: { value } })
    expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeDisabled()
    expect(screen.getByRole('alert')).toHaveTextContent('Nhập hạn mức hợp lệ')
  }
  fireEvent.change(input, { target: { value: '0' } })
  expect(limit.getByText('Sẽ ký: 0đ')).toBeVisible()
  for (const value of ['1.5', '1,5']) {
    fireEvent.change(input, { target: { value } })
    expect(limit.getByText('Sẽ ký: 1.500.000đ')).toBeVisible()
  }
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await otp()
  await screen.findByText(/Đã lưu phiên bản 3/)
  const signed = JSON.parse(String(fetch.mock.calls.find(([u]) => u === '/m/mandates')?.[1]?.body))
  expect(field === 'bulk' ? signed.bulk_approvable[0].max_amount_vnd : signed.limits[field]).toBe(1500000)
})

const suspension = { vendor_id: 'ven_fixture', reason_codes: ['PAYEE_CHANGE_REQUEST'], source_invoice_id: 'inv_fixture', suspended_at: '2026-11-28T23:30:00Z', lifted_at: null, lifted_by: null }
it.each([true, false])('T9c-2 action-local lift and save feedback (success=%s)', async (success) => {
  setup('owner', <MandateView />, (url) => {
    if (url === '/m/auto-pay-suspensions') return response([suspension])
    if (url.endsWith(':lift')) return success ? response({ ...suspension, lifted_at: mandate.created_at }) : response({ code: 'STEP_UP_INVALID', detail: 'bad proof' }, 403)
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Mở lại tự chi' }))
  await otp()
  const feedback = await screen.findByText(success ? /Đã mở lại tự chi cho NCC thật/ : /Xác thực chưa được chấp nhận/)
  expect(feedback.closest('section')).toHaveTextContent('Tự động hạ quyền')
  if (success) {
    fireEvent.change(screen.getByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
    fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
    await otp()
    const saved = await screen.findByText(/Đã lưu phiên bản 3/)
    expect(saved.parentElement).toContainElement(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  }
})
it.each([
  ['STEP_UP_INVALID', [], 'Xác thực chưa được chấp nhận', 403],
  ['FORBIDDEN', [], 'Bạn không có quyền', 403],
  ['INVALID_STATE', [{ field: 'mandate', code: 'MANDATE_CHANGED' }], 'Quy tắc chi tiền đã thay đổi', 409],
  ['INVALID_STATE', [], 'Bản xem trước đã hết hạn', 409],
] as const)('T9c-4 distinguishes %s and its recovery', async (code, errors, message, status) => {
  setup('accountant', <MandateView />, (url) => url === '/m/mandate' ? response({ code, errors, detail: 'Internal Server Error' }, status) : undefined)
  expect(await screen.findByRole('alert')).toHaveTextContent(message)
  if (code !== 'FORBIDDEN') expect(screen.getByRole('alert')).not.toHaveTextContent('quyền')
})
it.each(['read', 'preview', 'otp'] as const)('T9c-5 translates raw failures in %s context', async (context) => {
  setup('owner', <MandateView />, (url) => {
    if (context === 'read' && url === '/m/mandate') return response({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Internal Server Error' }, 503)
    if (context === 'preview' && url === '/m/step-up-previews') return Promise.reject(new TypeError('Failed to fetch'))
    if (context === 'otp' && url === VERIFY_API) return response({ code: 'STEP_UP_INVALID', detail: 'Invalid OTP' }, 403)
  })
  if (context !== 'read') {
    fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
    fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
    if (context === 'otp') await otp()
  }
  const alert = await screen.findByRole('alert')
  expect(alert).not.toHaveTextContent(/Failed to fetch|Internal Server Error|Invalid OTP/)
  if (context === 'read') {
    expect(alert).not.toHaveTextContent(/duyệt khoản nào|chưa rõ kết quả/i)
    expect(screen.getByRole('button', { name: 'Tải lại dữ liệu' })).toBeVisible()
    expect(screen.queryByRole('button', { name: /xem trước/ })).toBeNull()
  }
  if (context === 'otp') expect(alert).toHaveTextContent('Xác thực chưa được chấp nhận')
})
it('T9c-6 bulk rows identify registry vendor, invoice, store and reason', async () => {
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: [
      { ...bulkQueue.groups[0].invoices[0], vendor_id: 'ven_fixture', vendor_name: null, symbol: 'C26', number: '123', store_id: 'sto_real', reason_codes: ['OVER_LIMIT'] },
      { invoice_id: 'inv_unknown', vendor_id: null, vendor_name: null, symbol: 'C26', number: '124', store_id: null, reason_codes: ['NON_XML_SOURCE'], status: 'pending_approval' },
    ] }] })
    if (url === '/m/stores') return response([{ store_id: 'sto_real', name: 'Quán thật' }])
    if (url === '/m/approval-batches:preview') return response({ ...bulkPreview, items: [...bulkPreview.items, { ...bulkPreview.items[0], invoice_id: 'inv_unknown' }] })
  })
  const row = await screen.findByRole('button', { name: /NCC thật.*C26.*123.*Quán thật.*Vượt hạn mức tự chi/ })
  expect(row).toBeVisible()
  expect(screen.getByRole('button', { name: /Người bán chưa có trong danh bạ.*C26.*124.*Hóa đơn ảnh/ })).toBeVisible()
})
it('T9c-7 exclusion wording does not promise individual approval', async () => {
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response({ ...bulkPreview, items: [{ ...bulkPreview.items[0], eligible: false, excluded_reason: 'NOT_BULK_APPROVABLE' }] })
  })
  expect(await screen.findByText('Không đủ điều kiện duyệt hàng loạt theo quy tắc hiện tại')).toBeVisible()
  expect(screen.queryByText(/phải duyệt từng khoản/)).toBeNull()
})
it.each(['virtual_card', 'bank_transfer'] as const)('T9c-8 shows the actual signed software channel %s read-only', async (channel) => {
  setup('owner', <MandateView />, (url) => url === '/m/mandate' ? response({ ...mandate, channel_rules: [{ invoice_type: 'software', channel }] }) : undefined)
  expect(await screen.findByText(channel === 'virtual_card' ? 'Phần mềm · Thẻ ảo' : 'Phần mềm · Chuyển khoản')).toBeVisible()
  expect(screen.queryByText('Phần mềm chỉ thanh toán bằng thẻ ảo.') !== null).toBe(channel === 'virtual_card')
  expect(screen.queryByRole('combobox')).toBeNull()
})

function BulkToggle() {
  const [open, setOpen] = useState(true)
  return <><button onClick={() => setOpen(!open)}>Toggle bulk</button>{open && <BulkView onPane={vi.fn()} />}</>
}
it.each([true, false])('T9c-9 bulk pending and last outcome survive closing (success=%s)', async (success) => {
  let finish!: (r: Response) => void
  const { fetch } = setup('owner', <BulkToggle />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
    if (url === '/m/approval-batches') return new Promise((r) => { finish = r })
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  fireEvent.click(screen.getByText('Toggle bulk'))
  fireEvent.click(screen.getByText('Toggle bulk'))
  expect(await screen.findByText('Đang gửi duyệt. Vui lòng chờ kết quả từ máy chủ.')).toBeVisible()
  expect(screen.queryByRole('button', { name: /Xác thực và duyệt/ })).toBeNull()
  fireEvent.click(screen.getByText('Toggle bulk'))
  finish(new Response(JSON.stringify(success ? { items: [{ invoice_id: 'inv_a', result: 'approved' }] } : { code: 'STEP_UP_INVALID', detail: 'Invalid proof' }), { status: success ? 201 : 403 }))
  await waitFor(() => expect(fetch.mock.calls.filter(([u]) => u === '/m/approval-batches')).toHaveLength(1))
  fireEvent.click(screen.getByText('Toggle bulk'))
  await screen.findByText(success ? 'Đã duyệt' : /Xác thực chưa được chấp nhận/)
  expect(screen.queryByRole('button', { name: /Xác thực và duyệt/ })).toBeNull()
})
it('T9c-10 sidebar queue resolves the invoice store', async () => {
  const { Sidebar } = await import('./Sidebar')
  setup('owner', <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} />, (url) => {
    if (url === '/m/stores') return response([{ store_id: 'sto_real', name: 'Quán thật' }])
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: [{ ...bulkQueue.groups[0].invoices[0], store_id: 'sto_real', total_vnd: 1000, symbol: 'C26', number: '1', severity: 'yellow', reason_codes: ['OVER_LIMIT'] }] }] })
  })
  fireEvent.mouseEnter(screen.getByRole('button', { name: 'Hàng chờ duyệt' }))
  await screen.findByText(/Quán thật/)
  await waitFor(() => expect(screen.getByText(/Quán thật/)).toBeVisible())
  expect(screen.queryByText(/Chưa gắn quán/)).toBeNull()
})
it('T9c-11 store manager summary hides inaccessible mandate link', async () => {
  const core = await import('../sandbox/core')
  const previous = core.getState()
  core.setState({ ...previous, suspensions: [suspension] })
  const { RightPane } = await import('./RightPane')
  try {
    setup('store_manager', <RightPane pane={{ kind: 'summary' }} userName="Manager" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} />)
    expect(screen.queryByRole('complementary', { name: 'Tóm tắt trong ngày' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Xem trong quy tắc chi tiền' })).toBeNull()
  } finally { cleanup(); core.setState(previous) }
})

it('T9c-3 saved confirmation clears for edits and announces newer rules', async () => {
  let version = 2
  const { client } = setup('owner', <MandateView />, (url, init) => {
    if (url === '/m/mandate') return response({ ...mandate, version })
    if (url === '/m/mandates') { version = 3; return response({ ...mandate, ...JSON.parse(String(init?.body)), version }) }
  })
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await otp()
  await screen.findByText(/Đã lưu phiên bản 3/)
  fireEvent.change(screen.getByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '6' } })
  expect(screen.queryByText(/Đã lưu phiên bản/)).toBeNull()
  version = 4
  await act(() => client.invalidateQueries({ queryKey: ['mandate'] }))
  expect(screen.queryByText(/Đã lưu phiên bản/)).toBeNull()
  expect(await screen.findByText(/Quy tắc chi tiền đã có phiên bản mới/)).toBeVisible()
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('6')
})
it('T9c-A1 preserves a draft through a failed refetch and recovery', async () => {
  let fail = false
  const { client } = setup('owner', <MandateView />, (url) => url === '/m/mandate' && fail ? Promise.reject(new TypeError('Failed to fetch')) : undefined)
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '6,5' } })
  fail = true
  await act(() => client.invalidateQueries({ queryKey: ['mandate'] }))
  await screen.findByRole('alert')
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('6,5')
  expect(screen.getByText(/Bản nháp được giữ lại/)).toBeVisible()
  expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeDisabled()
  fail = false
  fireEvent.click(screen.getByRole('button', { name: 'Tải lại dữ liệu' }))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('6,5')
})
it.each([false, true])('T9c-A2 version changes during OTP keep the draft and prevent stale signing (verifying=%s)', async (verifying) => {
  let version = 2
  let finishVerify!: (r: Response) => void
  const { client, fetch } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/mandate') return response({ ...mandate, version })
    if (verifying && url === VERIFY_API) return new Promise((r) => { finishVerify = r })
  })
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '6,5' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await screen.findByLabelText('Mã OTP gửi tới số của chủ chuỗi')
  if (verifying) await otp()
  version = 4
  await act(() => client.invalidateQueries({ queryKey: ['mandate'] }))
  await screen.findByText(/Quy tắc chi tiền đã có phiên bản mới/)
  if (verifying) finishVerify(new Response('{"auth_proof":"proof_from_sim"}'))
  else await otp()
  await waitFor(() => expect(screen.queryByLabelText('Mã OTP gửi tới số của chủ chuỗi')).toBeNull())
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('6,5')
  expect(fetch.mock.calls.filter(([u]) => u === '/m/mandates')).toHaveLength(0)
  fireEvent.click(screen.getByRole('button', { name: 'Bỏ bản nháp và dùng phiên bản 4' }))
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('8')
  expect(screen.getByRole('button', { name: /Xác thực và lưu phiên bản 5/ })).toBeDisabled()
})
it.each(['mandate', 'lift'] as const)('T9c-A3 refetches after unknown network signing outcome for %s', async (action) => {
  let mandateReads = 0
  let suspensionReads = 0
  const { fetch } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/mandate') { mandateReads++; return response(mandate) }
    if (url === '/m/auto-pay-suspensions') { suspensionReads++; return response([suspension]) }
    if (url === '/m/mandates' || url.endsWith(':lift')) return Promise.reject(new TypeError('Failed to fetch'))
  })
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '6,5' } })
  fireEvent.click(screen.getByRole('button', { name: action === 'lift' ? 'Mở lại tự chi' : /Xác thực và lưu/ }))
  await otp()
  expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ kết quả')
  await waitFor(() => { expect(mandateReads).toBeGreaterThan(1); expect(suspensionReads).toBeGreaterThan(1) })
  expect(screen.getByLabelText('Mỗi hóa đơn (triệu)')).toHaveValue('6,5')
  expect(fetch.mock.calls.filter(([u]) => u === '/m/mandates' || u.endsWith(':lift'))).toHaveLength(1)
})
it.each(['mandate', 'lift', 'bulk'] as const)('T9c-A4 cancelling %s step-up returns focus to its opener', async (action) => {
  setup('owner', action === 'bulk' ? <BulkView onPane={vi.fn()} /> : <MandateView />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
    if (url === '/m/auto-pay-suspensions') return response([suspension])
  })
  if (action === 'mandate') fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  const name = action === 'bulk' ? /Xác thực và duyệt/ : action === 'lift' ? 'Mở lại tự chi' : /Xác thực và lưu/
  const opener = await screen.findByRole('button', { name })
  opener.focus()
  fireEvent.click(opener)
  await screen.findByLabelText('Mã OTP gửi tới số của chủ chuỗi')
  fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }))
  await waitFor(() => expect(screen.getByRole('button', { name })).toHaveFocus())
})
it('T9c-A5 remove then reselect a vendor is not a rule change', async () => {
  setup('owner', <MandateView />, (url) => {
    if (url === '/m/mandate') return response({ ...mandate, auto_pay_vendor_ids: ['ven_fixture', 'ven_other'] })
    if (url.startsWith('/m/vendors?')) return response({ items: [{ vendor_id: 'ven_fixture', name: 'NCC thật' }, { vendor_id: 'ven_other', name: 'NCC khác' }], next_cursor: null })
  })
  const box = await screen.findByRole('checkbox', { name: 'NCC thật' })
  fireEvent.click(box)
  expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeEnabled()
  fireEvent.click(box)
  expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeDisabled()
})
it('T9c-A6 suspension time uses the backend timestamp in Vietnam time', async () => {
  setup('owner', <MandateView />, (url) => url === '/m/auto-pay-suspensions' ? response([suspension]) : undefined)
  expect(await screen.findByText(/từ 06:30:00 29\/11\/2026 \(giờ VN\)/)).toBeVisible()
  expect(screen.queryByText(/Hôm qua/)).toBeNull()
})
it.each([true, false])('T9c-A7 server decides preview expiry despite device clock (accept=%s)', async (accept) => {
  const { fetch } = setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response({ ...bulkPreview, expires_at: '2020-01-01T00:00:00Z' })
    if (url === '/m/approval-batches') return accept ? response({ items: [{ invoice_id: 'inv_a', result: 'approved' }] }, 201) : response({ code: 'INVALID_STATE', errors: [{ field: 'preview_id', code: 'PREVIEW_EXPIRED' }] }, 409)
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  await screen.findByText(accept ? 'Đã duyệt' : /Bản xem trước đã hết hạn/)
  expect(fetch.mock.calls.filter(([u]) => u === '/m/approval-batches')).toHaveLength(1)
  if (!accept) expect(screen.getByRole('button', { name: 'Lấy bản xem trước mới' })).toBeVisible()
})

it('T9c-10 does not claim a known store is unassigned while names load', async () => {
  const { Sidebar } = await import('./Sidebar')
  let finishStores!: (r: Response) => void
  setup('owner', <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={vi.fn()} />, (url) => {
    if (url === '/m/stores') return new Promise((r) => { finishStores = r })
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: [{ ...bulkQueue.groups[0].invoices[0], store_id: 'sto_real', total_vnd: 1000, severity: 'yellow', reason_codes: ['OVER_LIMIT'] }] }] })
  })
  fireEvent.mouseEnter(screen.getByRole('button', { name: 'Hàng chờ duyệt' }))
  await screen.findByText(/NCC thật/)
  expect(screen.queryByText(/Chưa gắn quán/)).toBeNull()
  finishStores(new Response('[{"store_id":"sto_real","name":"Quán thật"}]'))
  await screen.findByText(/Quán thật/)
  await waitFor(() => expect(screen.getByText(/Quán thật/)).toBeVisible())
})

it('T9d-1 a new suspension restores the lift action after a confirmed lift', async () => {
  let current = suspension
  const { client } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/auto-pay-suspensions') return response([current])
    if (url.endsWith(':lift')) return response({ ...current, lifted_at: mandate.created_at })
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Mở lại tự chi' }))
  await otp()
  await screen.findByText(/Đã mở lại tự chi cho/)
  current = { ...suspension, suspended_at: '2026-11-29T08:00:00Z' }
  await act(() => client.invalidateQueries({ queryKey: ['auto-pay-suspensions'] }))
  await waitFor(() => expect(screen.queryByText(/Đã mở lại tự chi cho/)).toBeNull())
  expect(screen.getByRole('button', { name: 'Mở lại tự chi' })).toBeEnabled()
})

it.each(['mandate', 'lift', 'bulk', 'invoice', 'vendor'] as const)('T9d-2 expired challenge asks for a new code in %s', async (action) => {
  const { DecisionArea } = await import('./Decision')
  const { ACCOUNT_CHANGE_INVOICE_ID, accountChangeFetch } = await import('../test/api-fixtures')
  const core = await import('../sandbox/core')
  const previous = core.getState()
  if (action === 'invoice') core.setState({ ...previous, invoices: previous.invoices.filter((i) => i.invoice_id !== 'inv_cups_0412') })
  const vendorFetch = accountChangeFetch({ callback: 'confirmed' })
  setup('owner', action === 'bulk' ? <BulkView onPane={vi.fn()} /> : action === 'invoice' || action === 'vendor' ? <DecisionArea invoiceId={action === 'vendor' ? ACCOUNT_CHANGE_INVOICE_ID : 'inv_cups_0412'} /> : <MandateView />, (url, init) => {
    if (url === VERIFY_API) return response({ code: 'TOKEN_EXPIRED' }, 401)
    if (action === 'vendor') return vendorFetch(url, init)
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
    if (url === '/m/auto-pay-suspensions') return response([suspension])
  })
  if (action === 'mandate') fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  if (action === 'invoice') {
    const approve = await screen.findByRole('button', { name: /^Duyệt/ })
    await waitFor(() => expect(approve).toBeEnabled())
    fireEvent.click(approve)
  }
  const name = action === 'bulk' || action === 'invoice' ? /Xác thực và duyệt/ : action === 'vendor' ? 'Xác thực đổi tài khoản' : action === 'lift' ? 'Mở lại tự chi' : /Xác thực và lưu/
  fireEvent.click(await screen.findByRole('button', { name }))
  await otp()
  expect(await screen.findByRole('alert')).toHaveTextContent('xin mã mới')
  expect(screen.getByRole('alert')).not.toHaveTextContent('đăng nhập')
  cleanup()
  core.setState(previous)
})
it.each([
  ['TOKEN_EXPIRED', 401, 'Phiên đăng nhập đã hết hạn'],
  ['UNAUTHENTICATED', 401, 'Phiên đăng nhập đã hết hạn'],
  ['ROLE_NOT_ALLOWED', 403, 'Bạn không có quyền'],
] as const)('T9d-2 merchant code %s has its own recovery', async (code, status, message) => {
  setup('owner', <MandateView />, (url) => url === '/m/mandate' ? response({ code }, status) : undefined)
  expect(await screen.findByRole('alert')).toHaveTextContent(message)
})

it('T9d-3 signing preview errors stay beside the save action and scroll into view', async () => {
  const scroll = vi.spyOn(scrolling, 'scrollWithin')
  setup('owner', <MandateView />, (url) => url === '/m/step-up-previews' ? response({ code: 'ROLE_NOT_ALLOWED' }, 403) : undefined)
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  const save = screen.getByRole('button', { name: /Xác thực và lưu/ })
  fireEvent.click(save)
  const feedback = await screen.findByRole('alert')
  expect(save.parentElement).toContainElement(feedback)
  expect(scroll).toHaveBeenCalledWith(feedback)
  scroll.mockRestore()
})
it('T9d-3 a late suspension retains confirmed lift feedback beside its action and scrolls', async () => {
  const scroll = vi.spyOn(scrolling, 'scrollWithin')
  let rows: typeof suspension[] = []
  const { client } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/auto-pay-suspensions') return response(rows)
    if (url.endsWith(':lift')) { rows = []; return response({ ...suspension, lifted_at: mandate.created_at }) }
  })
  await screen.findByLabelText('Mỗi hóa đơn (triệu)')
  rows = [suspension]
  await act(() => client.invalidateQueries({ queryKey: ['auto-pay-suspensions'] }))
  fireEvent.click(await screen.findByRole('button', { name: 'Mở lại tự chi' }))
  await otp()
  await screen.findByText(/Đã mở lại tự chi cho/)
  await act(() => client.invalidateQueries({ queryKey: ['auto-pay-suspensions'] }))
  const feedback = await screen.findByText(/Đã mở lại tự chi cho/)
  expect(feedback.closest('li')).toHaveTextContent('NCC thật')
  expect(scroll).toHaveBeenCalledWith(feedback)
  scroll.mockRestore()
})

it.each(['loading', 'failed'] as const)('T9d-a queue store truthfully reports invoice metadata %s', async (state) => {
  const { RightPane } = await import('./RightPane')
  setup('owner', <RightPane pane={{ kind: 'queue' }} userName="Owner" onClose={vi.fn()} onPane={vi.fn()} onChat={vi.fn()} />, (url) => {
    if (url.split('?')[0] === '/m/invoices') return state === 'loading' ? new Promise<Response>(() => {}) : response({ code: 'UPSTREAM_UNAVAILABLE' }, 503)
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: [{ ...bulkQueue.groups[0].invoices[0], severity: 'yellow', total_vnd: 1000, vendor_name: 'NCC thật', store_id: 'sto_real', reason_codes: ['OVER_LIMIT'] }] }] })
  })
  await screen.findByRole('button', { name: /NCC thật/ })
  expect(screen.queryByText(/Chưa gắn quán/)).toBeNull()
  const store = await screen.findByText(state === 'loading' ? /Chưa tải xong quán/ : /Không tải được quán/)
  await waitFor(() => expect(store).toBeVisible())
})

it('T9d-b unsigned draft shows the backend version when first signed elsewhere', async () => {
  let signed = false
  const { client } = setup('owner', <MandateView />, (url) => url === '/m/mandate' ? signed ? response({ ...mandate, version: 1 }) : response({}, 404) : undefined)
  await screen.findByText(/Chưa ký.*Chỉ đối soát/)
  signed = true
  await act(() => client.invalidateQueries({ queryKey: ['mandate'] }))
  expect(await screen.findByRole('heading', { name: 'Phiên bản 1 · ký 28/11' })).toBeVisible()
  expect(screen.queryByText(/NaN|Phiên bản 0/)).toBeNull()
})

it.each(['initial', 'refetch'] as const)('T9d-c read errors never imply an unknown write outcome (%s)', async (stage) => {
  let fail = stage === 'initial'
  const { client } = setup('owner', <MandateView />, (url) => url === '/m/mandate' && fail ? Promise.reject(new TypeError('Failed to fetch')) : undefined)
  if (stage === 'refetch') {
    await screen.findByLabelText('Mỗi hóa đơn (triệu)')
    fail = true
    await act(() => client.invalidateQueries({ queryKey: ['mandate'] }))
  }
  const alert = await screen.findByRole('alert')
  expect(alert).not.toHaveTextContent(/Chưa rõ kết quả|kết quả thao tác/i)
  expect(alert).toHaveTextContent('Không tải được dữ liệu')
})
it('T9d-c batch 500 requires checking the outcome before a new preview', async () => {
  let queueReads = 0
  const { fetch } = setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') { queueReads++; return response(bulkQueue) }
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
    if (url === '/m/invoices/inv_a') return response({ ...bulkQueue.groups[0].invoices[0], status: 'approved', number: '123' })
    if (url === '/m/approval-batches') return response({ code: 'INTERNAL_ERROR' }, 500)
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  expect(await screen.findByRole('alert')).toHaveTextContent('Chưa rõ kết quả')
  expect(screen.queryByRole('button', { name: 'Lấy bản xem trước mới' })).toBeNull()
  const before = queueReads
  fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra kết quả' }))
  expect(await screen.findByText(/Đã tải lại hàng chờ/)).toBeVisible()
  expect(screen.getByRole('button', { name: /123.*Đã duyệt/ })).toBeVisible()
  expect(queueReads).toBeGreaterThan(before)
  expect(screen.getByRole('button', { name: 'Lấy bản xem trước mới' })).toBeEnabled()
  expect(fetch.mock.calls.filter(([url]) => url === '/m/approval-batches')).toHaveLength(1)
})

it('T9d-d reopened bulk results show backend time and allow a fresh preview', async () => {
  let previews = 0
  setup('owner', <BulkToggle />, (url) => {
    if (url === '/m/approval-queue') return response(bulkQueue)
    if (url === '/m/approval-batches:preview') { previews++; return response(bulkPreview) }
    if (url === '/m/approval-batches') return response({ created_at: '2026-11-28T23:30:00Z', items: [{ invoice_id: 'inv_a', result: 'approved' }] }, 201)
  })
  fireEvent.click(await screen.findByRole('button', { name: /Xác thực và duyệt/ }))
  await otp()
  await screen.findByText('Đã duyệt')
  fireEvent.click(screen.getByText('Toggle bulk'))
  fireEvent.click(screen.getByText('Toggle bulk'))
  expect(await screen.findByText('Kết quả lúc 06:30:00 29/11/2026 (giờ VN)')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Lấy bản xem trước mới' }))
  expect(await screen.findByRole('button', { name: /Xác thực và duyệt/ })).toBeEnabled()
  expect(previews).toBe(2)
})

it.each([['OK', 'Không có vấn đề'], ['PRICE_ABOVE_CONTRACT', 'Giá cao hơn hợp đồng']] as const)('T9d-e bulk reasons display plain language for %s', async (code, label) => {
  setup('owner', <BulkView onPane={vi.fn()} />, (url) => {
    if (url === '/m/approval-queue') return response({ groups: [{ ...bulkQueue.groups[0], invoices: [{ ...bulkQueue.groups[0].invoices[0], reason_codes: [code] }] }] })
    if (url === '/m/approval-batches:preview') return response(bulkPreview)
  })
  await screen.findByRole('button', { name: /Xác thực và duyệt/ })
  expect(screen.getByText(label)).toBeVisible()
  expect(screen.queryByText(new RegExp(`\\(${code}\\)`))).toBeNull()
})

it('T9d-f bulk rule uses the contract safe-integer ceiling and shows exact VND', async () => {
  setup()
  const input = await screen.findByLabelText('Quy tắc duyệt hàng loạt đầu tiên (triệu)')
  const label = within(input.closest('label')!)
  for (const [value, formatted] of [['9000000000', '9.000.000.000.000.000đ'], ['9007199254.740991', '9.007.199.254.740.991đ']]) {
    fireEvent.change(input, { target: { value } })
    expect(label.getByText(`Sẽ ký: ${formatted}`)).toBeVisible()
    expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeEnabled()
  }
  fireEvent.change(input, { target: { value: '9007199254.740992' } })
  expect(screen.getByRole('button', { name: /Xác thực và lưu/ })).toBeDisabled()
  expect(screen.getByRole('alert')).toHaveTextContent('9.007.199.254.740.991đ')
  expect(label.queryByText(/Sẽ ký/)).toBeNull()
})

it('T9d-scan saved feedback stays cleared after editing and restoring the saved values', async () => {
  setup()
  const input = await screen.findByLabelText('Mỗi hóa đơn (triệu)')
  fireEvent.change(input, { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await otp()
  await screen.findByText(/Đã lưu phiên bản 3/)
  fireEvent.change(input, { target: { value: '6' } })
  fireEvent.change(input, { target: { value: '7' } })
  expect(screen.queryByText(/Đã lưu phiên bản/)).toBeNull()
})
it('T9d-scan lift errors do not outlive their suspension event', async () => {
  let current = suspension
  const { client } = setup('owner', <MandateView />, (url) => {
    if (url === '/m/auto-pay-suspensions') return response([current])
    if (url.endsWith(':lift')) return response({ code: 'STEP_UP_INVALID' }, 403)
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Mở lại tự chi' }))
  await otp()
  await screen.findByRole('alert')
  current = { ...suspension, suspended_at: '2026-11-29T08:00:00Z' }
  await act(() => client.invalidateQueries({ queryKey: ['auto-pay-suspensions'] }))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
})

it.each([['NOT_FOUND', 404], ['INVALID_STATE', 409]] as const)('T9d-2 missing or consumed challenge %s offers renewal', async (code, status) => {
  setup('owner', <MandateView />, (url) => url === VERIFY_API ? response({ code }, status) : undefined)
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await otp()
  expect(await screen.findByRole('alert')).toHaveTextContent('xin mã mới')
  expect(screen.getByRole('button', { name: 'Xin mã mới' })).toBeEnabled()
})
it('T9d-2 requesting a new challenge after expiry can finish signing', async () => {
  let verifies = 0
  const { fetch } = setup('owner', <MandateView />, (url) => {
    if (url === VERIFY_API && ++verifies === 1) return response({ code: 'TOKEN_EXPIRED' }, 401)
  })
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  await otp()
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: 'Xin mã mới' }))
  await otp()
  expect(await screen.findByText(/Đã lưu phiên bản 3/)).toBeVisible()
  expect(fetch.mock.calls.filter(([url]) => url === CHALLENGE_API)).toHaveLength(2)
  expect(fetch.mock.calls.filter(([url]) => url === '/m/mandates')).toHaveLength(1)
})
it('T9d-2 expired MoMo token during challenge creation requests sign-in', async () => {
  setup('owner', <MandateView />, (url) => url === CHALLENGE_API ? response({ code: 'TOKEN_EXPIRED' }, 401) : undefined)
  fireEvent.change(await screen.findByLabelText('Mỗi hóa đơn (triệu)'), { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: /Xác thực và lưu/ }))
  expect(await screen.findByRole('alert')).toHaveTextContent('đăng nhập lại')
})
