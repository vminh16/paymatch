import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BotMemory, BotMemoryDetail, MemoryProposal } from '../api/memory'
import { clearSession, saveSession } from '../lib/session'
import { fakeFetch } from '../test/api-fixtures'
import { BotMemoryPane } from './BotMemoryPane'
import { RightPane } from './RightPane'

const MEMORY_ITEM: BotMemory = {
  memory_id: 'mem_01M88MEM000000000000000001',
  bot_id: 'procurement',
  subject_type: 'vendor',
  subject_id: 'ven_01M88CGAPGH0KRTMDHYVB4JF3C',
  subject_name: 'Công ty Sữa Mẫu',
  content: 'NCC sữa thường giao thiếu khoảng 5% vào cuối tuần.',
  provenance: 'trusted',
  source_kind: 'merchant_note',
  source_finding_id: null,
  source_proposal_id: null,
  source_evidence_refs: [],
  status: 'active',
  version: 1,
  etag: '"mem_01M88MEM000000000000000001:v1"',
  supersedes_memory_id: null,
  superseded_by_memory_id: null,
  created_by: 'usr_owner',
  created_by_name: 'Nguyễn Thị Lan',
  approved_by: 'usr_owner',
  approved_by_name: 'Nguyễn Thị Lan',
  approved_at: '2026-11-26T09:00:00+07:00',
  updated_by: 'usr_owner',
  updated_by_name: 'Nguyễn Thị Lan',
  revoked_by: null,
  revoked_by_name: null,
  revoked_at: null,
  revoke_reason: null,
  expires_at: '2027-05-25T09:00:00+07:00',
  created_at: '2026-11-26T09:00:00+07:00',
  updated_at: '2026-11-26T09:00:00+07:00',
}

const MEMORY_DETAIL: BotMemoryDetail = {
  ...MEMORY_ITEM,
  revisions: [
    {
      revision_id: 'mrv_01M88MRV000000000000000001',
      memory_id: MEMORY_ITEM.memory_id,
      version: 1,
      action: 'created',
      content: MEMORY_ITEM.content,
      expires_at: MEMORY_ITEM.expires_at,
      actor_id: 'usr_owner',
      actor_name: 'Nguyễn Thị Lan',
      note: null,
      created_at: MEMORY_ITEM.created_at,
    },
  ],
}

const PROPOSAL_ITEM: MemoryProposal = {
  proposal_id: 'mpr_01M88MPR000000000000000001',
  bot_id: 'procurement',
  subject_type: 'vendor',
  subject_id: 'ven_01M88CGAPGH0KRTMDHYVB4JF3C',
  subject_name: 'Công ty Sữa Mẫu',
  content: 'Đề xuất kiểm quy cách thùng mới từ tháng 12.',
  provenance: 'untrusted',
  source_kind: 'finding_proposal',
  source_finding_id: 'fnd_01M88FND000000000000000001',
  source_job_id: null,
  source_attempt: null,
  source_evidence_refs: [{ label: 'Hóa đơn 1C26TAA-0001', where: 'Dòng 2' }],
  supersedes_memory_id: null,
  proposed_ttl_days: 90,
  status: 'pending',
  version: 1,
  etag: '"mpr_01M88MPR000000000000000001:v1"',
  proposed_by_type: 'bot',
  proposed_by_id: 'procurement',
  proposed_by_name: 'Mua hàng',
  reviewed_by: null,
  reviewed_by_name: null,
  reviewed_at: null,
  decision_note: null,
  approved_memory_id: null,
  expires_at: '2026-12-26T09:00:00+07:00',
  created_at: '2026-11-26T09:00:00+07:00',
  updated_at: '2026-11-26T09:00:00+07:00',
}

function setRole(role: 'owner' | 'accountant' | 'store_manager') {
  saveSession({
    session_jwt: `jwt-${role}`,
    expires_at: '2099-01-01T00:00:00Z',
    user: { user_id: `usr_${role}`, name: role === 'owner' ? 'Nguyễn Thị Lan' : 'Trần Minh Quân', role, store_ids: ['sto_1'] },
  })
}

function mockJson(data: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } }))
}

function renderPane(botId = 'procurement') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <BotMemoryPane botId={botId} onSelectBot={vi.fn()} />
    </QueryClientProvider>,
  )
}

beforeEach(() => clearSession())
afterEach(() => {
  vi.unstubAllGlobals()
  clearSession()
})

describe('BotMemoryPane', () => {
  it('hides management controls when MEMORY_ENABLED feature flag is off', async () => {
    setRole('owner')
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url === '/m/me') {
        return mockJson({
          user_id: 'usr_owner',
          name: 'Nguyễn Thị Lan',
          role: 'owner',
          store_ids: [],
          tenant: { tenant_id: 'ten_1', name: 'Quán Mẫu', tax_id: '0301234567' },
          permissions: ['invoices:read'],
        })
      }
      return fakeFetch(url, init)
    }))
    renderPane()
    expect(await screen.findByText('Tính năng quản trị ghi nhớ của bot hiện đang tắt.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Thêm ghi nhớ trực tiếp' })).toBeNull()
  })

  it('blocks store_manager from RightPane bot_memory view', () => {
    setRole('store_manager')
    vi.stubGlobal('fetch', vi.fn(fakeFetch))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { container } = render(
      <QueryClientProvider client={qc}>
        <RightPane
          pane={{ kind: 'bot_memory', botId: 'procurement' }}
          userName="Quản lý"
          onClose={vi.fn()}
          onPane={vi.fn()}
          onChat={vi.fn()}
        />
      </QueryClientProvider>,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('shows provenance, status, revisions and owner actions (edit with If-Match, approve proposal)', async () => {
    setRole('owner')
    const calls: { url: string; method: string; headers: Record<string, string> }[] = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>
      calls.push({ url, method: init?.method ?? 'GET', headers })
      if (url === '/m/me') {
        return mockJson({
          user_id: 'usr_owner',
          name: 'Nguyễn Thị Lan',
          role: 'owner',
          store_ids: [],
          tenant: { tenant_id: 'ten_1', name: 'Quán Mẫu', tax_id: '0301234567' },
          permissions: ['bot_memories:read', 'bot_memories:write', 'bot_memories:approve', 'bot_memories:propose'],
        })
      }
      if (url.startsWith('/m/bots/procurement/memories?')) return mockJson({ items: [MEMORY_ITEM], next_cursor: null })
      if (url === `/m/bots/procurement/memories/${MEMORY_ITEM.memory_id}` && (!init?.method || init.method === 'GET')) {
        return mockJson(MEMORY_DETAIL)
      }
      if (url === `/m/bots/procurement/memories/${MEMORY_ITEM.memory_id}` && init?.method === 'PATCH') {
        return mockJson({ ...MEMORY_DETAIL, version: 2, content: 'Đã chỉnh sửa nội dung', etag: `"${MEMORY_ITEM.memory_id}:v2"` })
      }
      if (url.startsWith('/m/bots/procurement/memory-proposals?')) return mockJson({ items: [PROPOSAL_ITEM], next_cursor: null })
      if (url === `/m/bots/procurement/memory-proposals/${PROPOSAL_ITEM.proposal_id}:approve`) {
        return mockJson({ proposal: { ...PROPOSAL_ITEM, status: 'approved', version: 2 }, memory: MEMORY_ITEM })
      }
      return fakeFetch(url, init)
    }))

    renderPane()
    expect(await screen.findByText(MEMORY_ITEM.content)).toBeInTheDocument()
    expect(screen.getByText('Nguồn tin cậy')).toBeInTheDocument()
    expect(screen.getByText('Ghi chú chủ chuỗi')).toBeInTheDocument()
    expect(screen.getByText('Công ty Sữa Mẫu')).toBeInTheDocument()
    // No raw memory_id or raw enum strings displayed
    expect(screen.queryByText(MEMORY_ITEM.memory_id)).toBeNull()
    expect(screen.queryByText('merchant_note')).toBeNull()

    // View revisions
    fireEvent.click(screen.getByRole('button', { name: 'Lịch sử phiên bản' }))
    expect(await screen.findByText(/Phiên bản 1 · Tạo mới/)).toBeInTheDocument()

    // Edit sends If-Match and Idempotency-Key
    fireEvent.click(screen.getByRole('button', { name: 'Sửa' }))
    fireEvent.change(screen.getByLabelText('Nội dung chỉnh sửa'), { target: { value: 'Đã chỉnh sửa nội dung' } })
    fireEvent.click(screen.getByRole('button', { name: 'Lưu chỉnh sửa' }))
    await waitFor(() => {
      const patch = calls.find((c) => c.method === 'PATCH')
      expect(patch).toBeDefined()
      expect(patch!.headers['If-Match']).toBe(MEMORY_ITEM.etag)
      expect(patch!.headers['Idempotency-Key']).toBeTruthy()
    })

    // Switch to Proposals tab and approve proposal
    fireEvent.click(screen.getByRole('tab', { name: 'Đề xuất chờ duyệt' }))
    expect(await screen.findByText(PROPOSAL_ITEM.content)).toBeInTheDocument()
    expect(screen.getByText('Nguồn cần kiểm chứng')).toBeInTheDocument()
    expect(screen.getByText('Đề xuất từ kết quả điều tra')).toBeInTheDocument()
    expect(screen.getByText(/Hóa đơn 1C26TAA-0001/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Duyệt đề xuất' }))
    await waitFor(() => {
      const approve = calls.find((c) => c.url.endsWith(':approve'))
      expect(approve).toBeDefined()
      expect(approve!.headers['If-Match']).toBe(PROPOSAL_ITEM.etag)
      expect(approve!.headers['Idempotency-Key']).toBeTruthy()
    })
  })

  it('restricts accountant to propose + read only (no direct create, edit, revoke, approve or reject)', async () => {
    setRole('accountant')
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (url === '/m/me') {
        return mockJson({
          user_id: 'usr_accountant',
          name: 'Trần Minh Quân',
          role: 'accountant',
          store_ids: [],
          tenant: { tenant_id: 'ten_1', name: 'Quán Mẫu', tax_id: '0301234567' },
          permissions: ['bot_memories:read', 'bot_memories:propose'],
        })
      }
      if (url.startsWith('/m/bots/procurement/memories?')) return mockJson({ items: [MEMORY_ITEM], next_cursor: null })
      if (url.startsWith('/m/bots/procurement/memory-proposals?')) return mockJson({ items: [PROPOSAL_ITEM], next_cursor: null })
      return fakeFetch(url, init)
    }))

    renderPane()
    expect(await screen.findByText(MEMORY_ITEM.content)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tạo đề xuất ghi nhớ' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Thêm ghi nhớ trực tiếp' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Sửa' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Thu hồi' })).toBeNull()

    fireEvent.click(screen.getByRole('tab', { name: 'Đề xuất chờ duyệt' }))
    expect(await screen.findByText(PROPOSAL_ITEM.content)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Duyệt đề xuất' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Từ chối' })).toBeNull()
  })

  it('handles loading, error with retry, and reuses Idempotency-Key on uncertain write failure', async () => {
    setRole('owner')
    let listAttempts = 0
    const postKeys: string[] = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>
      if (url === '/m/me') {
        return mockJson({
          user_id: 'usr_owner',
          name: 'Nguyễn Thị Lan',
          role: 'owner',
          store_ids: [],
          tenant: { tenant_id: 'ten_1', name: 'Quán Mẫu', tax_id: '0301234567' },
          permissions: ['bot_memories:read', 'bot_memories:write', 'bot_memories:approve', 'bot_memories:propose'],
        })
      }
      if (url.startsWith('/m/bots/procurement/memories?')) {
        listAttempts += 1
        if (listAttempts === 1) return mockJson({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Lỗi tạm thời' }, 503)
        return mockJson({ items: [], next_cursor: null })
      }
      if (url === '/m/bots/procurement/memories' && init?.method === 'POST') {
        postKeys.push(headers['Idempotency-Key'])
        if (postKeys.length === 1) return mockJson({ detail: 'Server error' }, 500)
        return mockJson(MEMORY_ITEM, 201)
      }
      if (url.startsWith('/m/vendors')) {
        return mockJson({
          items: [{ vendor_id: 'ven_01M88CGAPGH0KRTMDHYVB4JF3C', name: 'Công ty Sữa Mẫu', tax_id: '0309998888', account_status: 'verified' }],
          next_cursor: null,
        })
      }
      return fakeFetch(url, init)
    }))

    renderPane()
    // First load fails: error + retry shown, never shows empty message on error
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText('Chưa có ghi nhớ nào trong mục này.')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Tải lại dữ liệu' }))
    expect(await screen.findByText('Chưa có ghi nhớ nào trong mục này.')).toBeInTheDocument()

    // Uncertain write (500) preserves exact Idempotency-Key across retry
    fireEvent.click(screen.getByRole('button', { name: 'Thêm ghi nhớ trực tiếp' }))
    const select = await screen.findByLabelText('Chọn nhà cung cấp')
    fireEvent.change(select, { target: { value: 'ven_01M88CGAPGH0KRTMDHYVB4JF3C' } })
    fireEvent.change(screen.getByLabelText('Nội dung ghi nhớ'), { target: { value: 'Ghi chú kiểm tra idempotency' } })
    fireEvent.click(screen.getByRole('button', { name: 'Lưu ghi nhớ' }))
    expect(await screen.findByText(/dùng cùng mã yêu cầu, không tạo trùng/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Lưu ghi nhớ' }))
    await waitFor(() => expect(postKeys).toHaveLength(2))
    expect(postKeys[0]).toBe(postKeys[1])
  })
})
