import { StrictMode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { InvoiceTrace } from './InvoiceTrace'
import { saveSession } from '../lib/session'

const step = { at: '2026-11-30T01:02:00Z', actor: 'Nguyễn Lan', description: 'Duyệt từng hóa đơn', evidence: { source: 'Hồ sơ duyệt chi', document: 'Hóa đơn C26 · 12', facts: ['Đã duyệt'], amount_vnd: 110000 } }
const reply = (items = [step]) => new Response(JSON.stringify({ items }))
function setup(id = 'real-invoice') {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'lan', name: 'Lan', role: 'owner', store_ids: [] } })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (invoiceId: string) => <StrictMode><QueryClientProvider client={client}><InvoiceTrace invoiceId={invoiceId} /></QueryClientProvider></StrictMode>
  const rendered = render(view(id))
  fireEvent.click(screen.getByRole('button', { name: 'Truy vết' }))
  return { client, unmount: rendered.unmount, switchTo: (next: string) => rendered.rerender(view(next)) }
}
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); sessionStorage.clear() })
it('keeps loading, failure with retry, and empty distinct without inventing a count', async () => {
  let finish!: (response: Response) => void
  const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>(resolve => { finish = resolve })).mockResolvedValue(reply([]))
  vi.stubGlobal('fetch', fetch)
  setup()
  expect(screen.getByRole('status')).toHaveTextContent('Đang tải truy vết')
  expect(screen.queryByText(/0 bước|Chưa có bước/)).toBeNull()
  await act(async () => finish(new Response('{}', { status: 503 })))
  expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được truy vết')
  fireEvent.click(screen.getByRole('button', { name: 'Thử tải lại truy vết' }))
  expect(await screen.findByText('Chưa có bước truy vết được ghi nhận.')).toBeVisible()
  expect(fetch).toHaveBeenCalledWith('/m/invoices/real-invoice/trace', expect.objectContaining({ method: 'GET' }))
})
it('opens readable evidence, formats Vietnam time and money, retains history on failed background reads', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(reply()).mockResolvedValue(new Response('{}', { status: 503 })))
  const { client } = setup()
  expect(await screen.findByText('Nguyễn Lan')).toBeVisible()
  expect(screen.getByText(/08:02/)).toBeVisible()
  fireEvent.click(screen.getByText('Xem bằng chứng'))
  expect(screen.getByText('Hồ sơ duyệt chi')).toBeVisible()
  expect(screen.getByText('Hóa đơn C26 · 12')).toBeVisible()
  expect(screen.getByText(/110.000/)).toBeVisible()
  await act(async () => { await client.invalidateQueries({ queryKey: ['invoice', 'real-invoice', 'trace'] }) })
  expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được truy vết')
  expect(screen.getByText('Nguyễn Lan')).toBeVisible()
})
it('isolates late responses when switching invoices quickly', async () => {
  let finish!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((path: string) => path.includes('/first/') ? new Promise<Response>(resolve => { finish = resolve }) : Promise.resolve(reply([{ ...step, actor: 'Trần Bình' }]))))
  const { switchTo } = setup('first')
  switchTo('second')
  expect(await screen.findByText('Trần Bình')).toBeVisible()
  await act(async () => finish(reply()))
  await waitFor(() => expect(screen.queryByText('Nguyễn Lan')).toBeNull())
  expect(screen.getByText('Trần Bình')).toBeVisible()
})
it('recovers from a hung read and retains the server’s Vietnamese refusal reason', async () => {
  vi.stubEnv('VITE_HTTP_TIMEOUT_MS', '10')
  const fetch = vi.fn()
    .mockImplementationOnce(() => new Promise<Response>(() => {}))
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Bạn chưa được giao quán này.', code: 'NOT_FOUND' }), { status: 404 }))
    .mockResolvedValue(reply())
  vi.stubGlobal('fetch', fetch)
  setup()
  expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được truy vết')
  fireEvent.click(screen.getByRole('button', { name: 'Thử tải lại truy vết' }))
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Bạn chưa được giao quán này.'))
  expect(screen.queryByText('NOT_FOUND')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Thử tải lại truy vết' }))
  expect(await screen.findByText('Nguyễn Lan')).toBeVisible()
  vi.unstubAllEnvs()
})

it('reads fresh backend history after remounting with a new query cache', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(reply()).mockResolvedValueOnce(reply([{ ...step, actor: 'Trần Bình' }]))
  vi.stubGlobal('fetch', fetch)
  const first = setup()
  expect(await screen.findByText('Nguyễn Lan')).toBeVisible()
  first.unmount()
  setup()
  expect(await screen.findByText('Trần Bình')).toBeVisible()
  expect(screen.queryByText('Nguyễn Lan')).toBeNull()
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('renders separate investigation headings, replacement and intervening manual entry in server order', async () => {
  const investigationStep = (number: number, description: string) => ({ ...step, actor: 'PayMatch', description, investigation: { number, replaced: number === 1 } })
  const items = [investigationStep(1, 'Xếp hàng điều tra'), investigationStep(1, 'Kết thúc điều tra'),
    { ...step, description: 'Nhập số liệu từ chứng từ' },
    investigationStep(2, 'Xếp hàng điều tra'), investigationStep(2, 'Kết thúc điều tra')]
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply(items)))
  setup()
  expect(await screen.findByRole('heading', { name: 'Lần điều tra 1' })).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Lần điều tra 2' })).toBeVisible()
  expect(screen.getByText('Đã thay thế')).toBeVisible()
  const text = screen.getByRole('list', { name: 'Lịch sử hóa đơn' }).textContent!
  expect(text.indexOf('Lần điều tra 1')).toBeLessThan(text.indexOf('Nhập số liệu từ chứng từ'))
  expect(text.indexOf('Nhập số liệu từ chứng từ')).toBeLessThan(text.indexOf('Lần điều tra 2'))
  expect(screen.getAllByText('Xem bằng chứng')).toHaveLength(5)
})

it('shows source counts, full status transition and payment state once without reordering server history', async () => {
  const lookup = { ...step, actor: 'Thuế', description: 'Đối chiếu nguồn dữ liệu · Tra cứu cổng hóa đơn điện tử (3 lượt)',
    evidence: { ...step.evidence, source: 'Tra cứu cổng hóa đơn điện tử', facts: ['Số lượt tra cứu: 3', 'Thành công: 2', 'Thất bại: 1'] } }
  const descriptions = ['Tạo lệnh chi', 'Đã cho phép chi', 'Gửi lệnh chuyển tiền', 'Đã chi tiền']
  const payments = descriptions.map((description, index) => ({ ...step, actor: 'PayMatch', description,
    evidence: { ...step.evidence, facts: index ? [description] : ['Trạng thái hiện tại: Đã chi'] } }))
  const transition = { ...step, actor: 'PayMatch', description: 'Từ Đang kiểm tra sang Chờ duyệt' }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply([lookup, transition, ...payments])))
  setup()
  expect(await screen.findByText(lookup.description)).toBeVisible()
  expect(screen.getByText(transition.description)).toBeVisible()
  const list = screen.getByRole('list', { name: 'Lịch sử hóa đơn' })
  expect(list.textContent!.indexOf(lookup.description)).toBeLessThan(list.textContent!.indexOf(transition.description))
  expect(list.textContent!.indexOf(transition.description)).toBeLessThan(list.textContent!.indexOf('Tạo lệnh chi'))
  screen.getAllByText('Xem bằng chứng').forEach(summary => fireEvent.click(summary))
  expect(screen.getByText('Số lượt tra cứu: 3')).toBeVisible()
  expect(screen.getByText('Thất bại: 1')).toBeVisible()
  expect(screen.getAllByText('Trạng thái hiện tại: Đã chi')).toHaveLength(1)
  expect(screen.queryByText('Tiếp nhận hóa đơn')).toBeNull()
})
