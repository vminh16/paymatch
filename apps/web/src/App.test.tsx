import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'

// Stand-in for sim-world identity + merchant-api auth, shaped like contracts/openapi.
const ACCOUNTS = [
  { user_id: 'usr_lan', name: 'Nguyễn Thị Lan', role: 'owner', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000001', password: 'demo1234' },
  { user_id: 'usr_trang', name: 'Trần Thu Trang', role: 'accountant', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000002', password: 'demo1234' },
  { user_id: 'usr_long', name: 'Vũ Thành Long', role: 'store_manager', tenant_name: 'Chuỗi Lá Xanh', phone: '0901000019', password: 'demo1234' },
]
const reply = (status: number, body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status }))
function fakeBackend(url: string, init?: RequestInit) {
  if (url === '/m/invoices:upload' && init?.method === 'POST' && init.body instanceof FormData) {
    return reply(202, { invoice_id: 'inv_uploaded', job_id: 'job_uploaded', status: 'investigating' })
  }
  const body = init?.body ? JSON.parse(String(init.body)) : {}
  if (url === '/sim/identity/demo-accounts') return reply(200, { accounts: ACCOUNTS })
  if (url === '/sim/identity/merchant-logins') {
    const a = ACCOUNTS.find((x) => x.phone === body.phone && x.password === body.password)
    return a ? reply(200, { momo_token: `mt.${a.user_id}` }) : reply(401, { code: 'UNAUTHENTICATED' })
  }
  if (url === '/m/auth/session') {
    const a = ACCOUNTS.find((x) => body.momo_token === `mt.${x.user_id}`)!
    return reply(201, { session_jwt: `jwt.${a.user_id}`, expires_at: '2999-01-01T00:00:00Z', user: { user_id: a.user_id, name: a.name, role: a.role, store_ids: [] } })
  }
  if (url === '/m/me') return reply(200, { tenant: { tenant_id: 'ten_x', name: 'CÔNG TY TNHH CHUỖI LÁ XANH', tax_id: '0999000001' } })
  return reply(404, { code: 'NOT_FOUND' })
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  vi.stubGlobal('fetch', vi.fn(fakeBackend))
})
afterEach(() => vi.unstubAllGlobals())

const renderApp = () => render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)

describe('account', () => {
  it('signs in, changes theme and accent in settings, then signs out', async () => {
    renderApp()
    fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
    expect(await screen.findByRole('navigation', { name: 'Điều hướng chính' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Cài đặt' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Tối' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Hồng' }))
    expect(document.documentElement).toHaveClass('dark')
    expect(document.documentElement.style.getPropertyValue('--color-accent')).toBe('#f27cbf')
    fireEvent.click(screen.getByRole('button', { name: 'Đóng cài đặt' }))

    fireEvent.click(screen.getByRole('button', { name: 'Tài khoản' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Đăng xuất' }))
    expect(await screen.findByRole('heading', { level: 1, name: /Check every invoice/i })).toBeInTheDocument()
    expect(sessionStorage.getItem('paymatch.session')).toBeNull()
  })
})

describe('landing', () => {
  it('is English by default and switches to Vietnamese', () => {
    renderApp()
    expect(document.documentElement.lang).toBe('en')
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Check every invoice')
    fireEvent.click(screen.getAllByRole('radio', { name: 'Tiếng Việt' })[0])
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Kiểm từng hóa đơn')
    expect(document.documentElement.lang).toBe('vi')
    expect(localStorage.getItem('paymatch.lang')).toBe('vi')
  })

  it('sign-in checks phone and password, offers sample accounts, and the console only as a separate app', async () => {
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Sign in to PayMatch' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Phone number'), { target: { value: '0901000002' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'nope' } })
    fireEvent.click(within(screen.getByRole('main')).getByRole('button', { name: /^Sign in$/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong phone number or password')
    expect(screen.getAllByRole('button', { name: /^Sign in as / })).toHaveLength(3)

    fireEvent.click(screen.getByRole('radio', { name: /MoMo console/ }))
    expect(screen.getByText(/not part of this build/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Back/ }))
    expect(await screen.findByRole('heading', { level: 1, name: /Check every invoice/ })).toBeInTheDocument()
  })

  it('the form signs in with a seeded phone and password', async () => {
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    fireEvent.change(await screen.findByLabelText('Phone number'), { target: { value: '0901000002' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'demo1234' } })
    fireEvent.click(within(screen.getByRole('main')).getByRole('button', { name: /^Sign in$/ }))
    expect(await screen.findByRole('navigation', { name: 'Điều hướng chính' })).toBeInTheDocument()
    expect(JSON.parse(sessionStorage.getItem('paymatch.session')!).user.role).toBe('accountant')
  })
})

it('opens a conversation with a note after the backend accepts the invoice', async () => {
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Thị Lan' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Tải hóa đơn XML' }))
  fireEvent.click(screen.getByRole('button', { name: /1C26TSV_00005511\.xml/ }))

  expect(await screen.findByText('Tải lên 1C26TSV_00005511.xml')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/m/invoices:upload', expect.objectContaining({
    body: expect.any(FormData),
    method: 'POST',
  }))
})

it.each(ACCOUNTS)('offers composer upload only when allowed for $role', async (account) => {
  renderApp()
  fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
  fireEvent.click(await screen.findByRole('button', { name: `Sign in as ${account.name}` }))
  await screen.findByRole('navigation', { name: 'Điều hướng chính' })
  expect(screen.getByRole('textbox', { name: /Nhắn/ })).toBeEnabled()
  if (account.role === 'store_manager') {
    expect(screen.queryByRole('button', { name: 'Tải hóa đơn XML' })).toBeNull()
    expect(screen.queryByText(/1C26TSV_00005511/)).toBeNull()
  } else {
    fireEvent.click(screen.getByRole('button', { name: 'Tải hóa đơn XML' }))
    expect(screen.getByRole('button', { name: /1C26TSV_00005511/ })).toBeEnabled()
  }
})

// The merchant app talks to /m and /sim only; console endpoints belong to the separate console app.
describe('boundary', () => {
  it('no merchant source file references the console API', () => {
    const files = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    expect(Object.keys(files).length).toBeGreaterThan(20)
    expect(Object.entries(files).filter(([, src]) => src.includes('/console/')).map(([f]) => f)).toEqual([])
  })
})
