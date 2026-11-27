import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { seedConversations } from '../api/mock-data'
import { Sidebar } from './Sidebar'

const conversations = seedConversations().map(({ messages: _m, ...c }) => c)
const setup = (onOpen = vi.fn(), onPane = vi.fn()) => {
  render(<Sidebar conversations={conversations} activeId={null} activeBot="chief-accountant" onOpen={onOpen} onPane={onPane} />)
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

  it('opens a direct chat when a bot is picked', () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Trò chuyện'))
    fireEvent.click(screen.getByRole('button', { name: /Thuế/ }))
    expect(onOpen).toHaveBeenCalledWith({ botId: 'tax', conversationId: undefined })
  })

  it('opens a chat about the invoice picked from the queue', () => {
    const onOpen = setup()
    fireEvent.mouseEnter(railButton('Hàng chờ duyệt'))
    fireEvent.click(screen.getByRole('button', { name: /Bao bì Minh Phát/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ botId: 'chief-accountant', invoiceId: 'inv_cups_0412' }))
  })
})
