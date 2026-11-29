import { render } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ActionFeedback } from './action-feedback'

it('scrolls to a new message only, not on every re-render', () => {
  const scroll = vi.spyOn(Element.prototype, 'scrollIntoView')
  const view = render(<ActionFeedback message="a" />)
  view.rerender(<ActionFeedback message="a" />)
  expect(scroll).toHaveBeenCalledTimes(1)
  view.rerender(<ActionFeedback message="b" />)
  expect(scroll).toHaveBeenCalledTimes(2)
  scroll.mockRestore()
})
