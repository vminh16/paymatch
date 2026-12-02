import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { BusinessHelp, BusinessTour } from './BusinessHelp'

beforeEach(() => localStorage.clear())
it('explains a concept using an accessible disclosure', () => {
  render(<BusinessHelp concept="green" />)
  const button = screen.getByRole('button', { name: /Để làm gì/ })
  expect(button).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(button)
  expect(button).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('note')).toHaveTextContent(/quy tắc/)
  fireEvent.keyDown(button, { key: 'Escape' })
  expect(button).toHaveAttribute('aria-expanded', 'false')
})
it('persists dismissal per user and can reopen without changing other settings', async () => {
  localStorage.setItem('paymatch.prefs.a', '{"theme":"dark"}')
  const step = vi.fn()
  const r = render(<BusinessTour userId="a" onStep={step} />)
  await waitFor(() => expect(screen.getByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeVisible())
  fireEvent.click(screen.getByRole('button', { name: 'Để sau' }))
  r.unmount()
  const again = render(<BusinessTour userId="a" onStep={step} />)
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: 'Trợ giúp sử dụng PayMatch' }))
  await waitFor(() => expect(screen.getByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeVisible())
  again.unmount()
  render(<BusinessTour userId="b" onStep={step} />)
  await waitFor(() => expect(screen.getByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeVisible())
  expect(localStorage.getItem('paymatch.prefs.a')).toBe('{"theme":"dark"}')
})
it('visits all real UI targets, supports back and completes', async () => {
  const step = vi.fn()
  render(<BusinessTour userId="a" onStep={step} />)
  fireEvent.click(screen.getByRole('button', { name: 'Mở vị trí này' }))
  for (let index = 0; index < 4; index++) fireEvent.click(screen.getByRole('button', { name: 'Tiếp theo' }))
  expect(step.mock.calls.map(([s]) => s)).toEqual(['queue', 'chat', 'bots', 'approval', 'gate'])
  fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }))
  fireEvent.click(screen.getByRole('button', { name: 'Tiếp theo' }))
  fireEvent.click(screen.getByRole('button', { name: 'Đã hiểu' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeNull())
})
it('dismisses the guide even when the browser cannot save the preference', async () => {
  const storage = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('Storage unavailable') })
  try {
    render(<BusinessTour userId="a" onStep={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Để sau' }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Hướng dẫn sử dụng' })).toBeNull())
  } finally {
    storage.mockRestore()
  }
})
it('does not point a store manager at an unavailable payment-rules screen', () => {
  const step = vi.fn()
  render(<BusinessTour userId="manager" showPaymentRules={false} onStep={step} />)
  for (let index = 0; index < 3; index++) fireEvent.click(screen.getByRole('button', { name: 'Tiếp theo' }))
  expect(screen.getByRole('button', { name: 'Đã hiểu' })).toBeInTheDocument()
  expect(step).not.toHaveBeenCalledWith('gate')
})
it('uses a new bot description from data and explains business terms without showing internal identifiers', () => {
  render(<BusinessHelp concept="bot" description="Đối chiếu PO theo mandate; PRICE_ABOVE_CONTRACT" />)
  fireEvent.click(screen.getByRole('button', { name: 'Để làm gì?' }))
  expect(screen.getByRole('note')).toHaveTextContent('Đối chiếu đơn đặt hàng theo quy tắc chi đã ký; giá cao hơn hợp đồng')
  expect(screen.getByRole('note').textContent).not.toMatch(/PO|mandate|PRICE_ABOVE_CONTRACT/)
})

it('renders the note outside a clipping parent and keeps it inside the screen', () => {
  render(<div style={{ overflow: 'hidden' }} data-testid="clip"><BusinessHelp concept="bot" description="Lập tờ trình" /></div>)
  fireEvent.click(screen.getByRole('button', { name: 'Để làm gì?' }))
  const note = screen.getByRole('note')
  expect(screen.getByTestId('clip')).not.toContainElement(note)
  expect(note.parentElement).toBe(document.body)
  const left = parseFloat(note.style.left), width = parseFloat(note.style.width)
  expect(left).toBeGreaterThanOrEqual(8)
  expect(left + width).toBeLessThanOrEqual(window.innerWidth - 8)
  fireEvent.scroll(window)
  expect(screen.queryByRole('note')).toBeNull()
})
