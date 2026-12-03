import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { AnswerBody } from './AnswerBody'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const text = 'Chi phí đã giảm.\n\n**Chi tiết**\n- Sữa 250ml: 12.500đ\n- Ly PP 500ml: 8.000đ\n\n1. Kiểm tra hóa đơn\n2. Đối chiếu nguồn'

it('T15 renders paragraphs, bold, bullet and numbered lists while preserving business text', () => {
  const { container } = render(<AnswerBody text={text} citations={[]} />)
  expect(container.querySelectorAll('ul li')).toHaveLength(2)
  expect(container.querySelectorAll('ol li')).toHaveLength(2)
  expect(container.querySelector('strong')).toHaveTextContent('Chi tiết')
  expect(screen.getByText('Sữa 250ml: 12.500đ').textContent).toBe('Sữa 250ml: 12.500đ')
  expect(screen.getByText('Ly PP 500ml: 8.000đ').textContent).toBe('Ly PP 500ml: 8.000đ')
})

it('T15 reveals a checked new answer within 2.5s and exposes the full answer to aria immediately', () => {
  vi.useFakeTimers()
  const { container, unmount } = render(<AnswerBody text={text} citations={[]} reveal />)
  expect(container.querySelector('[aria-hidden="true"]')?.textContent).not.toContain('Đối chiếu nguồn')
  expect(container.querySelector('.sr-only')?.textContent).toContain('Đối chiếu nguồn')
  act(() => vi.advanceTimersByTime(120))
  expect(container.querySelector('[aria-hidden="true"]')?.textContent?.length).toBeGreaterThan(0)
  act(() => vi.advanceTimersByTime(2400))
  expect(screen.getByText('Đối chiếu nguồn')).toBeVisible()
  unmount()
  expect(vi.getTimerCount()).toBe(0)
})

it('T15 history and reduced motion show the complete answer immediately', () => {
  vi.useFakeTimers()
  const view = render(<AnswerBody text={text} citations={[]} />)
  expect(screen.getByText('Đối chiếu nguồn')).toBeVisible()
  view.unmount()
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
  render(<AnswerBody text={text} citations={[]} reveal />)
  expect(screen.getByText('Đối chiếu nguồn')).toBeVisible()
  expect(vi.getTimerCount()).toBe(0)
})

it('T15 cited values open code-built record sources, otherwise show a readable source popover', () => {
  const onOpenSource = vi.fn()
  render(<AnswerBody text="Đã chi 17.300đ; còn 24.000đ." citations={[
    { tool_call_id: 'a', values: ['17300'], source: { label: 'Theo hóa đơn', open: { kind: 'invoice', id: 'inv_unrelated' } } },
    { tool_call_id: 'b', values: ['24000'], source: { label: 'Theo sổ công nợ, tuần trước' } },
  ]} onOpenSource={onOpenSource} />)
  fireEvent.click(screen.getByRole('link', { name: /17.300đ/ }))
  expect(onOpenSource).toHaveBeenCalledWith({ kind: 'invoice', id: 'inv_unrelated' })
  fireEvent.click(screen.getByRole('button', { name: /24.000đ/ }))
  expect(screen.getByRole('dialog')).toHaveTextContent('Theo sổ công nợ, tuần trước')
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('renders a markdown pipe table in the answer as a table with cited cells, never raw pipes', () => {
  render(<AnswerBody text={'Hôm nay có 17 hóa đơn.\n\n| Nguồn | Số lượng |\n|---|---:|\n| Email | 9 |\n| Tải lên | 0 |'} citations={[{ tool_call_id: 'a', values: ['9'] }]} />)
  const table = screen.getByRole('table')
  expect(table).not.toHaveTextContent('|')
  expect(screen.getAllByRole('row')).toHaveLength(3)
  expect(screen.getByRole('columnheader', { name: 'Số lượng' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /^9 ·/ })).toBeInTheDocument()
})
