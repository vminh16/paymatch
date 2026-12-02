import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App'
import { allowedPage } from '../Shell'
import type { ConsoleJobSummary, ConsoleJobTrace, StaffProfile } from '../api/types'

const OPERATOR: StaffProfile = {
  staff_id: 'stf_01M88AJW8RJ1TCEHH0JBCXPD34',
  name: 'Trần Minh Quân',
  roles: ['risk_analyst', 'support_agent', 'platform_admin'],
}
const LEAD: StaffProfile = {
  staff_id: 'stf_01M88EBE6FT3ENPT0SZY0RRS6H',
  name: 'Lê Bảo Ngọc',
  roles: ['risk_lead'],
}

const JOB_MULTI = 'job_01M882G20CAMSQWE8SVGP02RHD'
const JOB_LEGACY = 'job_01M882G20CAMSQWE8SVGP02RHE'
const TREF = 'tref_0123456789abcdef'
const PROMPT_HASH = `sha256:${'a'.repeat(64)}`

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_JOBS: ConsoleJobSummary[] = [
  {
    job_id: JOB_MULTI,
    trace_id: '4bf92f3577b34da6a3ce929d0e0e4736',
    task_type: 'investigate_invoice',
    status: 'completed',
    tenant_ref: TREF,
    current_attempt: 2,
    attempt_count: 2,
    bot_ids: ['procurement', 'fraud-control'],
    denied_count: 2,
    error_code: null,
    has_missing_logs: true,
    legacy_data: false,
    created_at: '2026-11-26T08:25:00+07:00',
    started_at: '2026-11-26T08:25:01+07:00',
    completed_at: '2026-11-26T08:25:15+07:00',
    duration_ms: 14000,
  },
  {
    job_id: JOB_LEGACY,
    trace_id: JOB_LEGACY,
    task_type: 'question',
    status: 'completed',
    tenant_ref: TREF,
    current_attempt: 1,
    attempt_count: 1,
    bot_ids: ['procurement'],
    denied_count: 0,
    error_code: null,
    has_missing_logs: true,
    legacy_data: true,
    created_at: '2026-11-25T10:00:00+07:00',
    started_at: '2026-11-25T10:00:01+07:00',
    completed_at: '2026-11-25T10:00:05+07:00',
    duration_ms: 4000,
  },
]

const TRACE_MULTI: ConsoleJobTrace = {
  job_id: JOB_MULTI,
  trace_id: '4bf92f3577b34da6a3ce929d0e0e4736',
  task_type: 'investigate_invoice',
  status: 'completed',
  tenant_ref: TREF,
  current_attempt: 2,
  created_at: '2026-11-26T08:25:00+07:00',
  started_at: '2026-11-26T08:25:01+07:00',
  completed_at: '2026-11-26T08:25:15+07:00',
  has_missing_logs: true,
  legacy_data: false,
  spans: [],
  tool_calls: [],
  attempts: [
    {
      attempt: 1,
      worker_id: 'agent-worker-01',
      status: 'superseded',
      started_at: '2026-11-26T08:25:01+07:00',
      ended_at: '2026-11-26T08:25:06+07:00',
      lease_expires_at: '2026-11-26T08:25:04+07:00',
      duration_ms: 5000,
      error_code: 'LEASE_LOST',
      model: 'gpt-6-luna',
      required_bot_ids: ['procurement'],
      skipped_bots: [],
      bots: [
        {
          bot_id: 'procurement',
          bot_version: 2,
          prompt_hash: PROMPT_HASH,
          skills_used: [{ skill_id: 'procurement_checklist', version: 1 }],
          model: 'gpt-6-luna',
          status: 'incomplete',
          error_code: null,
          started_at: '2026-11-26T08:25:02+07:00',
          ended_at: null,
          duration_ms: null,
        },
      ],
      has_missing_logs: true,
      missing_reasons: ['lease_lost', 'incomplete_span'],
      spans: [
        {
          span_id: 'spn_bot_att1',
          parent_span_id: null,
          kind: 'bot',
          name: 'bot.run',
          source: 'runtime',
          bot_id: 'procurement',
          bot_version: 2,
          tool_id: null,
          tool_call_id: null,
          correlation_id: 'spn_bot_att1',
          model: 'gpt-6-luna',
          prompt_hash: PROMPT_HASH,
          skills_used: [{ skill_id: 'procurement_checklist', version: 1 }],
          started_at: '2026-11-26T08:25:02+07:00',
          ended_at: null,
          duration_ms: null,
          status: 'incomplete',
          error_code: null,
          provenance: null,
          missing_end: true,
        },
      ],
      tool_calls: [],
      denied_tool_calls: [
        {
          event_id: 'tev_lease_1',
          tool_id: 'price_check',
          bot_id: 'procurement',
          bot_version: 2,
          source: 'core_gateway',
          status: 'denied',
          error_code: 'LEASE_LOST',
          at: '2026-11-26T08:25:07+07:00',
          duration_ms: 3,
          parent_span_id: 'spn_bot_att1',
          correlation_id: 'spn_tc_old',
        },
      ],
      timeline_total: 2,
      timeline_offset: 0,
      timeline_limit: 100,
      has_more_timeline: false,
    },
    {
      attempt: 2,
      worker_id: 'agent-worker-02',
      status: 'completed',
      started_at: '2026-11-26T08:25:07+07:00',
      ended_at: '2026-11-26T08:25:15+07:00',
      lease_expires_at: '2026-11-26T08:27:07+07:00',
      duration_ms: 8000,
      error_code: null,
      model: 'gpt-6-luna',
      required_bot_ids: ['procurement'],
      skipped_bots: [],
      bots: [
        {
          bot_id: 'procurement',
          bot_version: 2,
          prompt_hash: PROMPT_HASH,
          skills_used: [{ skill_id: 'procurement_checklist', version: 1 }],
          model: 'gpt-6-luna',
          status: 'ok',
          error_code: null,
          started_at: '2026-11-26T08:25:08+07:00',
          ended_at: '2026-11-26T08:25:13+07:00',
          duration_ms: 5000,
        },
      ],
      has_missing_logs: false,
      missing_reasons: [],
      spans: [
        {
          span_id: 'spn_sup_2',
          parent_span_id: null,
          kind: 'supervisor',
          name: 'supervisor.run',
          source: 'runtime',
          bot_id: 'chief-accountant',
          bot_version: null,
          tool_id: null,
          tool_call_id: null,
          correlation_id: 'spn_sup_2',
          model: 'gpt-6-luna',
          prompt_hash: PROMPT_HASH,
          skills_used: [],
          started_at: '2026-11-26T08:25:07+07:00',
          ended_at: '2026-11-26T08:25:15+07:00',
          duration_ms: 8000,
          status: 'ok',
          error_code: null,
          provenance: null,
          missing_end: false,
        },
        {
          span_id: 'spn_bot_2',
          parent_span_id: 'spn_sup_2',
          kind: 'bot',
          name: 'bot.run',
          source: 'runtime',
          bot_id: 'procurement',
          bot_version: 2,
          tool_id: null,
          tool_call_id: null,
          correlation_id: 'spn_bot_2',
          model: 'gpt-6-luna',
          prompt_hash: PROMPT_HASH,
          skills_used: [{ skill_id: 'procurement_checklist', version: 1 }],
          started_at: '2026-11-26T08:25:08+07:00',
          ended_at: '2026-11-26T08:25:13+07:00',
          duration_ms: 5000,
          status: 'ok',
          error_code: null,
          provenance: null,
          missing_end: false,
        },
      ],
      tool_calls: [
        {
          tool_call_id: 'tcl_01M881V688YK0A46F0RNNJENR1',
          tool_id: 'price_check',
          bot_id: 'procurement',
          bot_version: 2,
          provenance: 'trusted',
          status: 'ok',
          error_code: null,
          started_at: '2026-11-26T08:25:09+07:00',
          ended_at: '2026-11-26T08:25:09+07:00',
          duration_ms: 140,
          parent_span_id: 'spn_bot_2',
          correlation_id: 'spn_tc_2',
          source: 'core_evidence',
        },
      ],
      denied_tool_calls: [
        {
          event_id: 'tev_local_unknown',
          tool_id: '__unknown_tool__',
          bot_id: 'procurement',
          bot_version: 2,
          source: 'runtime_local',
          status: 'denied',
          error_code: 'TOOL_NOT_GRANTED_LOCAL',
          at: '2026-11-26T08:25:10+07:00',
          duration_ms: 0,
          parent_span_id: 'spn_bot_2',
          correlation_id: 'spn_deny_1',
        },
      ],
      timeline_total: 2,
      timeline_offset: 0,
      timeline_limit: 100,
      has_more_timeline: false,
    },
  ],
}

const TRACE_LEGACY: ConsoleJobTrace = {
  job_id: JOB_LEGACY,
  trace_id: JOB_LEGACY,
  task_type: 'question',
  status: 'completed',
  tenant_ref: TREF,
  current_attempt: 1,
  created_at: '2026-11-25T10:00:00+07:00',
  started_at: '2026-11-25T10:00:01+07:00',
  completed_at: '2026-11-25T10:00:05+07:00',
  has_missing_logs: true,
  legacy_data: true,
  spans: [],
  tool_calls: [],
  attempts: [
    {
      attempt: 1,
      worker_id: null,
      status: 'legacy',
      started_at: '2026-11-25T10:00:01+07:00',
      ended_at: '2026-11-25T10:00:05+07:00',
      lease_expires_at: null,
      duration_ms: null,
      error_code: null,
      model: null,
      required_bot_ids: [],
      skipped_bots: [],
      bots: [],
      has_missing_logs: true,
      missing_reasons: ['legacy_no_trace_rows'],
      spans: [],
      tool_calls: [
        {
          tool_call_id: 'tcl_01M881V688YK0A46F0RNNJENR2',
          tool_id: 'invoices',
          bot_id: 'procurement',
          bot_version: null,
          provenance: 'untrusted',
          status: 'ok',
          error_code: null,
          started_at: '2026-11-25T10:00:02+07:00',
          ended_at: '2026-11-25T10:00:02+07:00',
          duration_ms: null,
          parent_span_id: null,
          correlation_id: null,
          source: 'core_evidence',
        },
      ],
      denied_tool_calls: [],
      timeline_total: 1,
      timeline_offset: 0,
      timeline_limit: 100,
      has_more_timeline: false,
    },
  ],
}

function makeTraceFetch(opts: { failJobsOnSecondCall?: boolean; emptyJobs?: boolean } = {}) {
  let jobsCalls = 0
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input.toString()
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = init?.body ? JSON.parse(String(init.body)) : null

    if (method === 'POST' && url === '/sim/identity/staff-tokens') {
      return jsonResp({ sso_token: `sso-${body.staff_id}` })
    }
    if (method === 'POST' && url === '/console/auth/session') {
      const staff = body.sso_token === `sso-${OPERATOR.staff_id}` ? OPERATOR : LEAD
      return jsonResp({
        staff_jwt: staff.staff_id === OPERATOR.staff_id ? 'jwt-pa' : 'jwt-rl',
        expires_at: new Date(Date.now() + 3600_000).toISOString(),
        staff,
      })
    }
    if (method === 'GET' && url === '/console/me') {
      const headers = new Headers(init?.headers)
      return jsonResp(headers.get('Authorization') === 'Bearer jwt-pa' ? OPERATOR : LEAD)
    }
    if (method === 'GET' && (url.startsWith('/console/alerts') || url.startsWith('/console/cases') || url.startsWith('/console/cross-alerts') || url.startsWith('/console/kill-switches'))) {
      return jsonResp({ items: [], next_cursor: null })
    }
    if (method === 'GET' && url.startsWith('/console/jobs?')) {
      jobsCalls += 1
      if (opts.failJobsOnSecondCall && jobsCalls === 2) {
        return jsonResp({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Tạm thời không tải được danh sách job.' }, 503)
      }
      if (opts.emptyJobs) {
        return jsonResp({ items: [], next_cursor: null })
      }
      return jsonResp({ items: SAMPLE_JOBS, next_cursor: null })
    }
    if (method === 'GET' && url.startsWith(`/console/jobs/${JOB_MULTI}/trace`)) {
      return jsonResp(TRACE_MULTI)
    }
    if (method === 'GET' && url.startsWith(`/console/jobs/${JOB_LEGACY}/trace`)) {
      return jsonResp(TRACE_LEGACY)
    }
    return jsonResp({ code: 'NOT_FOUND', detail: 'Không tìm thấy job tương ứng.' }, 404)
  })
  return { fetchMock }
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('Phase 2 A2 read-only Console traces UI', () => {
  it('enforces PA/RL role visibility and keeps grant/bot/incident pages hidden', () => {
    expect(allowedPage(['platform_admin'], 'traces')).toBe(true)
    expect(allowedPage(['risk_lead'], 'traces')).toBe(true)
    expect(allowedPage(['risk_analyst'], 'traces')).toBe(false)
    expect(allowedPage(['support_agent'], 'traces')).toBe(false)
    expect(allowedPage(['risk_analyst', 'support_agent'], 'traces')).toBe(false)
  })

  it('loads job list, preserves visible data on refresh error with retry, and opens multi-attempt trace detail', async () => {
    const { fetchMock } = makeTraceFetch({ failJobsOnSecondCall: true })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: `Đăng nhập là ${OPERATOR.name}` }))
    const nav = within(await screen.findByRole('navigation', { name: 'Console' }))

    // Nav shows Truy vết agent for PA, while keeping future pages hidden
    fireEvent.click(nav.getByRole('button', { name: /^Truy vết agent$/ }))

    const jobs = within(await screen.findByRole('table'))
    expect(jobs.getByText('Điều tra hóa đơn')).toBeInTheDocument()
    expect(jobs.getByText('Hỏi đáp trợ lý')).toBeInTheDocument()
    expect(screen.getByText('2 lượt chặn')).toBeInTheDocument()

    // Trigger refresh -> second call fails 503 -> error with retry appears AND previous rows stay visible
    fireEvent.click(screen.getByRole('button', { name: 'Làm mới' }))
    const upstreamError = 'Dịch vụ tạm thời chưa phản hồi, vui lòng thử lại.'
    expect(await screen.findByText(upstreamError)).toBeInTheDocument()
    expect(jobs.getByText('Điều tra hóa đơn')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
    await waitFor(() => expect(screen.queryByText(upstreamError)).toBeNull())

    // Open multi-attempt trace detail (defaults to latest attempt 2)
    fireEvent.click(jobs.getByText('Điều tra hóa đơn'))
    expect(await screen.findByText('Tóm tắt lượt 2')).toBeInTheDocument()
    expect(screen.getByText('Điều phối xử lý tác vụ')).toBeInTheDocument()
    expect(screen.getByText('So giá hợp đồng')).toBeInTheDocument()
    // Unknown tool renders fixed Vietnamese label
    expect(screen.getByText('Công cụ không xác định')).toBeInTheDocument()
    expect(screen.queryByText('__unknown_tool__')).toBeNull()
    expect(screen.getByText('Chặn cục bộ tại runtime')).toBeInTheDocument()
    // Strictly read-only: no grant/revoke buttons
    expect(screen.queryByRole('button', { name: /Cấp quyền|Thu hồi/i })).toBeNull()

    // Switch to attempt 1 (superseded / LEASE_LOST with incomplete span)
    fireEvent.click(screen.getByRole('tab', { name: /Lượt 1/ }))
    expect(await screen.findByText('Tóm tắt lượt 1')).toBeInTheDocument()
    expect(screen.getAllByText('Thiếu mốc kết thúc').length).toBeGreaterThan(0)
    expect(screen.getByText('Cổng công cụ Core')).toBeInTheDocument()
    expect(screen.getAllByText(/Mất quyền giữ việc/).length).toBeGreaterThan(0)
  })

  it('shows explicit legacy banner for pre-Phase-2 jobs and distinct empty state when list is empty', async () => {
    const { fetchMock } = makeTraceFetch()
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = render(<App />)
    fireEvent.click(screen.getByRole('button', { name: `Đăng nhập là ${LEAD.name}` }))
    const nav = within(await screen.findByRole('navigation', { name: 'Console' }))
    fireEvent.click(nav.getByRole('button', { name: /^Truy vết agent$/ }))

    const jobs = within(await screen.findByRole('table'))
    fireEvent.click(jobs.getByText('Hỏi đáp trợ lý'))
    expect(await screen.findByText('Dữ liệu cũ (trước Phase 2)')).toBeInTheDocument()
    expect(screen.getByText('Đọc hóa đơn')).toBeInTheDocument()
    unmount()

    // Empty state is distinct from loading/error
    sessionStorage.clear()
    vi.stubGlobal('fetch', makeTraceFetch({ emptyJobs: true }).fetchMock)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: `Đăng nhập là ${LEAD.name}` }))
    const nav2 = within(await screen.findByRole('navigation', { name: 'Console' }))
    fireEvent.click(nav2.getByRole('button', { name: /^Truy vết agent$/ }))
    expect(await screen.findByText('Không có job nào khớp điều kiện')).toBeInTheDocument()
  })
})
