import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { INVESTIGATING_INVOICE_ID, INVESTIGATION_JOB_ID, investigationFetch } from '../test/api-fixtures'
import { DecisionArea } from './Decision'

let closeStream: (() => void) | undefined
afterEach(() => {
  cleanup()
  closeStream?.()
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
