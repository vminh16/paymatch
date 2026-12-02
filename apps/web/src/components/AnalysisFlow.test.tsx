import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { AnalysisDetail, AnalysisFlow } from './AnalysisFlow'

const proposal = { invoice_ids: ['inv_a'], count: 1, total_vnd: 26500000, unknown_amount_count: 0, source_labels: ['Email'], summary: 'Đã thu thập 1 hóa đơn mới từ Email, tổng 26.500.000đ; tất cả chưa phân tích.', label: 'Phân tích 1 hóa đơn mới' }
const row = { invoice_id: 'inv_a', job_id: 'job_a', vendor_name: 'Cà phê Tây Nguyên', total_vnd: 26500000, source_label: 'Email', status: 'investigating', severity: null, job_status: 'running', bot_states: [{ bot_id: 'tax', state: 'running', severity: null }], reason: 'Đội trợ lý đang kiểm tra hóa đơn.', auto_paid_vnd: null, primary_action: 'Xem lý do' }
const batch = { batch_id: 'batch_a', created_at: '2026-12-01T09:00:00+07:00', total_count: 1, completed_count: 0, rows: [row] }
afterEach(() => { sessionStorage.clear(); vi.unstubAllGlobals() })

it('starts only on click, uses idempotency, receives live team progress and restores the batch on remount', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'owner', name: 'Lan', role: 'owner', store_ids: [] } })
  let current: unknown = { proposal, batches: [] }
  let writer: ReadableStreamDefaultController<Uint8Array> | undefined
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/events')) return new Response(new ReadableStream({ start(controller) { writer = controller } }))
    if (init?.method === 'POST') { current = { proposal: null, batches: [batch] }; return new Response(JSON.stringify(batch), { status: 202 }) }
    return new Response(JSON.stringify(current))
  })
  vi.stubGlobal('fetch', fetch)
  const open = vi.fn(), action = vi.fn(), detail = vi.fn()
  const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AnalysisFlow conversationId="cnv_day" onOpenInvoice={open} onOpenDetail={detail} onAction={action} /></QueryClientProvider>)
  const first = show()
  fireEvent.click(await screen.findByRole('button', { name: 'Phân tích 1 hóa đơn mới' }))
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  const call = fetch.mock.calls.find(([, init]) => init?.method === 'POST')!
  expect(call[1]?.headers).toHaveProperty('Idempotency-Key')
  const card = await screen.findByRole('region', { name: 'Lô phân tích' })
  expect(within(card).getByText('0/1 xong · 0%')).toBeVisible()
  expect(within(card).getByText(/Thuế.*đang làm/)).toBeVisible()
  await waitFor(() => expect(writer).toBeDefined())
  current = { proposal: null, batches: [{ ...batch, completed_count: 1, rows: [{ ...row, status: 'paid', severity: 'green', job_status: 'completed', bot_states: [], auto_paid_vnd: 26500000, primary_action: 'Xem biên nhận', reason: 'Đã chi an toàn qua cổng thanh toán.' }] }] }
  await act(async () => writer!.enqueue(new TextEncoder().encode(`event: analysis.snapshot\ndata: ${JSON.stringify(current)}\n\n`)))
  expect(await screen.findByText('1/1 xong · 100%')).toBeVisible()
  expect(screen.getByText(/Đã tự chi.*26.500.000/)).toBeVisible()
  expect(screen.getByRole('progressbar', { name: 'Tiến độ phân tích' })).toHaveAttribute('aria-valuenow', '1')
  // Paid green invoices stay out of the chat; the full list opens in the side pane.
  expect(screen.queryByRole('button', { name: 'Xem biên nhận' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Xem chi tiết từng hóa đơn' }))
  expect(detail).toHaveBeenCalledWith(batch.batch_id)
  first.unmount()
  show()
  expect(await screen.findByText('1/1 xong · 100%')).toBeVisible()
  expect(screen.queryByRole('button', { name: /Phân tích.*mới/ })).toBeNull()
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
})

it('retries an uncertain command with the same key and opens only the server-selected bulk candidates', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'owner', name: 'Lan', role: 'owner', store_ids: [] } })
  const keys: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/events')) return new Response(new ReadableStream())
    if (init?.method === 'POST') {
      keys.push((init.headers as Record<string, string>)['Idempotency-Key'])
      if (keys.length === 1) throw new TypeError('response lost')
      return new Response(JSON.stringify({ ...batch, completed_count: 1, bulk_candidate_invoice_ids: ['inv_safe'], rows: [{ ...row, status: 'pending_approval', job_status: 'completed', severity: 'yellow', primary_action: 'Duyệt' }] }), { status: 202 })
    }
    return new Response(JSON.stringify({ proposal, batches: [] }))
  }))
  const action = vi.fn()
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AnalysisFlow conversationId="cnv_retry" onOpenInvoice={vi.fn()} onAction={action} /></QueryClientProvider>)
  fireEvent.click(await screen.findByRole('button', { name: 'Phân tích 1 hóa đơn mới' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Thử lại lệnh phân tích' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Duyệt hàng loạt phần sạch' }))
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBe(keys[1])
  expect(action).toHaveBeenCalledWith({ kind: 'preview_bulk_approval', target_ids: ['inv_safe'], label: 'Duyệt hàng loạt phần sạch' })
})

it('retains the last batch and offers retry if a background read fails', async () => {
  let fail = false
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.endsWith('/events')) return new Response(new ReadableStream())
    return fail ? new Response('{}', { status: 503 }) : new Response(JSON.stringify({ proposal: null, batches: [batch] }))
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><AnalysisFlow conversationId="cnv_stale" onOpenInvoice={vi.fn()} onAction={vi.fn()} /></QueryClientProvider>)
  expect(await screen.findByRole('region', { name: 'Lô phân tích' })).toBeVisible()
  fail = true
  await act(async () => { await client.invalidateQueries({ queryKey: ['analysis', 'cnv_stale'] }) })
  expect(await screen.findByRole('alert')).toHaveTextContent('đang giữ kết quả lần trước')
  expect(screen.getByRole('region', { name: 'Lô phân tích' })).toBeVisible()
})

it('T20 invalidates live merchant consumers when the batch snapshot completes', async () => {
  let writer: ReadableStreamDefaultController<Uint8Array> | undefined
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/events')
    ? new Response(new ReadableStream({ start(c) { writer = c } }))
    : Response.json({ proposal: null, batches: [batch] })))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  render(<QueryClientProvider client={client}><AnalysisFlow conversationId="live" onOpenInvoice={vi.fn()} onAction={vi.fn()} /></QueryClientProvider>)
  await waitFor(() => expect(writer).toBeDefined())
  await act(async () => writer!.enqueue(new TextEncoder().encode(`event: analysis.snapshot\ndata: ${JSON.stringify({ proposal: null, batches: [{ ...batch, completed_count: 1, rows: [{ ...row, job_status: 'completed', status: 'paid', severity: 'green' }] }] })}\n\n`)))
  expect(await screen.findByText('1/1 xong · 100%')).toBeVisible()
  for (const key of ['digest', 'invoices', 'approval-queue', 'invoice', 'findings']) expect(invalidate).toHaveBeenCalledWith({ queryKey: [key] })
})

it('the side pane lists every invoice of the batch, filters by colour and opens one', async () => {
  const rows = [
    { invoice_id: 'inv_r', job_id: 'j1', vendor_name: 'Công ty Đỏ', total_vnd: 1000, source_label: 'email', status: 'blocked', severity: 'red', job_status: 'completed', bot_states: [], reason: '', auto_paid_vnd: null, primary_action: 'Xem lý do' },
    { invoice_id: 'inv_g', job_id: 'j2', vendor_name: 'Công ty Xanh', total_vnd: 2000, source_label: 'email', status: 'paid', severity: 'green', job_status: 'completed', bot_states: [], reason: '', auto_paid_vnd: 2000, primary_action: 'Xem biên nhận' },
  ]
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(['analysis', 'cnv_pane'], { proposal: null, batches: [{ batch_id: 'b1', created_at: '', total_count: 2, completed_count: 2, bulk_candidate_invoice_ids: [], rows }] })
  const open = vi.fn()
  render(<QueryClientProvider client={qc}><AnalysisDetail conversationId="cnv_pane" batchId="b1" onOpenInvoice={open} /></QueryClientProvider>)
  expect(screen.getByText('Công ty Đỏ')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Đỏ' }))
  expect(screen.queryByText('Công ty Xanh')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Công ty Đỏ/ }))
  expect(open).toHaveBeenCalledWith('inv_r')
})

it('a finished batch says which green invoices the auto-pay rule approved and where to stop them', async () => {
  const scheduled = { ...row, status: 'scheduled', severity: 'green', job_status: 'completed', bot_states: [] }
  const finished = { ...batch, completed_count: 1, rows: [scheduled] }
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/events') ? new Response(new ReadableStream()) : new Response(JSON.stringify({ proposal: null, batches: [finished] }))))
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AnalysisFlow conversationId="cnv_sched" onOpenInvoice={vi.fn()} onAction={vi.fn()} /></QueryClientProvider>)
  const card = await screen.findByRole('region', { name: 'Lô phân tích' })
  expect(within(card).getByRole('note')).toHaveTextContent('1 hóa đơn xanh đã được quy tắc tự chi duyệt, tổng 26.500.000đ. Tiền chỉ bị trừ khi đến ngày chi')
})

it.each([1, 3, 5])('shows up to three ordered labels for %i reasons and keeps invoice navigation', async (count) => {
  const labels = ['Yêu cầu đổi tài khoản thụ hưởng', 'Doanh nghiệp thuộc danh sách rủi ro cao về thuế', 'Chưa có phiếu nhập kho', 'Thay đổi quy cách đóng gói', 'Rủi ro khấu trừ thuế GTGT'].slice(0, count)
  const blocked = { ...row, status: 'blocked', severity: 'red', job_status: 'completed', bot_states: [], reason_labels: labels, reason: 'Chuỗi lý do cũ không cần hiện.' }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(['analysis', 'reasons'], { proposal: null, batches: [{ ...batch, completed_count: 1, rows: [blocked] }] })
  vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream())))
  const open = vi.fn()
  render(<QueryClientProvider client={qc}><AnalysisFlow conversationId="reasons" onOpenInvoice={open} onAction={vi.fn()} /></QueryClientProvider>)
  const list = screen.getByRole('list', { name: 'Lý do cần xử lý' })
  expect(within(list).getAllByRole('listitem').map((item) => item.textContent)).toEqual(labels.slice(0, 3))
  expect(screen.queryByText('Chuỗi lý do cũ không cần hiện.')).toBeNull()
  expect(screen.getByText('Mở hóa đơn để xem kết quả kiểm tra.')).toBeVisible()
  if (count > 3) expect(screen.getByText('và 2 lý do khác')).toBeVisible()
  else expect(screen.queryByText(/lý do khác/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Xem lý do' }))
  expect(open).toHaveBeenCalledWith('inv_a')
})

it.each([undefined, []])('keeps legacy reason when labels are %j and filters internal tokens', (labels) => {
  const blocked = { ...row, status: 'blocked', severity: 'red', job_status: 'completed', bot_states: [], reason_labels: labels, reason: 'Cần xem chứng từ TAX_RISK_LIST <tag>pending_approval</tag>.' }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(['analysis', 'legacy'], { proposal: null, batches: [{ ...batch, completed_count: 1, rows: [blocked] }] })
  vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream())))
  render(<QueryClientProvider client={qc}><AnalysisFlow conversationId="legacy" onOpenInvoice={vi.fn()} onAction={vi.fn()} /></QueryClientProvider>)
  expect(screen.getByText(/Cần xem chứng từ/)).toBeVisible()
  expect(screen.queryByRole('list', { name: 'Lý do cần xử lý' })).toBeNull()
  expect(screen.queryByText(/lý do khác/)).toBeNull()
  const card = screen.getByRole('region', { name: 'Lô phân tích' })
  expect(card.textContent).not.toMatch(/TAX_RISK_LIST|<tag>|blocked|pending_approval|inv_a|job_a/)
})

it('filters codes and tags in structured labels without splitting an existing Vietnamese label', () => {
  const blocked = { ...row, status: 'blocked', severity: 'red', job_status: 'completed', bot_states: [], reason_labels: ['<tag>TAX_RISK_LIST</tag>', 'Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn'] }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  qc.setQueryData(['analysis', 'safe-labels'], { proposal: null, batches: [{ ...batch, completed_count: 1, rows: [blocked] }] })
  vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream())))
  render(<QueryClientProvider client={qc}><AnalysisFlow conversationId="safe-labels" onOpenInvoice={vi.fn()} onAction={vi.fn()} /></QueryClientProvider>)
  const list = screen.getByRole('list', { name: 'Lý do cần xử lý' })
  expect(within(list).getAllByRole('listitem')).toHaveLength(2)
  expect(list.textContent).not.toMatch(/TAX_RISK_LIST|<tag>/)
  expect(within(list).getByText('Nội dung người bán có dấu hiệu can thiệp kiểm tra; xem chứng từ và cách xử lý an toàn')).toBeVisible()
})
