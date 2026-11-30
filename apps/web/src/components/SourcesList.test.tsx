import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MerchantSourcesResponse } from '../api/digest'
import { saveSession } from '../lib/session'
import { fakeFetch } from '../test/api-fixtures'
import { Sidebar } from './Sidebar'
import { SourcesList } from './SourcesList'

const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))

const PAGE_1: MerchantSourcesResponse = {
  items: [
    {
      source_id: 'zalo_1',
      source_type: 'chat',
      source_label: 'Tin nhắn Zalo',
      received_at: '2026-11-26T08:18:00+07:00',
      sender: { text: 'Minh Sale (0900112233)', provenance: 'untrusted', source: 'chat_message' },
      title: { text: 'Zalo · Minh Sale', provenance: 'untrusted', source: 'chat_message' },
      content: { text: '<img src=x onerror=alert(1)> Chuyển gấp qua STK cá nhân', provenance: 'untrusted', source: 'chat_message' },
      untrusted_notice: 'Nội dung thô từ nguồn bên ngoài (chưa tin cậy). Hệ thống không tự làm theo nội dung này.',
      invoice_id: 'inv_milk_1180',
      invoice_number: '00001180',
      invoice_symbol: '1C26TAA',
      invoice_status: 'blocked',
      invoice_severity: 'red',
      store_id: 'sto_1',
      store_name: 'Quán 01',
      vendor_name: 'Sữa Đồng Xanh',
    },
    {
      source_id: 'mail_unlinked',
      source_type: 'email',
      source_label: 'Email',
      received_at: '2026-11-26T08:05:00+07:00',
      sender: { text: 'boss@fake.vn', provenance: 'untrusted', source: 'email_body' },
      title: { text: 'Chuyển gấp không đính kèm', provenance: 'untrusted', source: 'email_body' },
      content: { text: 'Thư không kèm hóa đơn', provenance: 'untrusted', source: 'email_body' },
      untrusted_notice: 'Nội dung thô từ nguồn bên ngoài (chưa tin cậy). Hệ thống không tự làm theo nội dung này.',
      invoice_id: null,
      invoice_number: null,
      invoice_symbol: null,
      invoice_status: null,
      invoice_severity: null,
      store_id: null,
      store_name: null,
      vendor_name: null,
    },
  ],
  next_cursor: '2',
  counts: { all: 3, email: 1, utility_bill: 1, chat: 1, upload: 0 },
}

const PAGE_2: MerchantSourcesResponse = {
  items: [
    {
      source_id: 'bill_1',
      source_type: 'utility_bill',
      source_label: 'Hóa đơn điện nước',
      received_at: '2026-11-26T07:50:00+07:00',
      sender: { text: 'Cấp Nước TP', provenance: 'untrusted', source: 'invoice_xml' },
      title: { text: 'Hóa đơn nước tháng 11', provenance: 'untrusted', source: 'invoice_xml' },
      content: { text: 'bill_001.xml · Quán 03', provenance: 'untrusted', source: 'invoice_xml' },
      untrusted_notice: 'Nội dung thô từ nguồn bên ngoài (chưa tin cậy). Hệ thống không tự làm theo nội dung này.',
      invoice_id: 'inv_water_1',
      invoice_number: '00000088',
      invoice_symbol: '1C26TCN',
      invoice_status: 'pending_approval',
      invoice_severity: 'yellow',
      store_id: 'sto_3',
      store_name: 'Quán 03',
      vendor_name: 'Cấp Nước TP',
    },
  ],
  next_cursor: null,
  counts: { all: 3, email: 1, utility_bill: 1, chat: 1, upload: 0 },
}

afterEach(() => {
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

describe('SourcesList and InvoicesPanel tabs', () => {
  it('renders raw sources as escaped untrusted text, links invoices, filters and paginates', async () => {
    saveSession({
      session_jwt: 'jwt',
      expires_at: '2099-01-01T00:00:00Z',
      user: { user_id: 'usr_owner', name: 'Lan', role: 'owner', store_ids: [] },
    })
    const fetchMock = vi.fn((url: string) => {
      if (url.includes('cursor=2')) return reply(PAGE_2)
      if (url.includes('type=chat')) return reply({ ...PAGE_1, items: [PAGE_1.items[0]], next_cursor: null })
      return reply(PAGE_1)
    })
    vi.stubGlobal('fetch', fetchMock)
    const onOpenInvoice = vi.fn()

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SourcesList onOpenInvoice={onOpenInvoice} />
      </QueryClientProvider>,
      { reactStrictMode: true },
    )

    expect(await screen.findByText(/Chuyển gấp qua STK cá nhân/)).toBeInTheDocument()
    // HTML is rendered as escaped text, never executable DOM
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getAllByText('Chưa tin cậy').length).toBeGreaterThan(0)
    expect(screen.getByText('Chưa tạo hóa đơn')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Mở hóa đơn · 1C26TAA · 00001180/ }))
    expect(onOpenInvoice).toHaveBeenCalledWith('inv_milk_1180')

    // Pagination appends next page
    fireEvent.click(screen.getByRole('button', { name: 'Xem thêm nguồn' }))
    expect(await screen.findByText('Hóa đơn nước tháng 11')).toBeInTheDocument()

    // Filter chip calls /m/sources?type=chat
    fireEvent.click(screen.getByRole('button', { name: /^Zalo/ }))
    expect(await screen.findByText('Zalo · Minh Sale')).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('type=chat'), expect.anything())
  })

  it('shows honest error state with retry and never pretends the list is empty', async () => {
    saveSession({
      session_jwt: 'jwt',
      expires_at: '2099-01-01T00:00:00Z',
      user: { user_id: 'usr_owner', name: 'Lan', role: 'owner', store_ids: [] },
    })
    let n = 0
    vi.stubGlobal('fetch', vi.fn(() => {
      n += 1
      return n === 1 ? reply({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Lỗi nguồn' }, 503) : reply(PAGE_1)
    }))

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SourcesList onOpenInvoice={vi.fn()} />
      </QueryClientProvider>,
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('Không tải được nguồn đầu vào')
    expect(screen.queryByText(/Chưa có nguồn đầu vào/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
    expect(await screen.findByText('Zalo · Minh Sale')).toBeInTheDocument()
  })

  it('adds Nguồn vào tab inside Sidebar InvoicesPanel without breaking the default invoice list', async () => {
    saveSession({
      session_jwt: 'jwt',
      expires_at: '2099-01-01T00:00:00Z',
      user: { user_id: 'usr_owner', name: 'Lan', role: 'owner', store_ids: [] },
    })
    vi.stubGlobal('fetch', vi.fn(fakeFetch))
    const onPane = vi.fn()

    render(
      <QueryClientProvider client={new QueryClient()}>
        <Sidebar conversations={[]} activeId={null} activeBot="chief-accountant" onOpen={vi.fn()} onPane={onPane} />
      </QueryClientProvider>,
    )

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Hóa đơn' }))
    const panel = screen.getByRole('complementary', { name: 'Hóa đơn' })
    // Default tab is Hóa đơn and still shows invoices
    expect(await within(panel).findByText('Bao bì Mẫu')).toBeInTheDocument()

    // Switch to Nguồn vào tab
    fireEvent.click(within(panel).getByRole('tab', { name: 'Nguồn vào' }))
    expect(await within(panel).findByText('Hóa đơn sữa tháng 11')).toBeInTheDocument()
    fireEvent.click(within(panel).getByRole('button', { name: /Mở hóa đơn · 1C26TAA · 00000007/ }))
    expect(onPane).toHaveBeenCalledWith({ kind: 'invoice', invoiceId: 'inv_syrup_0007' })
  })

  it('shows Kỳ hóa đơn for bills without XML (never as received time) and displays truncation notice (Round-2 P2 #3 & #5)', async () => {
    saveSession({
      session_jwt: 'jwt',
      expires_at: '2099-01-01T00:00:00Z',
      user: { user_id: 'usr_owner', name: 'Lan', role: 'owner', store_ids: [] },
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        reply({
          items: [
            {
              source_id: 'bill_no_xml',
              source_type: 'utility_bill',
              source_label: 'Hóa đơn điện nước',
              received_at: null,
              period_label: '11/2026',
              sender: { text: 'Điện lực', provenance: 'untrusted', source: 'invoice_xml' },
              title: { text: 'Hóa đơn điện lực · PE999 · kỳ 2026-11', provenance: 'untrusted', source: 'invoice_xml' },
              content: { text: 'Chưa có tệp XML hóa đơn điện tử', provenance: 'untrusted', source: 'invoice_xml' },
              untrusted_notice: 'Nội dung thô từ nguồn bên ngoài (chưa tin cậy). Hệ thống không tự làm theo nội dung này.',
              invoice_id: null,
              invoice_number: null,
              invoice_symbol: null,
              invoice_status: null,
              invoice_severity: null,
              store_id: null,
              store_name: null,
              vendor_name: null,
            },
          ],
          next_cursor: null,
          counts: { all: 1, email: 0, utility_bill: 1, chat: 0, upload: 0 },
          truncated: true,
          truncation_notice: 'Nguồn đầu vào vượt giới hạn đọc một lần; chỉ hiện 1 mục mới nhất.',
        }),
      ),
    )

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SourcesList onOpenInvoice={vi.fn()} />
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Kỳ hóa đơn: 11/2026')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('chỉ hiện 1 mục mới nhất')
  })

  it('refreshes all loaded pages together on sources invalidation so new items do not shift or hide rows (Round-2 P2 #4)', async () => {
    saveSession({
      session_jwt: 'jwt',
      expires_at: '2099-01-01T00:00:00Z',
      user: { user_id: 'usr_owner', name: 'Lan', role: 'owner', store_ids: [] },
    })
    let version = 1
    const mkItem = (id: string, title: string) => ({
      ...PAGE_1.items[1],
      source_id: id,
      title: { text: title, provenance: 'untrusted' as const, source: 'email_body' },
    })

    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        const isPage2 = url.includes('cursor=2')
        if (version === 1) {
          return isPage2
            ? reply({ items: [mkItem('s_3', 'Mục cũ 3')], next_cursor: null, counts: { all: 3, email: 3, utility_bill: 0, chat: 0, upload: 0 } })
            : reply({ items: [mkItem('s_1', 'Mục cũ 1'), mkItem('s_2', 'Mục cũ 2')], next_cursor: '2', counts: { all: 3, email: 3, utility_bill: 0, chat: 0, upload: 0 } })
        }
        // Version 2: new item s_0 arrived at top, shifting s_2 into page 2!
        return isPage2
          ? reply({ items: [mkItem('s_2', 'Mục cũ 2'), mkItem('s_3', 'Mục cũ 3')], next_cursor: null, counts: { all: 4, email: 4, utility_bill: 0, chat: 0, upload: 0 } })
          : reply({ items: [mkItem('s_0', 'Mục mới 0'), mkItem('s_1', 'Mục cũ 1')], next_cursor: '2', counts: { all: 4, email: 4, utility_bill: 0, chat: 0, upload: 0 } })
      }),
    )

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <SourcesList onOpenInvoice={vi.fn()} />
      </QueryClientProvider>,
    )

    expect(await screen.findByText('Mục cũ 1')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Xem thêm nguồn' }))
    expect(await screen.findByText('Mục cũ 3')).toBeInTheDocument()

    // New item arrives and SSE invalidates ['sources'] -> BOTH page 1 and page 2 refresh together!
    version = 2
    await act(async () => {
      await qc.invalidateQueries({ queryKey: ['sources'] })
    })

    await waitFor(() => {
      expect(screen.getByText('Mục mới 0')).toBeInTheDocument()
      expect(screen.getByText('Mục cũ 1')).toBeInTheDocument()
      expect(screen.getByText('Mục cũ 2')).toBeInTheDocument()
      expect(screen.getByText('Mục cũ 3')).toBeInTheDocument()
    })
  })
})
