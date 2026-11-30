import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import * as core from '../sandbox/core'
import { seedState } from '../sandbox/seed'
import type { Invoice } from '../sandbox/model'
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

it('preserves seller field labels and describes highlights truthfully', () => {
  core.initSandbox(seedState)
  const original = core.getState().invoices[0]!
  const invoice: Invoice = {...original, findings:[{bot_id:'system',severity:'yellow',reason_codes:['CUSTOM'],evidence:[{kind:'invoice_document',where:'Thông tin người bán',text:'Nội dung gốc',anchor:{field:'seller'}}]}], parsed: {...original.parsed, untrusted: {...original.parsed.untrusted, other_info: [
    {field:'Số tài khoản',value:'0123456789'}, {field:'Ngân hàng',value:'ACB'}, {field:'Địa chỉ',value:'Quận 1'},
  ]}}}
  render(<DocumentView invoice={invoice} highlight={null} />)
  expect(screen.getByText('Số tài khoản:')).toBeInTheDocument()
  expect(screen.getByText('Ngân hàng:')).toBeInTheDocument()
  expect(screen.getByText('Địa chỉ:')).toBeInTheDocument()
  expect(screen.getByText(/Chữ người bán viết được giữ nguyên/)).toBeInTheDocument()
  expect(screen.queryByText(/Mã nội bộ chuyển/)).toBeNull()
})
