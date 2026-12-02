import { StrictMode } from 'react'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import type { StaffRole } from '../api/types'

const profile = (roles: StaffRole[]) => ({ staff_id: 'staff-test', name: 'Nhân viên thử nghiệm', roles })
function start(roles: StaffRole[], overrides: Record<string, () => Response | Promise<Response>> = {}) {
  const staff = profile(roles)
  sessionStorage.setItem('paymatch.console.session', JSON.stringify({ staff_jwt: 'staff-token', expires_at: '2099-01-01T00:00:00Z', staff }))
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    const key = url.pathname
    if (overrides[key]) return overrides[key]()
    const data: Record<string, unknown> = {
      '/console/me': staff,
      '/console/tenants': { items: [{ tenant_id: 'tenant-secret-a', name: 'Chuỗi Hoa', created_at: '2026-11-26T00:00:00Z', mandate_mode: 'ask_first' }], next_cursor: null },
      '/console/tenants/tenant-secret-a/stores': [{ store_id: 'store-secret-a', name: 'Quán Hoa Quận Một', address: 'Đường Hoa' }],
      '/console/tools': [{ tool_id: 'invoices', description: 'Đọc hóa đơn (trusted và untrusted).', granted_tenant_count: 2 }],
      '/console/tool-grants': { items: [{ grant_id: 'grant-secret', tenant_id: 'tenant-secret-a', tool_id: 'invoices', status: 'active', version: 1, created_at: '2026-11-26T00:00:00Z', required_bot_ids: [] }], next_cursor: null },
      '/console/bots': [{ bot_id: 'tax', name: 'Kiểm tra thuế', active_version: 1, enabled: true, archived: false, tenant_bot_count: null }],
      '/console/bots/tax/metrics': { window_days: 30, jobs: 2, findings_by_severity: { green: 1, yellow: 1, red: 0 }, timeout_rate: null, invalid_output_rate: null, false_alarm_rate: null },
      '/console/model-configs': [{ purpose: 'bot', primary_model: 'gpt-4.1-mini', fallback_model: 'gpt-4.1', max_tokens: 1000, timeout_s: 30 }],
      '/console/policies': { platform_limits: { auto_pay_per_invoice_vnd: 30000000, auto_pay_per_day_vnd: 50000000, updated_at: '2026-11-26T00:00:00Z' }, kill_switches: [] },
    }
    return Response.json(data[key] ?? { items: [], next_cursor: null })
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<StrictMode><App /></StrictMode>)
  return fetchMock
}

beforeEach(() => { sessionStorage.clear(); localStorage.clear() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it.each<StaffRole>(['risk_analyst', 'support_agent'])('hides platform from %s and preserves existing navigation', async (role) => {
  start([role])
  const nav = within(screen.getByRole('navigation', { name: 'Console' }))
  expect(nav.queryByRole('button', { name: 'Nền tảng' })).not.toBeInTheDocument()
  expect(nav.getByRole('button', { name: /^Ngắt khẩn cấp/ })).toBeInTheDocument()
  fireEvent.click(nav.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
  expect(await screen.findByRole('heading', { name: /Ngắt khẩn cấp/ })).toBeInTheDocument()
})

it.each<StaffRole>(['platform_admin', 'risk_lead'])('opens tenants and stores for %s after reload', async (role) => {
  const fetchMock = start([role])
  fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Nền tảng' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Chuỗi Hoa' }))
  expect(await screen.findByText('Quán Hoa Quận Một')).toBeInTheDocument()
  expect(screen.queryByText('tenant-secret-a')).not.toBeInTheDocument()
  expect(screen.queryByText('ask_first')).not.toBeInTheDocument()
  if (role === 'risk_lead') {
    expect(screen.queryByRole('button', { name: 'Công cụ' })).not.toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith('/console/tools'))).toBe(false)
  }
})

it('shows a read error and working retry without pretending the list is empty', async () => {
  let failed = true
  start(['risk_lead'], { '/console/tenants': () => failed ? Response.json({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Chưa tải được khách hàng.' }, { status: 503 }) : Response.json({ items: [], next_cursor: null }) })
  fireEvent.click(screen.getByRole('button', { name: 'Nền tảng' }))
  expect(await screen.findByText('Không tải được dữ liệu: Dịch vụ tạm thời chưa phản hồi, vui lòng thử lại.')).toBeInTheDocument()
  expect(screen.queryByText('Chưa có khách hàng.')).not.toBeInTheDocument()
  failed = false
  fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
  expect(await screen.findByText('Chưa có khách hàng.')).toBeInTheDocument()
})

it('reads tools, grants, bot quality, models and limits using Vietnamese labels', async () => {
  start(['platform_admin'])
  fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Nền tảng' }))
  fireEvent.click(screen.getByRole('button', { name: 'Công cụ' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Đọc hóa đơn' }))
  expect(await screen.findByText('Được sử dụng')).toBeInTheDocument()
  expect(screen.getByText('2 khách hàng được cấp quyền')).toBeInTheDocument()
  expect(screen.queryByText(/\b(untrusted|trusted|invoices|grant-secret)\b/)).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Trợ lý' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Kiểm tra thuế' }))
  expect(await screen.findByText('2 lượt xử lý có kết quả')).toBeInTheDocument()
  expect(screen.getAllByText(/: Chưa đủ dữ liệu$/)).toHaveLength(3)
  fireEvent.click(screen.getByRole('button', { name: 'Mô hình' }))
  expect(await screen.findByText('Mô hình chính: GPT 4.1 mini')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Trần nền tảng' }))
  expect(await screen.findByText('30.000.000đ')).toBeInTheDocument()
  expect(screen.getByText('50.000.000đ')).toBeInTheDocument()
})

it('keeps loading distinct from empty and ignores a late store response after switching sections', async () => {
  let resolveStores!: (response: Response) => void
  start(['risk_lead'], { '/console/tenants/tenant-secret-a/stores': () => new Promise((resolve) => { resolveStores = resolve }) })
  fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Nền tảng' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Chuỗi Hoa' }))
  expect(screen.getByRole('status')).toHaveTextContent('Đang tải dữ liệu…')
  expect(screen.queryByText('Khách hàng chưa có cửa hàng.')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Trần nền tảng' }))
  expect(await screen.findByText('30.000.000đ')).toBeInTheDocument()
  resolveStores(Response.json([{ store_id: 'late-id', name: 'Cửa hàng cũ', address: '' }]))
  expect(screen.queryByText('Cửa hàng cũ')).not.toBeInTheDocument()
})

it.each(['Công cụ', 'Trợ lý'])('selects the whole %s card and closes the adjacent detail', async (section) => {
  start(['platform_admin'])
  fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Nền tảng' }))
  fireEvent.click(screen.getByRole('button', { name: section }))
  const label = section === 'Công cụ' ? 'Đọc hóa đơn' : 'Kiểm tra thuế'
  const card = await screen.findByRole('button', { name: label })
  expect(card).toHaveAttribute('aria-expanded', 'false')
  // Clicking the summary, rather than just the name, opens the same card.
  fireEvent.click(within(card).getByText(section === 'Công cụ' ? /khách hàng được cấp quyền/ : /Phiên bản hoạt động/))
  expect(card).toHaveAttribute('aria-expanded', 'true')
  expect(card).toHaveAttribute('aria-pressed', 'true')
  const detail = screen.getByRole('region', { name: section === 'Công cụ' ? 'Khách hàng sử dụng Đọc hóa đơn' : 'Chất lượng Kiểm tra thuế' })
  expect(card.nextElementSibling).toBe(detail)
  expect(screen.queryByText('Chưa có dữ liệu đối chiếu mẫu trợ lý khách hàng')).not.toBeInTheDocument()
  fireEvent.click(within(detail).getByRole('button', { name: 'Đóng chi tiết' }))
  expect(card).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByRole('region')).not.toBeInTheDocument()
})

it('shows readable quality proportions and does not turn missing measurements into zero', async () => {
  start(['platform_admin'])
  fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Nền tảng' }))
  fireEvent.click(screen.getByRole('button', { name: 'Trợ lý' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Kiểm tra thuế' }))
  expect(await screen.findByRole('meter', { name: 'An toàn' })).toHaveAttribute('aria-valuenow', '50')
  expect(screen.getByRole('meter', { name: 'Cần xác minh' })).toHaveAttribute('aria-valuenow', '50')
  expect(screen.getByRole('meter', { name: 'Bị chặn' })).toHaveAttribute('aria-valuenow', '0')
  expect(screen.getAllByText(/chưa đủ dữ liệu/i)).toHaveLength(3)
})
