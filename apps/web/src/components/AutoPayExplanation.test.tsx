import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { AutoPayExplanation } from './AutoPayExplanation'

afterEach(() => { sessionStorage.clear(); vi.unstubAllGlobals() })
function show(mode: string | null, vendorIds: string[] = []) {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'u', name: 'Lan', role: 'owner', store_ids: [] } })
  const fetch = vi.fn(async (path: string) => Response.json(
    path === '/m/mandate' ? { mode, auto_pay_vendor_ids: vendorIds, limits: { per_invoice_vnd: 321, per_day_vnd: 987 }, auto_pay_window: { start: '09:12', end: '17:34' } }
    : path.endsWith('/approval-preview') ? { gate_reasons: [{ code: 'OUTSIDE_TIME_WINDOW', detail: 'internal' }] }
    : path === '/m/platform-limits' ? { auto_pay_per_invoice_vnd: 800, auto_pay_per_day_vnd: 1500 }
    : path.startsWith('/m/vendors') ? { items: [], next_cursor: null }
    : []))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AutoPayExplanation invoiceId="arbitrary" vendorId="v" amount={500} /></QueryClientProvider>)
  return fetch
}
it('explains ask-first from the signed policy and preserves Gate reasons', async () => {
  const fetch = show('ask_first')
  expect(await screen.findByText(/Quy tắc đã ký yêu cầu hỏi chủ chuỗi/)).toBeVisible()
  expect(await screen.findByText('Ngoài khung giờ được phép chi.')).toBeVisible()
  expect(fetch.mock.calls.every(([path]) => !path.includes(':approve'))).toBe(true)
  expect(screen.queryByText('internal')).toBeNull()
})
it('uses arbitrary mandate amounts, vendor selection and time window without inventing daily usage', async () => {
  show('auto_pay')
  expect(await screen.findByText(/chưa được chọn vào danh sách tự chi/)).toBeVisible()
  expect(await screen.findByText(/vượt hạn mức mỗi hóa đơn.*321/)).toBeVisible()
  expect(screen.getByText(/987.*09:12–17:34/)).toBeVisible()
})
it('gives store managers owner guidance without starting unauthorized policy reads', () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'manager', name: 'Quản lý', role: 'store_manager', store_ids: [] } })
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><AutoPayExplanation invoiceId="any" amount={123} /></QueryClientProvider>)
  expect(screen.getByText(/Hãy nhờ chủ chuỗi xem điều kiện còn thiếu/)).toBeVisible()
  expect(screen.queryByText(/Đang đọc điều kiện tự chi/)).toBeNull()
  expect(fetch).not.toHaveBeenCalled()
})
