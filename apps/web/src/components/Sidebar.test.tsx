import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { conversations } from '../test/chat-fixtures'
import { fakeFetch, NOTIFICATIONS } from '../test/api-fixtures'
import { Sidebar } from './Sidebar'

beforeEach(() => vi.stubGlobal('fetch', vi.fn(fakeFetch)))
afterEach(() => vi.unstubAllGlobals())
const setup = (onOpen = vi.fn(), onPane = vi.fn()) => {
  render(<QueryClientProvider client={new QueryClient()}><Sidebar conversations={conversations} activeId={null} activeBot="chief-accountant" onOpen={onOpen} onPane={onPane} /></QueryClientProvider>, { reactStrictMode: true })
  return onOpen
}
const railButton = (name: string) => screen.getByRole('button', { name })
const panel = (name: string) => screen.queryByRole('complementary', { name })

describe('Sidebar', () => {
  it('shows the panel of whichever rail icon is hovered', () => {
    setup()
    expect(screen.queryByRole('complementary')).toBeNull()
    fireEvent.mouseEnter(railButton('Hàng chờ duyệt'))
    expect(panel('Hàng chờ duyệt')).toBeInTheDocument()
    fireEvent.mouseEnter(railButton('Đội bot'))
    expect(panel('Đội bot')).toBeInTheDocument()
    expect(panel('Hàng chờ duyệt')).toBeNull()
  })

  it('hides after the pointer leaves, unless the icon was clicked to pin', async () => {
    setup()
    const root = screen.getByRole('navigation').parentElement!
    fireEvent.mouseEnter(railButton('Hóa đơn'))
    fireEvent.mouseLeave(root)
    await waitFor(() => expect(panel('Hóa đơn')).toBeNull())

    fireEvent.click(railButton('Hóa đơn'))
    fireEvent.mouseLeave(root)
    await new Promise((r) => setTimeout(r, 400))
    expect(panel('Hóa đơn')).toBeInTheDocument()
  })

  it('opens a direct chat when a bot is picked', async () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Trò chuyện'))
    fireEvent.click(await screen.findByRole('button', { name: /Thuế/ }))
    expect(onOpen).toHaveBeenCalledWith({ botId: 'tax', conversationId: undefined })
  })

  it('shows the merchant API queue count and groups blocked and pending invoices by colour', async () => {
    setup()
    const queueButton = railButton('Hàng chờ duyệt')
    await waitFor(() => expect(queueButton).toHaveTextContent(/^3$/))
    fireEvent.mouseEnter(queueButton)
    const queue = within(screen.getByRole('complementary', { name: 'Hàng chờ duyệt' }))
    const blocked = within(queue.getByRole('heading', { name: 'Bị khóa: cần gỡ nguyên nhân' }).closest('section')!)
    const pending = within(queue.getByRole('heading', { name: 'Cần bạn xem' }).closest('section')!)
    expect(await blocked.findAllByRole('button', { name: /Công ty Sữa Mẫu/ })).toHaveLength(2)
    expect(await pending.findByRole('button', { name: /Bao bì Mẫu/ })).toBeInTheDocument()
  })

  it('opens a chat about the invoice picked from the queue', async () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Hàng chờ duyệt'))
    fireEvent.click(await screen.findByRole('button', { name: /Bao bì Mẫu/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', invoiceId: 'inv_cups_0412' }))
  })

  it('lists invoices from the merchant API with vendor, amount and status', async () => {
    setup()
    fireEvent.mouseEnter(railButton('Hóa đơn'))
    expect(await screen.findByText('Bao bì Mẫu')).toBeInTheDocument()
    expect(screen.getByText(/00000412 · Chờ duyệt/)).toBeInTheDocument()
  })

  it('shows merchant notifications and marks only the unread notification when the panel closes', async () => {
    setup()
    const button = railButton('Thông báo')
    await waitFor(() => expect(button).toHaveTextContent(/^1$/))
    fireEvent.mouseEnter(button)
    const notifications = within(screen.getByRole('complementary', { name: 'Thông báo' }))
    for (const notification of NOTIFICATIONS) {
      expect(await notifications.findByText(notification.title)).toBeInTheDocument()
    }
    const posts = () => vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'POST')
    expect(posts()).toHaveLength(0)

    fireEvent.mouseLeave(screen.getByRole('navigation').parentElement!)
    await waitFor(() => expect(panel('Thông báo')).toBeNull())
    await waitFor(() => expect(posts()).toEqual([
      [`/m/notifications/${NOTIFICATIONS[0].notification_id}:read`, expect.objectContaining({ method: 'POST' })],
    ]))
  })
})

it('A5 shows real bot conversations and suppresses empty claims while loading or failed', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = (loading = false, error?: Error) => <QueryClientProvider client={qc}><Sidebar conversations={loading || error ? [] : conversations} conversationsLoading={loading} conversationsError={error} activeId={null} activeBot="tax" onOpen={vi.fn()} onPane={vi.fn()} onRefresh={vi.fn()} /></QueryClientProvider>
  const r = render(view())
  fireEvent.click(railButton('Đội bot'))
  const bots = within(screen.getByRole('complementary', { name: 'Đội bot' }))
  expect((await bots.findAllByRole('button', { name: new RegExp(conversations[0].title! + '$') })).length).toBeGreaterThan(0)
  r.rerender(view(true))
  expect(bots.getByText('Đang tải hội thoại…')).toBeInTheDocument()
  expect(bots.queryByText('Chưa có cuộc trò chuyện nào.')).toBeNull()
  r.rerender(view(false, new Error('offline')))
  expect(bots.getByRole('alert')).toBeInTheDocument()
  expect(bots.queryByText('Chưa có cuộc trò chuyện nào.')).toBeNull()
})
