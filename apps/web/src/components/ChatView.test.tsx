import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { saveSession } from '../lib/session'
import { decisionFetch, storeManagerFetch } from '../test/api-fixtures'
import { ChatView } from './ChatView'

afterEach(() => {
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

it('gives a store manager an investigation status in the chat card without a brief', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01T00:00:00Z', user: { user_id: 'usr_fixture', name: 'Demo', role: 'store_manager', store_ids: ['sto_q1'] } })
  const fetch = vi.fn(storeManagerFetch(decisionFetch({ detail: { status: 'investigating', brief: null }, actions: [] })))
  vi.stubGlobal('fetch', fetch)
  render(<QueryClientProvider client={new QueryClient()}><ChatView
    conversation={{
      conversation_id: 'con_fixture', user_id: 'usr_fixture', title: 'Hóa đơn',
      context: { invoice_id: 'inv_cups_0412' }, status: 'open', created_at: '', updated_at: '',
      messages: [{ message_id: 'msg_fixture', conversation_id: 'con_fixture', role: 'user', text: 'Kiểm tra hóa đơn', citations: [], unverified_values: [], tables: [], proposed_actions: [], job_id: null, created_at: '' }],
    }}
    bot="chief-accountant" sending={false} onSend={vi.fn()} onNew={vi.fn()} onAction={vi.fn()}
    onUpload={vi.fn()} onOpenInvoice={vi.fn()}
  /></QueryClientProvider>)
  const card = await screen.findByRole('article', { name: 'Hóa đơn trong cuộc trò chuyện' })
  expect(within(card).getByRole('status')).toHaveTextContent('Đang điều tra')
  expect(within(card).getByRole('button', { name: 'Mở chi tiết hóa đơn' })).toBeEnabled()
  expect(within(card).queryByRole('button', { name: /^Duyệt|Từ chối/ })).toBeNull()
  expect(fetch.mock.calls.some(([url]) => /findings|jobs/.test(url))).toBe(false)
})
