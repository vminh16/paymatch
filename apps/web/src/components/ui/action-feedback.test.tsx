import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ActionFeedback } from './action-feedback'

it('scrolls only the nearest user-scrollable container when feedback changes', () => {
  const intoView = vi.spyOn(Element.prototype, 'scrollIntoView')
  const view = (message: string) => <div style={{ overflowY: 'hidden' }}><div data-testid="viewport" style={{ overflowY: 'auto' }}><ActionFeedback message={message} /></div></div>
  const r = render(view('a'))
  const viewport = screen.getByTestId('viewport')
  const feedback = screen.getByRole('alert')
  vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 0, bottom: 100 } as DOMRect)
  Object.defineProperty(viewport, 'clientHeight', { value: 100 })
  vi.spyOn(feedback, 'getBoundingClientRect').mockReturnValue({ top: 180, bottom: 200 } as DOMRect)
  r.rerender(view('a'))
  expect(viewport.scrollTop).toBe(0)
  r.rerender(view('b'))
  expect(viewport.scrollTop).toBe(100)
  expect(viewport.parentElement!.scrollTop).toBe(0)
  expect(intoView).not.toHaveBeenCalled()
  intoView.mockRestore()
})
