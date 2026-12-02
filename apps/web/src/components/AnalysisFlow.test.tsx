import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { AnalysisFlow } from './AnalysisFlow'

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
  const open = vi.fn(), action = vi.fn()
  const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AnalysisFlow conversationId="cnv_day" onOpenInvoice={open} onAction={action} /></QueryClientProvider>)
  const first = show()
  fireEvent.click(await screen.findByRole('button', { name: 'Phân tích 1 hóa đơn mới' }))
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  const call = fetch.mock.calls.find(([, init]) => init?.method === 'POST')!
  expect(call[1]?.headers).toHaveProperty('Idempotency-Key')
  const card = await screen.findByRole('region', { name: 'Lô phân tích' })
  expect(within(card).getByText('0/1 xong')).toBeVisible()
  expect(within(card).getByText(/Thuế.*đang làm/)).toBeVisible()
  await waitFor(() => expect(writer).toBeDefined())
  current = { proposal: null, batches: [{ ...batch, completed_count: 1, rows: [{ ...row, status: 'paid', severity: 'green', job_status: 'completed', bot_states: [], auto_paid_vnd: 26500000, primary_action: 'Xem biên nhận', reason: 'Đã chi an toàn qua cổng thanh toán.' }] }] }
  await act(async () => writer!.enqueue(new TextEncoder().encode(`event: analysis.snapshot\ndata: ${JSON.stringify(current)}\n\n`)))
  expect(await screen.findByText('1/1 xong')).toBeVisible()
  expect(screen.getByText(/Đã tự chi.*26.500.000/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Xem biên nhận' }))
  expect(open).toHaveBeenCalledWith('inv_a')
  first.unmount()
  show()
  expect(await screen.findByText('1/1 xong')).toBeVisible()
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
  expect(await screen.findByText('1/1 xong')).toBeVisible()
  for (const key of ['digest', 'invoices', 'approval-queue', 'invoice', 'findings']) expect(invalidate).toHaveBeenCalledWith({ queryKey: [key] })
})
