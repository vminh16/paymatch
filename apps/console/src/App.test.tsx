import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type {
  AccessLogEntry,
  AlertDetail,
  CaseDetail,
  CrossAlert,
  EvidenceChain,
  KillSwitch,
  StaffProfile,
} from './api/types'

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

function makeFakeFetch(
  opts: {
    failAlertsOnce?: boolean
    failDismissOnce?: boolean
    hangEngage?: Array<() => void>
    partialKilledAlert?: boolean
  } = {},
) {
  let alerts: AlertDetail[] = [
    {
      alert_id: 'alr_01',
      indicator_ids: opts.partialKilledAlert ? ['ind_01', 'ind_02'] : ['ind_01'],
      reason_codes: ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION'],
      source: 'finding',
      source_tenant_count: 2,
      status: 'open',
      assignee: null,
      assignee_name: null,
      dismiss_note: null,
      created_at: '2026-11-26T08:50:00+07:00',
      indicators: opts.partialKilledAlert
        ? [
            {
              indicator_id: 'ind_01',
              kind: 'account_hash',
              value_hash: HASH,
              first_seen_at: '2026-11-26T08:50:00+07:00',
              flags_count: 2,
            },
            {
              indicator_id: 'ind_02',
              kind: 'phone',
              value_hash: 'b'.repeat(64),
              first_seen_at: '2026-11-26T08:50:00+07:00',
              flags_count: 1,
            },
          ]
        : [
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
  let cases: CaseDetail[] = [
    {
      case_id: 'cas_01',
      alert_ids: ['alr_01'],
      status: 'open',
      summary: 'Điều tra tài khoản lừa đảo trên danh sách SIMO',
      created_by: OPERATOR.staff_id,
      created_by_name: OPERATOR.name,
      close_note: null,
      closed_by: null,
      closed_by_name: null,
      closed_at: null,
      created_at: '2026-11-26T09:10:00+07:00',
      pending_action_count: 1,
      pending_checker_count: 1,
      indicators: alerts[0].indicators,
      actions: [
        {
          action_id: 'cac_01',
          case_id: 'cas_01',
          type: 'propose_hard_block',
          payload: { indicator_ids: ['ind_01'], list_ref: 'SIMO-2026-888' },
          maker: OPERATOR.staff_id,
          maker_name: OPERATOR.name,
          checker: null,
          checker_name: null,
          decision_note: null,
          status: 'proposed',
          created_at: '2026-11-26T09:12:00+07:00',
          decided_at: null,
        },
      ],
    },
  ]
  const accessLog: AccessLogEntry[] = [
    {
      log_id: 'acl_01',
      ticket_id: 'CS-20261126-0001',
      staff_id: OPERATOR.staff_id,
      staff_name: OPERATOR.name,
      resource_type: 'evidence_chain',
      resource_id: 'rail_txn_id:MOMO70000412',
      outcome: 'ok',
      accessed_at: '2026-11-26T09:30:00+07:00',
    },
    ...(['[MISSING_TICKET]', '[INVALID_TICKET]'] as const).map((ticket_id, i) => ({
      log_id: `acl_refused_${i}`,
      ticket_id,
      staff_id: OPERATOR.staff_id,
      staff_name: OPERATOR.name,
      resource_type: 'evidence_chain' as const,
      resource_id: 'invalid_ref',
      outcome: 'refused' as const,
      accessed_at: '2026-11-26T09:20:00+07:00',
    })),
  ]
  const evidenceChain: EvidenceChain = {
    ticket_id: 'CS-20261126-0001',
    tenant_ref: 'ref_abcd1234ef56',
    payment_intent: {
      payment_intent_id: 'pi_01',
      status: 'settled',
      channel: 'bank_transfer',
      amount_vnd: 15_000_000,
      payee_account_masked: '****8777',
      rail_txn_id: 'MOMO70000412',
      failure_code: null,
      transfer_memo: '0999555444 · 1C26TEV · 0000501',
      settled_at: '2026-11-26T09:00:00+07:00',
      created_at: '2026-11-26T08:59:00+07:00',
    },
    invoice: {
      invoice_id: 'inv_01',
      document_id: 'doc_01',
      document_format: 'xml',
      document_sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
      seller_name: 'Công ty Cà Phê Mẫu',
      seller_tax_id: '0999555444',
      symbol: '1C26TEV',
      number: '0000501',
      issued_on: '2026-11-25',
      total_vnd: 15_000_000,
      status: 'paid',
      severity: 'green',
      reason_codes: ['OK'],
      payee_account_masked: '****8777',
      seller_phone_masked: '0909***777',
    },
    contract_items_matched: [],
    findings: [
      {
        finding_id: 'fnd_01',
        bot_id: 'procurement',
        severity: 'green',
        reason_codes: ['OK'],
        provenance: 'trusted',
        created_at: '2026-11-26T08:55:00+07:00',
      },
    ],
    tool_calls: [
      {
        tool_call_id: 'tcl_01',
        tool_id: 'price_check',
        bot_id: 'procurement',
        provenance: 'trusted',
        at: '2026-11-26T08:54:00+07:00',
      },
    ],
    trace_id: 'job_01',
    approval: {
      approval_id: 'apv_01',
      status: 'consumed',
      method: 'single',
      channel: 'bank_transfer',
      amount_vnd: 15_000_000,
      payee_account_masked: '****8777',
      approver_role: 'owner',
      verification_result: null,
      created_at: '2026-11-26T08:58:00+07:00',
    },
  }
  let killSwitches: KillSwitch[] = [
    ...(opts.partialKilledAlert
      ? [
          {
            kill_switch_id: 'ksw_ind_01',
            scope: 'indicator' as const,
            target_id: 'ind_01',
            target_label: 'tài khoản nhận c7dfe487…',
            status: 'engaged' as const,
            reason: 'Chặn tài khoản',
            engaged_by: OPERATOR.staff_id,
            engaged_by_name: OPERATOR.name,
            engaged_at: '2026-11-26T09:01:00+07:00',
            released_by: null,
            released_by_name: null,
            released_at: null,
            release_requests: [],
          },
        ]
      : []),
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
    if (method === 'GET' && url === '/console/kill-switches/targets') {
      return jsonResp({
        indicators: [{ target_id: 'ind_01', label: 'tài khoản nhận c7dfe487…', kind: 'account_hash' }],
        tenants: [{ target_id: 'ten_01', label: 'Chuỗi cửa hàng #1' }],
        bots: [{ target_id: 'procurement', label: 'Procurement bot (raw English)' }],
        tools: [{ target_id: 'price_check', label: 'Compare SKU unit price vs PO (untrusted Finding F12)' }],
      })
    }
    if (method === 'POST' && url === '/console/kill-switches') {
      if (opts.hangEngage) {
        return new Promise<Response>((resolve) => {
          opts.hangEngage!.push(() =>
            resolve(
              jsonResp(
                {
                  kill_switch_id: 'ksw_new',
                  scope: body.scope,
                  target_id: body.target_id,
                  target_label: body.target_id,
                  status: 'engaged',
                  reason: body.reason,
                  engaged_by: me.staff_id,
                  engaged_by_name: me.name,
                  engaged_at: '2026-11-26T09:35:00+07:00',
                  released_by: null,
                  released_by_name: null,
                  released_at: null,
                  release_requests: [],
                },
                201,
              ),
            ),
          )
        })
      }
      return jsonResp(
        {
          kill_switch_id: 'ksw_new',
          scope: body.scope,
          target_id: body.target_id,
          target_label: body.target_id,
          status: 'engaged',
          reason: body.reason,
          engaged_by: me.staff_id,
          engaged_by_name: me.name,
          engaged_at: '2026-11-26T09:35:00+07:00',
          released_by: null,
          released_by_name: null,
          released_at: null,
          release_requests: [],
        },
        201,
      )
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
    if (method === 'GET' && url.startsWith('/console/cases?')) {
      return jsonResp({ items: cases, next_cursor: null })
    }
    if (method === 'GET' && url === '/console/cases/cas_01') {
      return jsonResp(cases[0])
    }
    if (method === 'POST' && url === '/console/case-actions/cac_01:approve') {
      cases = [
        {
          ...cases[0],
          pending_action_count: 0,
          pending_checker_count: 0,
          actions: [
            {
              ...cases[0].actions[0],
              status: 'applied',
              checker: me.staff_id,
              checker_name: me.name,
              decided_at: '2026-11-26T09:25:00+07:00',
            },
          ],
        },
      ]
      return jsonResp(cases[0].actions[0])
    }
    if (method === 'POST' && url === '/console/case-actions/cac_01:withdraw') {
      cases = [
        {
          ...cases[0],
          pending_action_count: 0,
          pending_checker_count: 0,
          actions: [
            {
              ...cases[0].actions[0],
              status: 'withdrawn',
              decided_at: '2026-11-26T09:25:00+07:00',
            },
          ],
        },
      ]
      return jsonResp(cases[0].actions[0])
    }
    if (method === 'GET' && url.startsWith('/console/evidence?')) {
      const ticket = headers.get('X-Ticket-Id') ?? ''
      if (!/^CS-\d{8}-\d{4}$/.test(ticket)) {
        return jsonResp({ code: 'TICKET_REQUIRED', detail: 'Cần mã ticket CSKH hợp lệ.' }, 403)
      }
      return jsonResp({ ...evidenceChain, ticket_id: ticket })
    }
    if (method === 'GET' && url === '/console/evidence/documents/doc_01') {
      return jsonResp({
        document_id: 'doc_01',
        ticket_id: headers.get('X-Ticket-Id') ?? '',
        format: 'xml',
        content_type: 'application/xml',
        sha256: evidenceChain.invoice.document_sha256,
        masked_text: '<HDon><NBan><MST>0999555444</MST><STKNHang>***</STKNHang></NBan></HDon>',
        received_at: '2026-11-26T08:50:00+07:00',
      })
    }
    if (method === 'GET' && url.startsWith('/console/access-log')) {
      return jsonResp({ items: accessLog, next_cursor: null })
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

describe('console C1-C3 wired to real backend API', () => {
  it('offers the two demo accounts, shows C1-C3 nav, and keeps platform/incidents hidden', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    expect(screen.getAllByRole('button', { name: /^Đăng nhập là / })).toHaveLength(2)

    const nav = await signInAs(OPERATOR.name)
    for (const pat of [
      /^Việc của tôi$/,
      /^Cảnh báo(\s+\d+)?$/,
      /^Hồ sơ rủi ro(\s+\d+)?$/,
      /^Cảnh báo chéo$/,
      /^Ngắt khẩn cấp(\s+\d+)?$/,
      /^Tra bằng chứng$/,
      /^Nhật ký truy cập$/,
    ]) {
      expect(nav.getByRole('button', { name: pat })).toBeInTheDocument()
    }
    for (const hidden of ['Đội bot', 'Sự cố', 'Lỗi bot']) {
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
    expect(screen.getByText(/^Gỡ ngắt khẩn cấp:/)).not.toHaveTextContent('toàn mạng toàn mạng')
    fireEvent.click(navLead.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Duyệt gỡ' }))
    expect(screen.getByText(/Gỡ xong,/)).not.toHaveTextContent('toàn mạng toàn mạng')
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
    expect(screen.queryByText(HASH)).toBeNull()
    expect(screen.getAllByTitle(HASH).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('button', { name: 'Sao chép mã băm đầy đủ' }).length).toBeGreaterThan(0)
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

  it('disables maker-checker approval on Cases for maker/non-RL and allows checker RL to approve', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    const { unmount } = render(<App />)
    const navOp = await signInAs(OPERATOR.name)
    fireEvent.click(navOp.getByRole('button', { name: /^Hồ sơ rủi ro/ }))
    expect(await screen.findByText(/Đề xuất chặn cứng theo SIMO-2026-888/)).toBeInTheDocument()
    const approveBtnOp = screen.getByRole('button', { name: 'Duyệt' })
    expect(approveBtnOp).toBeDisabled()
    expect(screen.getByText(/Chỉ Trưởng nhóm Rủi ro mới có quyền phê duyệt/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Đóng hồ sơ' })).toBeDisabled()
    expect(screen.queryByText(/Cảnh báo #\d/)).toBeNull()
    expect(screen.getByRole('button', { name: /^Tài khoản nhận là cá nhân.*\(/ })).toBeInTheDocument()
    unmount()

    sessionStorage.clear()
    render(<App />)
    const navLead = await signInAs(CHECKER.name)
    fireEvent.click(navLead.getByRole('button', { name: /^Hồ sơ rủi ro/ }))
    const approveBtnLead = await screen.findByRole('button', { name: 'Duyệt' })
    expect(approveBtnLead).toBeEnabled()
    fireEvent.click(approveBtnLead)
    expect(await screen.findByText('Đã áp dụng')).toBeInTheDocument()
  })

  it('looks up CSKH evidence with ticket, opens masked document with sha256, and displays access log', async () => {
    const { fetchMock } = makeFakeFetch()
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    const nav = await signInAs(OPERATOR.name)
    fireEvent.click(nav.getByRole('button', { name: /^Tra bằng chứng$/ }))

    const submitBtn = screen.getByRole('button', { name: 'Tra cứu' })
    expect(submitBtn).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Mã ticket CSKH'), { target: { value: 'CS-20261126-0001' } })
    fireEvent.change(screen.getByLabelText('Mã giao dịch MoMo'), { target: { value: 'MOMO70000412' } })
    expect(submitBtn).toBeEnabled()
    fireEvent.click(submitBtn)

    expect(await screen.findByText(/Công ty Cà Phê Mẫu/)).toBeInTheDocument()
    expect(screen.getByText(/ref_abcd1234ef56/)).toBeInTheDocument()
    expect(screen.queryByText('pi_01')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Xem chứng từ đã che' }))
    const docDialog = await screen.findByRole('dialog')
    expect(within(docDialog).getByText(/<STKNHang>\*\*\*<\/STKNHang>/)).toBeInTheDocument()
    expect(within(docDialog).getByText(/e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855/)).toBeInTheDocument()
    fireEvent.click(within(docDialog).getByRole('button', { name: 'Đóng' }))

    fireEvent.click(nav.getByRole('button', { name: /^Nhật ký truy cập$/ }))
    expect(await screen.findByText('CS-20261126-0001')).toBeInTheDocument()
    expect(screen.getByText('Đã xem')).toBeInTheDocument()
    expect(screen.getByText('Tra theo mã giao dịch MoMo')).toBeInTheDocument()
    expect(screen.queryByText(/rail_txn_id:MOMO70000412/)).toBeNull()
    expect(screen.getByText('Thiếu mã ticket')).toBeInTheDocument()
    expect(screen.getByText('Mã ticket sai định dạng')).toBeInTheDocument()
    expect(screen.queryByText(/\[(MISSING|INVALID)_TICKET\]/)).toBeNull()
  })

  it('browser-check fixes: Vietnamese tool/bot labels, hanging engage pending state, notification bell, Home wording, and partial-killed alert', async () => {
    const hangResolvers: Array<() => void> = []
    const { fetchMock } = makeFakeFetch({ hangEngage: hangResolvers, partialKilledAlert: true })
    vi.stubGlobal('fetch', fetchMock)

    render(<App />)
    const nav = await signInAs(OPERATOR.name)

    // 5. Home wording: clear Vietnamese label & no "Payment Gate"
    expect(await screen.findByText('Chế độ tự chi toàn mạng')).toBeInTheDocument()
    expect(screen.getByText('Đang tạm dừng')).toBeInTheDocument()
    expect(screen.queryByText(/Payment Gate/i)).toBeNull()

    // 4. Top-bar notification bell counts ONLY checker items (0 for operator, >0 for checker RL)
    expect(screen.getByRole('button', { name: 'Thông báo' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Thông báo \(\d+\)$/ })).toBeNull()

    // 2. Partial-killed alert shows per-indicator status and excludes already-killed indicator from engage picker
    fireEvent.click(nav.getByRole('button', { name: /^Cảnh báo(\s+\d+)?$/ }))
    expect(await screen.findByText('Dấu hiệu này đang bị ngắt khẩn cấp')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ngắt khẩn cấp' }))
    const killDialog = await screen.findByRole('dialog')
    // Only the unkilled phone indicator is pre-selected (not the already-killed account_hash)
    expect(within(killDialog).getByDisplayValue(/Số điện thoại/)).toBeInTheDocument()
    fireEvent.click(within(killDialog).getByRole('button', { name: 'Đóng' }))

    // 1 & 3. Tool/bot targets use short Vietnamese labels (no raw English description), and 'Bật ngay' shows 'Đang bật…' while hanging
    fireEvent.click(nav.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Bật ngắt khẩn cấp' }))
    const engageDialog = screen.getByRole('dialog')
    fireEvent.change(within(engageDialog).getByLabelText('Phạm vi'), { target: { value: 'tool' } })
    expect(await within(engageDialog).findByRole('option', { name: 'So giá hợp đồng' })).toBeInTheDocument()
    expect(within(engageDialog).queryByText(/untrusted|SKU|F12/i)).toBeNull()

    fireEvent.change(within(engageDialog).getByLabelText('Đối tượng'), { target: { value: 'price_check' } })
    fireEvent.change(within(engageDialog).getByRole('textbox'), { target: { value: 'Tạm ngắt để kiểm tra' } })
    fireEvent.click(within(engageDialog).getByRole('button', { name: 'Bật ngay' }))

    const pendingBtn = await within(engageDialog).findByRole('button', { name: 'Đang bật…' })
    expect(pendingBtn).toBeDisabled()
    hangResolvers.forEach((fn) => fn())
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })
})
