import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import * as core from '../sandbox/core'
import { seedState } from '../sandbox/seed'
import { DocumentView } from './DocumentView'

it('T10c6 centers evidence within the document viewport without moving the hidden frame', () => {
  core.initSandbox(seedState)
  const invoice = core.getState().invoices[0]!
  const intoView = vi.spyOn(Element.prototype, 'scrollIntoView')
  const view = (highlight: { field: 'seller' } | null) => <div style={{ overflowY: 'hidden' }}><div data-testid="document-viewport" style={{ overflowY: 'auto' }}><DocumentView invoice={invoice} highlight={highlight} /></div></div>
  const r = render(view(null))
  const viewport = screen.getByTestId('document-viewport')
  const scroll = vi.fn()
  viewport.scrollTo = scroll
  vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({ top: 20, bottom: 120 } as DOMRect)
  Object.defineProperty(viewport, 'clientHeight', { value: 100 })
  vi.spyOn(viewport.querySelector('[data-anchor="seller"]')!, 'getBoundingClientRect').mockReturnValue({ top: 200, bottom: 240 } as DOMRect)
  r.rerender(view({ field: 'seller' }))
  expect(scroll).toHaveBeenCalledWith({ top: 150, behavior: 'smooth' })
  expect(viewport.parentElement!.scrollTop).toBe(0)
  expect(intoView).not.toHaveBeenCalled()
  intoView.mockRestore()
})
