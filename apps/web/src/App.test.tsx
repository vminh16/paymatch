import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import App from './App'

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

const renderApp = () => render(<QueryClientProvider client={new QueryClient()}><App /></QueryClientProvider>)

describe('account', () => {
  it('signs in, changes theme and accent in settings, then signs out', async () => {
    renderApp()
    fireEvent.click(screen.getAllByRole('button', { name: /Sign in to your store/ })[0])
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in as Nguyễn Ngọc Lan' }))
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
    expect(screen.getByRole('alert')).toHaveTextContent('Wrong phone number or password')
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

// The merchant app talks to /m and /sim only; console endpoints belong to the separate console app.
describe('boundary', () => {
  it('no merchant source file references the console API', () => {
    const files = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    expect(Object.keys(files).length).toBeGreaterThan(20)
    expect(Object.entries(files).filter(([, src]) => src.includes('/console/')).map(([f]) => f)).toEqual([])
  })
})
