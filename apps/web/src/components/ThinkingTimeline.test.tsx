import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { ThinkingTimeline } from './ThinkingTimeline'

afterEach(() => vi.unstubAllGlobals())
function setup(pending = true, conversationId?: string) {
  let stream!: ReadableStreamDefaultController<Uint8Array>
  vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(url.endsWith('/events')
    ? new Response(new ReadableStream<Uint8Array>({ start(c) { stream = c } }))
    : new Response(JSON.stringify({ job_id: 'job', bot_states: [] })))))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = (waiting: boolean) => <QueryClientProvider client={client}><ThinkingTimeline jobId="job" pending={waiting} conversationId={conversationId} /></QueryClientProvider>
  const result = render(view(pending))
  return { ...result, finish: () => result.rerender(view(false)), emit: async (event: string, at: string, data = {}) => {
    await waitFor(() => expect(stream).toBeDefined())
    await act(async () => stream.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify({ at, ...data })}\n\n`)))
  } }
}

it('A2 excludes the demo completion clock from elapsed time', async () => {
  const t = setup()
  await t.emit('bot.started', '2026-11-29T10:00:00Z', { bot_id: 'tax' })
  await t.emit('bot.finished', '2026-11-29T10:00:02Z', { bot_id: 'tax' })
  await t.emit('job.completed', '2026-11-26T09:00:00Z')
  t.finish()
  expect(await screen.findByRole('button', { name: /Đã làm gì/ })).toHaveTextContent('2 giây')
  expect(screen.getByRole('button', { name: /Đã làm gì/ })).not.toHaveTextContent('-')
})

it('A10 never rotates back to reading after composition begins', async () => {
  const t = setup()
  await t.emit('supervisor.step', '2026-11-29T10:00:00Z')
  await t.emit('supervisor.step', '2026-11-29T10:00:01Z')
  await screen.findAllByText('Kế toán trưởng đang viết câu trả lời, kiểm từng con số…')
  await act(async () => { await new Promise((r) => setTimeout(r, 2400)) })
  expect(screen.queryByText('Kế toán trưởng đang đọc câu hỏi, chọn bot cần hỏi…')).toBeNull()
})

it('A4 reads a finished reply stream only once when its events expired', async () => {
  const fetch = vi.fn((url: string) => Promise.resolve(url.endsWith('/events') ? new Response('') : new Response(JSON.stringify({ job_id: 'old', status: 'completed', bot_states: [] }))))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ThinkingTimeline jobId="old" pending={false} /></QueryClientProvider>)
  await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.endsWith('/events'))).toBe(true))
  await act(async () => { await new Promise((r) => setTimeout(r, 2300)) })
  expect(fetch.mock.calls.filter(([url]) => url.endsWith('/events'))).toHaveLength(1)
})

it('shows a question bot as finished without requiring severity', async () => {
  const t = setup()
  await t.emit('bot.started', '2026-11-29T10:00:00Z', { bot_id: 'tax' })
  await t.emit('bot.finished', '2026-11-29T10:00:01Z', { bot_id: 'tax' })
  await t.emit('job.completed', '2026-11-26T09:00:00Z')
  t.finish()
  fireEvent.click(await screen.findByRole('button', { name: /Đã làm gì/ }))
  expect(screen.getAllByLabelText('xong').length).toBeGreaterThan(0)
})

it('omits a duration when comparable progress timestamps run backwards', async () => {
  const t = setup()
  await t.emit('bot.started', '2026-11-29T10:00:02Z', { bot_id: 'tax' })
  await t.emit('bot.finished', '2026-11-29T10:00:00Z', { bot_id: 'tax' })
  t.finish()
  expect(await screen.findByRole('button', { name: /Đã làm gì/ })).toHaveTextContent(/^Đã làm gì · \d+ bước$/)
})

it('does not mark a bot done when replay only confirms it started', async () => {
  const t = setup()
  await t.emit('bot.started', '2026-11-29T10:00:00Z', { bot_id: 'tax' })
  t.finish()
  fireEvent.click(await screen.findByRole('button', { name: /Đã làm gì/ }))
  expect(screen.queryByLabelText('xong')).toBeNull()
  expect(screen.getByText(/Chưa có xác nhận hoàn tất/)).toBeInTheDocument()
})

it('hides internal tokens in streamed drafts before the final answer arrives', async () => {
  const t = setup(true, 'cnv_stream')
  await t.emit('answer.delta', '2026-11-30T10:00:00Z', { text_delta: '<TTKhac>inv_01M88D3C06B97Y4G0S9W8BVKNG pending_approval ask_unknown-bot UNKNOWN_FUTURE_CODE</TTKhac>' })
  await screen.findByText('Bản nháp chưa kiểm nguồn')
  expect(document.body.textContent).not.toMatch(/TTKhac|inv_secret|pending_approval|ask_unknown-bot/)
})

it('T15 keeps supervisor-only work visible, with every real tool call in order', async () => {
  const t = setup()
  await t.emit('supervisor.step', '2026-11-29T10:00:00Z')
  await t.emit('supervisor.tool_called', '2026-11-29T10:00:01Z', { tool_id: 'spending_summary' })
  await t.emit('supervisor.tool_called', '2026-11-29T10:00:02Z', { tool_id: 'payment_history' })
  expect(screen.getAllByText(/Kế toán trưởng.*tổng chi/).length).toBeGreaterThan(0)
  expect(screen.getAllByText(/Kế toán trưởng.*lịch sử thanh toán/).length).toBeGreaterThan(0)
  await t.emit('job.completed', '2026-11-26T09:00:00Z')
  t.finish()
  fireEvent.click(await screen.findByRole('button', { name: /Đã làm gì · 3 bước/ }))
  expect(screen.getAllByLabelText('xong')).toHaveLength(3)
})
