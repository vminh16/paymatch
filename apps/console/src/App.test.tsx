import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { AlertDetail, CrossAlert, KillSwitch, StaffProfile } from './api/types'

const OPERATOR: StaffProfile = {
  staff_id: 'stf_01M88AJW8RJ1TCEHH0JBCXPD34',
  name: 'Trần Minh Quân',
  roles: ['risk_analyst', 'support_agent', 'platform_admin'],
}
const CHECKER: StaffProfile = {
  staff_id: 'stf_01M88EBE6FT3ENPT0SZY0RRS6H',
  name: 'Lê Bảo Ngọc',
  roles: ['risk_lead'],
}

const HASH = 'c7dfe487bab58ead104ced293dedb9d0c93415fb6d57829084a2f0caba57212a'

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeFakeFetch(opts: { failAlertsOnce?: boolean; failDismissOnce?: boolean } = {}) {
  let alerts: AlertDetail[] = [
    {
      alert_id: 'alr_01',
      indicator_ids: ['ind_01'],
      reason_codes: ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION'],
      source: 'finding',
      source_tenant_count: 2,
      status: 'open',
      assignee: null,
      assignee_name: null,
      dismiss_note: null,
      created_at: '2026-11-26T08:50:00+07:00',
      indicators: [
        {
          indicator_id: 'ind_01',
          kind: 'account_hash',
          value_hash: HASH,
          first_seen_at: '2026-11-26T08:50:00+07:00',
          flags_count: 2,
        },
      ],
      occurrences: [
        { tenant_ref: 'srf_anon_01', at: '2026-11-26T08:50:00+07:00', reason_codes: ['PERSONAL_ACCOUNT'] },
      ],
    },
  ]
  let crossAlerts: CrossAlert[] = []
  let killSwitches: KillSwitch[] = [
    {
      kill_switch_id: 'ksw_01',
      scope: 'auto_pay_global',
      target_id: null,
      target_label: 'toàn mạng',
      status: 'engaged',
      reason: 'Kiểm tra khẩn cấp',
      engaged_by: OPERATOR.staff_id,
      engaged_by_name: OPERATOR.name,
      engaged_at: '2026-11-26T09:00:00+07:00',
      released_by: null,
      released_by_name: null,
      released_at: null,
      release_requests: [
        {
          request_id: 'ksr_01',
          kill_switch_id: 'ksw_01',
          reason: 'Đã xử lý xong nguyên nhân',
          maker: OPERATOR.staff_id,
          maker_name: OPERATOR.name,
          checker: null,
          checker_name: null,
          decision_note: null,
          status: 'proposed',
          created_at: '2026-11-26T09:15:00+07:00',
          decided_at: null,
        },
      ],
    },
  ]

  let failAlerts = !!opts.failAlertsOnce
  let failDismiss = !!opts.failDismissOnce
  const dismissKeys: string[] = []
  const staffByToken: Record<string, StaffProfile> = {
    'jwt-op': OPERATOR,
    'jwt-lead': CHECKER,
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input.toString()
    const method = (init?.method ?? 'GET').toUpperCase()
    const headers = new Headers(init?.headers)
    const auth = headers.get('Authorization') ?? ''
    const token = auth.startsWith('Bearer ') ? auth.slice(7) : ''
    const me = staffByToken[token]
    const body = init?.body ? JSON.parse(String(init.body)) : null

    if (method === 'POST' && url === '/sim/identity/staff-tokens') {
      return jsonResp({ sso_token: `sso-${body.staff_id}` })
    }
    if (method === 'POST' && url === '/console/auth/session') {
      const st = body.sso_token === `sso-${OPERATOR.staff_id}` ? OPERATOR : CHECKER
      const jwt = st.staff_id === OPERATOR.staff_id ? 'jwt-op' : 'jwt-lead'
      return jsonResp({
        staff_jwt: jwt,
        expires_at: new Date(Date.now() + 3600_000).toISOString(),
        staff: st,
      })
    }
    if (method === 'GET' && url === '/console/me') {
      return me ? jsonResp(me) : jsonResp({ code: 'UNAUTHENTICATED', detail: 'Chưa đăng nhập' }, 401)
    }
    if (method === 'GET' && url.startsWith('/console/alerts?')) {
      if (failAlerts) {
        failAlerts = false
        return jsonResp({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Không tải được cảnh báo' }, 503)
      }
      return jsonResp({ items: alerts, next_cursor: null })
    }
    if (method === 'GET' && url === '/console/alerts/alr_01') {
      return jsonResp(alerts[0])
    }
    if (method === 'POST' && url === '/console/alerts/alr_01:dismiss') {
      const key = headers.get('Idempotency-Key') ?? ''
      dismissKeys.push(key)
      if (failDismiss) {
        failDismiss = false
        return jsonResp({ code: 'UPSTREAM_UNAVAILABLE', detail: 'Lỗi tạm thời' }, 503)
      }
      alerts = [{ ...alerts[0], status: 'dismissed', dismiss_note: body.note }]
      return jsonResp(alerts[0])
    }
    if (method === 'GET' && url.startsWith('/console/cross-alerts')) {
      return jsonResp({ items: crossAlerts, next_cursor: null })
    }
    if (method === 'POST' && url === '/console/cross-alerts') {
      const cxa: CrossAlert = {
        cross_alert_id: 'cxa_01',
        alert_id: body.alert_id,
        indicator_ids: body.indicator_ids,
        indicators: alerts[0].indicators,
        reason_codes: body.reason_codes,
        note: body.note,
        published_by: me.staff_id,
        published_by_name: me.name,
        status: 'published',
        affected_invoice_count: 1,
        published_at: '2026-11-26T09:05:00+07:00',
        withdrawn_at: null,
      }
      crossAlerts = [cxa]
      alerts = [{ ...alerts[0], status: 'escalated' }]
      return jsonResp(cxa, 201)
    }
    if (method === 'GET' && url.startsWith('/console/kill-switches')) {
      return jsonResp({ items: killSwitches, next_cursor: null })
    }
    if (method === 'POST' && url === '/console/kill-switch-release-requests/ksr_01:approve') {
      killSwitches = [
        {
          ...killSwitches[0],
          status: 'released',
          released_by: me.staff_id,
          released_by_name: me.name,
          released_at: '2026-11-26T09:20:00+07:00',
          release_requests: [{ ...killSwitches[0].release_requests![0], status: 'approved', checker: me.staff_id }],
        },
      ]
      return jsonResp(killSwitches[0])
    }

    return jsonResp({ code: 'NOT_FOUND', detail: `Unhandled ${method} ${url}` }, 404)
  })

  return { fetchMock, dismissKeys }
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

const signInAs = async (name: string) => {
  fireEvent.click(screen.getByRole('button', { name: `Đăng nhập là ${name}` }))
  return within(await screen.findByRole('navigation', { name: 'Console' }))
}

describe('console C1-C2 wired to real backend API', () => {
  it('offers the two demo accounts and hides deferred roadmap pages from navigation', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    expect(screen.getAllByRole('button', { name: /^Đăng nhập là / })).toHaveLength(2)

    const nav = await signInAs(OPERATOR.name)
    for (const pat of [/^Việc của tôi$/, /^Cảnh báo(\s+\d+)?$/, /^Cảnh báo chéo$/, /^Ngắt khẩn cấp(\s+\d+)?$/]) {
      expect(nav.getByRole('button', { name: pat })).toBeInTheDocument()
    }
    for (const hidden of ['Case', 'Tra bằng chứng', 'Nhật ký truy cập', 'Đội bot', 'Sự cố', 'Lỗi bot']) {
      expect(nav.queryByRole('button', { name: new RegExp(`^${hidden}`) })).toBeNull()
    }
  })

  it('operator waits for checker on own kill-switch release request; checker approves it', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = render(<App />)
    const navOp = await signInAs(OPERATOR.name)
    expect(await screen.findByText(/1 đề xuất của bạn đang chờ một trưởng nhóm khác duyệt/)).toBeInTheDocument()
    fireEvent.click(navOp.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
    expect(await screen.findByText('Chờ một trưởng nhóm khác duyệt')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Duyệt gỡ' })).toBeNull()
    unmount()

    sessionStorage.clear()
    render(<App />)
    const navLead = await signInAs(CHECKER.name)
    expect(await screen.findByText(/^Gỡ ngắt khẩn cấp:/)).toBeInTheDocument()
    fireEvent.click(navLead.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Duyệt gỡ' }))
    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận gỡ' }))
    await waitFor(() => {
      expect(screen.getByText(/Không có ngắt nào đang bật/)).toBeInTheDocument()
    })
  })

  it('loads anonymized alert detail and publishes a cross-alert', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    const nav = await signInAs(OPERATOR.name)
    fireEvent.click(nav.getByRole('button', { name: /^Cảnh báo(\s+\d+)?$/ }))

    expect(await screen.findByText('srf_anon_01')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Phát cảnh báo chéo' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: 'Tài khoản cá nhân có câu lệnh giấu' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Phát cảnh báo' }))

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull()
    })
    fireEvent.click(nav.getByRole('button', { name: /^Cảnh báo chéo/ }))
    expect(await screen.findByText('Tài khoản cá nhân có câu lệnh giấu')).toBeInTheDocument()
  })

  it('shows read error with retry and preserves input + Idempotency-Key on write retry', async () => {
    const { fetchMock, dismissKeys } = makeFakeFetch({ failAlertsOnce: true, failDismissOnce: true })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    const nav = await signInAs(OPERATOR.name)
    fireEvent.click(nav.getByRole('button', { name: /^Cảnh báo(\s+\d+)?$/ }))

    expect(await screen.findByRole('button', { name: 'Thử lại' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Thử lại' }))
    expect(await screen.findByText('srf_anon_01')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Bỏ qua' }))
    const dialog = screen.getByRole('dialog')
    const box = within(dialog).getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(box, { target: { value: 'Báo nhầm nội bộ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ qua' }))

    // First attempt returns 503: dialog stays open with input preserved
    await waitFor(() => expect(dismissKeys).toHaveLength(1))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(box.value).toBe('Báo nhầm nội bộ')

    // Retry sends the exact same Idempotency-Key and succeeds
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bỏ qua' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(dismissKeys).toHaveLength(2)
    expect(dismissKeys[0]).toBe(dismissKeys[1])
  })
})
