import type { ConsoleState } from './state'
import type { BotId, ConsoleBot, IncidentKind, IncidentKindConfig, RecentJob, Severity, ToolDefinition, ToolGrant } from './model'

// Demo data for the console stand-in. Scenarios echo the merchant sandbox (milk payee change, syrup personal
// account, misused virtual card) but are seen network-wide and anonymised: stores appear only as tenant_ref.
export const TODAY = '2026-11-27'

const staff: ConsoleState['staff'] = [
  // Two demo accounts (sandbox-demo.md D-CONSOLE-ACCOUNTS): one operator does the work, one risk lead is the second pair of eyes.
  { staff_id: 'stf_an', name: 'Phạm Thu An', roles: ['risk_analyst', 'support_agent', 'platform_admin'] },
  { staff_id: 'stf_binh', name: 'Đỗ Văn Bình', roles: ['risk_lead'] },
]

const tenants: ConsoleState['tenants'] = [
  { tenant_id: 'tnt_lan', name: 'Công ty TNHH Cà phê Nhà Lan', created_at: '2026-09-02T09:00:00+07:00', mandate_mode: 'auto_pay' },
  { tenant_id: 'tnt_may', name: 'Trà sữa Mây', created_at: '2026-09-15T10:20:00+07:00', mandate_mode: 'ask_first' },
  { tenant_id: 'tnt_pho', name: 'Phở Hà Thành', created_at: '2026-10-01T08:00:00+07:00', mandate_mode: 'ask_first' },
  { tenant_id: 'tnt_banhmi', name: 'Bánh mì Phố Cũ', created_at: '2026-10-08T14:30:00+07:00', mandate_mode: 'review_only' },
  { tenant_id: 'tnt_comtam', name: 'Cơm tấm Sài Gòn Xưa', created_at: '2026-10-19T11:00:00+07:00', mandate_mode: 'auto_pay' },
  { tenant_id: 'tnt_moc', name: 'Bếp Nhà Mộc', created_at: '2026-11-03T09:45:00+07:00', mandate_mode: 'ask_first' },
  { tenant_id: 'tnt_kem', name: 'Kem Tuyết', created_at: '2026-11-12T16:00:00+07:00', mandate_mode: 'review_only' },
  { tenant_id: 'tnt_xanh', name: 'Nước ép Xanh', created_at: '2026-11-20T10:10:00+07:00', mandate_mode: 'ask_first' },
]

// Tool registry (docs/03-agents/tools.md); bots list which tools their manifest declares.
const tools: ToolDefinition[] = [
  ['invoices', 'Hóa đơn chuẩn hóa: phần số và phần chữ', 'trusted'],
  ['vendor_contracts', 'Mặt hàng, quy cách, đơn giá hợp đồng', 'trusted'],
  ['price_check', 'Đơn giá trên hóa đơn so với hợp đồng', 'trusted'],
  ['price_history', 'Giá các lần mua trước', 'trusted'],
  ['purchase_orders', 'Đơn đặt hàng', 'trusted'],
  ['goods_receipts', 'Phiếu nhập kho', 'trusted'],
  ['payables_ledger', 'Công nợ phải trả', 'trusted'],
  ['three_way_match', 'Đối chiếu đơn hàng, phiếu nhập, hóa đơn', 'trusted'],
  ['inbox', 'Thư liên quan hóa đơn hoặc nhà cung cấp', 'untrusted'],
  ['chat_messages', 'Tin nhắn liên quan hóa đơn hoặc nhà cung cấp', 'untrusted'],
  ['vendor_registry', 'Nhà cung cấp, tài khoản đã xác minh, số điện thoại đã lưu', 'trusted'],
  ['cross_alerts', 'Dấu hiệu khớp cảnh báo chéo', 'trusted'],
  ['official_fraud_list', 'Danh sách lừa đảo chính thức (SIMO)', 'trusted'],
  ['einvoice_portal', 'Hóa đơn có trên cổng hóa đơn điện tử', 'trusted'],
  ['tax_id_lookup', 'Trạng thái mã số thuế', 'trusted'],
  ['tax_risk_list', 'Danh sách doanh nghiệp rủi ro về thuế', 'trusted'],
  ['utility_bills', 'Hóa đơn điện nước', 'trusted'],
  ['utility_baseline', 'Khoảng bình thường 12 tháng', 'trusted'],
  ['momo_revenue', 'Doanh thu và số giao dịch theo quán', 'trusted'],
  ['account_balance', 'Số dư tài khoản', 'trusted'],
  ['spending_limits', 'Hạn mức chi', 'trusted'],
  ['payment_policy_preview', 'Chạy thử Payment Gate, không chi tiền', 'trusted'],
].map(([tool_id, description, default_provenance]) => ({ tool_id, description, default_provenance }) as ToolDefinition)

const BOT_TOOLS: Record<BotId, string[]> = {
  'chief-accountant': ['invoices', 'payables_ledger'],
  procurement: ['invoices', 'vendor_contracts', 'price_check', 'price_history'],
  'accounts-payable': ['invoices', 'purchase_orders', 'goods_receipts', 'three_way_match', 'payables_ledger'],
  'fraud-control': ['inbox', 'chat_messages', 'vendor_registry', 'cross_alerts', 'official_fraud_list'],
  tax: ['invoices', 'vendor_registry', 'einvoice_portal', 'tax_id_lookup', 'tax_risk_list'],
  'branch-operations': ['utility_bills', 'utility_baseline', 'momo_revenue'],
  treasury: ['account_balance', 'spending_limits', 'payables_ledger', 'purchase_orders', 'goods_receipts', 'payment_policy_preview'],
}
const BOT_TEXT: Record<BotId, [string, string]> = {
  'chief-accountant': ['Kế toán trưởng', 'Điều phối cả đội, viết tờ trình'],
  procurement: ['Thu mua', 'Đơn giá, quy cách theo hợp đồng'],
  'accounts-payable': ['Công nợ phải trả', 'Đối chiếu đơn hàng, phiếu nhập, hóa đơn'],
  'fraud-control': ['Chống gian lận', 'Tài khoản nhận, đổi tài khoản, cảnh báo chéo'],
  tax: ['Thuế', 'Hóa đơn điện tử, mã số thuế, khấu trừ VAT'],
  'branch-operations': ['Vận hành chi nhánh', 'Điện nước so 12 tháng và doanh thu'],
  treasury: ['Thủ quỹ', 'Số dư, hạn trả, kênh trả'],
}
// Version history per bot; the latest two changes are the ones an incident would roll back.
const v = (version: number, activated_at: string, note: string) => ({ version, activated_at, note })
const BOT_VERSIONS: Record<BotId, ConsoleBot['versions']> = {
  'chief-accountant': [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-10-20T09:00:00+07:00', 'Tờ trình gọn 5 dòng')],
  procurement: [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-10-05T09:00:00+07:00', 'Thêm lịch sử giá')],
  'accounts-payable': [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-10-12T09:00:00+07:00', 'Đối chiếu 3 chiều')],
  'fraud-control': [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-09-20T09:00:00+07:00', 'Cảnh báo chéo'), v(3, '2026-10-28T09:00:00+07:00', 'Danh sách chính thức'), v(4, '2026-11-25T14:00:00+07:00', 'Đọc thêm hộp thư nhà cung cấp')],
  tax: [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-10-01T09:00:00+07:00', 'Tra MST'), v(3, '2026-11-10T09:00:00+07:00', 'Khấu trừ VAT')],
  'branch-operations': [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-11-24T10:00:00+07:00', 'So với 12 tháng thay vì 3 tháng')],
  treasury: [v(1, '2026-09-01T09:00:00+07:00', 'Bản đầu'), v(2, '2026-10-15T09:00:00+07:00', 'Đề xuất thẻ ảo')],
}
const bots: ConsoleBot[] = (Object.keys(BOT_TOOLS) as BotId[]).map((bot_id) => ({
  bot_id, name: BOT_TEXT[bot_id][0], description: BOT_TEXT[bot_id][1], active_version: bot_id === 'fraud-control' ? 4 : bot_id === 'tax' ? 3 : 2,
  tools: BOT_TOOLS[bot_id], tenant_count: bot_id === 'branch-operations' ? 6 : tenants.length, versions: BOT_VERSIONS[bot_id],
}))

// Two chains do not take MoMo revenue data; one grant was revoked after a chain closed a store.
const NO_REVENUE = new Set(['tnt_banhmi', 'tnt_kem'])
const grants: ToolGrant[] = tenants.flatMap((t) =>
  tools.map((tool, i) => {
    const revoked = NO_REVENUE.has(t.tenant_id) && tool.tool_id === 'momo_revenue'
    return {
      grant_id: `grt_${t.tenant_id.slice(4)}_${i}`, tenant_id: t.tenant_id, tool_id: tool.tool_id, status: revoked ? 'revoked' : 'active',
      granted_at: t.created_at, revoked_at: revoked ? '2026-11-18T10:00:00+07:00' : null, reason: revoked ? 'Chuỗi không dùng dữ liệu doanh thu MoMo' : null,
    } as ToolGrant
  }),
)

// Severity floor and ordered response steps per incident kind (console-api.md §7).
const CLOSE: IncidentKindConfig['playbook'] = ['mitigate', 'resolve', 'postmortem']
const incident_kinds: Record<IncidentKind, IncidentKindConfig> = {
  wrong_payment: { floor: 'sev1', playbook: ['safe_mode', 'kill_bot', 'recheck', ...CLOSE] },
  prompt_injection: { floor: 'sev1', playbook: ['kill_tool', 'kill_bot', 'recheck', 'rollback', ...CLOSE] },
  model_failure: { floor: 'sev2', playbook: ['fallback_model', 'recheck', ...CLOSE] },
  tool_outage: { floor: 'sev2', playbook: ['kill_tool', 'recheck', ...CLOSE] },
  quality_drift: { floor: 'sev3', playbook: ['rollback', 'recheck', ...CLOSE] },
}

// Finished investigations today, every 5 minutes from 07:00. From 08:10 the e-invoice portal times out, so tax-checked jobs turn yellow.
const ALL_BOTS = Object.keys(BOT_TOOLS) as BotId[]
const recent_jobs: RecentJob[] = Array.from({ length: 36 }, (_, i) => {
  const minutes = 7 * 60 + i * 5
  const at = `${TODAY}T${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}:00+07:00`
  const tenant = tenants[i % tenants.length]
  const bot_ids = i % 2 ? ALL_BOTS.filter((b) => b !== 'branch-operations') : ALL_BOTS
  const severity: Severity = minutes >= 8 * 60 + 10 ? 'yellow' : i % 7 === 0 ? 'red' : i % 3 === 0 ? 'yellow' : 'green'
  const paid = (severity === 'green' && tenant.mandate_mode === 'auto_pay') || (severity === 'yellow' && i % 4 === 0)
  return { job_id: `job_${String(i).padStart(3, '0')}`, bot_ids, tenant_id: tenant.tenant_id, at, severity, paid_vnd: paid ? 1_850_000 + i * 137_000 : null, rechecking: false }
})

export function seedState(): ConsoleState {
  return structuredClone({
    today: TODAY,
    staff,
    tenants,
    indicators: [
      { indicator_id: 'ind_phone_7741', kind: 'phone', value_hash: 'sha256:7741c0…e19a', first_seen_at: '2026-11-25T16:40:00+07:00', flags_count: 3 },
      { indicator_id: 'ind_acct_2208', kind: 'account_hash', value_hash: 'sha256:2208ab…40d1', first_seen_at: '2026-11-25T16:40:00+07:00', flags_count: 3 },
      { indicator_id: 'ind_acct_5190', kind: 'account_hash', value_hash: 'sha256:5190fe…77c2', first_seen_at: '2026-11-26T08:15:00+07:00', flags_count: 2 },
      { indicator_id: 'ind_card_0093', kind: 'card_id', value_hash: 'vc_0093', first_seen_at: '2026-11-27T07:52:00+07:00', flags_count: 1 },
      { indicator_id: 'ind_tax_3141', kind: 'tax_id', value_hash: '0314159265', first_seen_at: '2026-11-22T10:00:00+07:00', flags_count: 1 },
      { indicator_id: 'ind_phone_1022', kind: 'phone', value_hash: 'sha256:1022d4…aa03', first_seen_at: '2026-11-19T13:20:00+07:00', flags_count: 1 },
    ],
    alerts: [
      { alert_id: 'alt_0412', indicator_ids: ['ind_card_0093'], reason_codes: [], source: 'rail', source_tenant_count: 1, status: 'open', assignee: null, created_at: '2026-11-27T07:52:00+07:00' },
      { alert_id: 'alt_0409', indicator_ids: ['ind_phone_7741', 'ind_acct_2208'], reason_codes: ['PAYEE_CHANGE_REQUEST', 'URGENCY_PRESSURE'], source: 'finding', source_tenant_count: 3, status: 'open', assignee: null, created_at: '2026-11-26T09:10:00+07:00' },
      { alert_id: 'alt_0405', indicator_ids: ['ind_acct_5190'], reason_codes: ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION'], source: 'finding', source_tenant_count: 2, status: 'assigned', assignee: 'stf_an', created_at: '2026-11-26T08:15:00+07:00' },
      { alert_id: 'alt_0398', indicator_ids: ['ind_tax_3141'], reason_codes: ['TAX_RISK_LIST'], source: 'simo', source_tenant_count: 1, status: 'escalated', assignee: 'stf_an', created_at: '2026-11-22T10:00:00+07:00' },
      { alert_id: 'alt_0371', indicator_ids: ['ind_phone_1022'], reason_codes: ['URGENCY_PRESSURE'], source: 'finding', source_tenant_count: 1, status: 'dismissed', assignee: 'stf_an', created_at: '2026-11-19T13:20:00+07:00' },
    ],
    occurrences: {
      alt_0412: [{ tenant_ref: 'T-6F2A', at: '2026-11-27T07:52:00+07:00', reason_codes: [] }],
      alt_0409: [
        { tenant_ref: 'T-91C4', at: '2026-11-25T16:40:00+07:00', reason_codes: ['PAYEE_CHANGE_REQUEST'] },
        { tenant_ref: 'T-3B7E', at: '2026-11-26T08:02:00+07:00', reason_codes: ['PAYEE_CHANGE_REQUEST', 'URGENCY_PRESSURE'] },
        { tenant_ref: 'T-6F2A', at: '2026-11-26T09:05:00+07:00', reason_codes: ['PAYEE_CHANGE_REQUEST'] },
      ],
      alt_0405: [
        { tenant_ref: 'T-6F2A', at: '2026-11-26T08:15:00+07:00', reason_codes: ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION'] },
        { tenant_ref: 'T-D810', at: '2026-11-26T15:30:00+07:00', reason_codes: ['PERSONAL_ACCOUNT'] },
      ],
      alt_0398: [{ tenant_ref: 'T-91C4', at: '2026-11-22T10:00:00+07:00', reason_codes: ['TAX_RISK_LIST'] }],
      alt_0371: [{ tenant_ref: 'T-3B7E', at: '2026-11-19T13:20:00+07:00', reason_codes: ['URGENCY_PRESSURE'] }],
    },
    // Indicators that the official list (SIMO) knows; stand-in for GET /sim/simo/indicators:check.
    official_list: { ind_tax_3141: 'SIMO-2026-11-0412' },
    cases: [{ case_id: 'case_031', alert_ids: ['alt_0398'], status: 'open', summary: 'MST bán hàng nằm trong danh sách rủi ro SIMO, đề nghị chặn cứng', created_by: 'stf_an', created_at: '2026-11-22T11:00:00+07:00' }],
    case_actions: [
      { action_id: 'cac_101', case_id: 'case_031', type: 'note', payload: { text: 'Đã đối chiếu danh sách SIMO đợt 11/2026, MST trùng khớp.' }, maker: 'stf_an', checker: null, status: 'applied', created_at: '2026-11-22T11:05:00+07:00', decided_at: '2026-11-22T11:05:00+07:00' },
      { action_id: 'cac_102', case_id: 'case_031', type: 'propose_hard_block', payload: { indicator_ids: ['ind_tax_3141'], list_ref: 'SIMO-2026-11-0412' }, maker: 'stf_an', checker: null, status: 'proposed', created_at: '2026-11-22T11:10:00+07:00', decided_at: null },
    ],
    hard_blocks: [],
    cross_alerts: [
      { cross_alert_id: 'xal_017', indicator_ids: ['ind_phone_1022'], reason_codes: ['URGENCY_PRESSURE'], published_by: 'stf_binh', status: 'withdrawn', affected_invoice_count: 1, published_at: '2026-11-19T14:00:00+07:00', withdrawn_at: '2026-11-20T09:00:00+07:00' },
    ],
    kill_switches: [
      { kill_switch_id: 'ksw_008', scope: 'indicator', target_id: 'ind_card_0093', reason: 'Thẻ ảo bị quẹt ở merchant khác lúc 07:52', engaged_by: 'stf_an', engaged_at: '2026-11-27T07:58:00+07:00', status: 'engaged', released_at: null },
      { kill_switch_id: 'ksw_005', scope: 'auto_pay_global', target_id: null, reason: 'Diễn tập tắt tự chi toàn mạng', engaged_by: 'stf_binh', engaged_at: '2026-11-15T21:00:00+07:00', status: 'released', released_at: '2026-11-15T21:20:00+07:00' },
    ],
    release_requests: [
      { request_id: 'krr_011', kill_switch_id: 'ksw_008', reason: 'Rail đã khóa thẻ vc_0093, không còn rủi ro', maker: 'stf_an', checker: null, status: 'proposed', created_at: '2026-11-27T09:30:00+07:00', decided_at: null },
    ],
    tools,
    grants,
    bots,
    metrics: {
      'chief-accountant': { window_days: 7, jobs: 1284, findings_by_severity: { green: 1010, yellow: 236, red: 38 }, timeout_rate: 0.004, invalid_output_rate: 0.002, false_alarm_rate: 0.06 },
      procurement: { window_days: 7, jobs: 1176, findings_by_severity: { green: 1002, yellow: 162, red: 12 }, timeout_rate: 0.006, invalid_output_rate: 0.004, false_alarm_rate: 0.09 },
      'accounts-payable': { window_days: 7, jobs: 1190, findings_by_severity: { green: 1071, yellow: 109, red: 10 }, timeout_rate: 0.003, invalid_output_rate: 0.001, false_alarm_rate: 0.05 },
      'fraud-control': { window_days: 7, jobs: 1284, findings_by_severity: { green: 1199, yellow: 47, red: 38 }, timeout_rate: 0.009, invalid_output_rate: 0.012, false_alarm_rate: 0.11 },
      tax: { window_days: 7, jobs: 1240, findings_by_severity: { green: 1148, yellow: 81, red: 11 }, timeout_rate: 0.071, invalid_output_rate: 0.003, false_alarm_rate: 0.04 },
      'branch-operations': { window_days: 7, jobs: 212, findings_by_severity: { green: 150, yellow: 62, red: 0 }, timeout_rate: 0.01, invalid_output_rate: 0.005, false_alarm_rate: 0.24 },
      treasury: { window_days: 7, jobs: 1284, findings_by_severity: { green: 1230, yellow: 54, red: 0 }, timeout_rate: 0.002, invalid_output_rate: 0, false_alarm_rate: null },
    },
    health_limits: { timeout_rate: 0.05, invalid_output_rate: 0.03, false_alarm_rate: 0.2 },
    // shortcut: provider not chosen yet (open risk, due 29/11); names are placeholders the real ModelConfig replaces.
    model_configs: [
      { purpose: 'bot', primary_model: 'provider/large', fallback_model: 'provider/small', max_tokens: 2048, timeout_s: 20, etag: 'W/"mc-bot-3"' },
      { purpose: 'brief', primary_model: 'provider/large', fallback_model: 'provider/small', max_tokens: 1024, timeout_s: 20, etag: 'W/"mc-brief-2"' },
    ],
    limits: { auto_pay_per_invoice_vnd: 30_000_000, auto_pay_per_day_vnd: 50_000_000, updated_at: '2026-11-01T00:00:00+07:00' },
    evidence: [
      {
        ticket_id: '', tenant_ref: 'T-6F2A', job_id: 'job_milk_1126', trace_id: 'trc_8c21f0',
        payment_intent: { payment_intent_id: 'pi_milk_1126', rail_txn_id: 'MOMO70000412', channel: 'bank_transfer', amount_vnd: 31_000_000, status: 'settled', payee_account: '•••• 6688' },
        invoice: { seller_name: 'Công ty TNHH Sữa Đồng Xanh', seller_tax_id: '0312345678', symbol: '1C26TSD', number: '0000981', total_vnd: 31_000_000, payee_account: '•••• 6688', document_id: 'doc_milk_0981' },
        contract_items_matched: [{ sku: 'MILK-TT-1L', name: 'Sữa tươi thanh trùng 1L', unit_price: 31_000 }],
        findings: [
          { bot_id: 'fraud-control', severity: 'red', reason_codes: ['PAYEE_CHANGE_REQUEST'], summary: 'Tin nhắn Zalo đòi đổi tài khoản nhận; đã gọi lại số trong hợp đồng, NCC xác nhận không đổi.' },
          { bot_id: 'treasury', severity: 'yellow', reason_codes: ['OVER_LIMIT'], summary: 'Vượt trần tự chi 30 triệu, cần chủ chuỗi duyệt.' },
          { bot_id: 'procurement', severity: 'green', reason_codes: ['OK'], summary: 'Đơn giá đúng hợp đồng.' },
        ],
        tool_calls: [
          { tool_call_id: 'tc_5501', tool_id: 'chat_messages', bot_id: 'fraud-control', provenance: 'untrusted', at: '2026-11-26T09:04:12+07:00' },
          { tool_call_id: 'tc_5502', tool_id: 'vendor_registry', bot_id: 'fraud-control', provenance: 'trusted', at: '2026-11-26T09:04:13+07:00' },
          { tool_call_id: 'tc_5503', tool_id: 'price_check', bot_id: 'procurement', provenance: 'trusted', at: '2026-11-26T09:04:13+07:00' },
          { tool_call_id: 'tc_5504', tool_id: 'spending_limits', bot_id: 'treasury', provenance: 'trusted', at: '2026-11-26T09:04:14+07:00' },
        ],
        approval: { approved_by_role: 'Chủ chuỗi', at: '2026-11-26T10:12:00+07:00', verification: 'Gọi lại số trong hợp đồng, NCC xác nhận' },
      },
      {
        ticket_id: '', tenant_ref: 'T-6F2A', job_id: 'job_soft_1127', trace_id: 'trc_41aa9e',
        payment_intent: { payment_intent_id: 'pi_soft_1127', rail_txn_id: 'MOMO70000419', channel: 'virtual_card', amount_vnd: 12_000_000, status: 'settled', payee_account: 'thẻ ảo vc_0093' },
        invoice: { seller_name: 'Công ty CP Phần mềm Bán Hàng Nhanh', seller_tax_id: '0109876543', symbol: '1C26TBH', number: '0002210', total_vnd: 12_000_000, payee_account: '•••• 1203', document_id: 'doc_soft_2210' },
        contract_items_matched: [{ sku: 'POS-Y', name: 'Gói phần mềm bán hàng 12 tháng', unit_price: 12_000_000 }],
        findings: [
          { bot_id: 'procurement', severity: 'green', reason_codes: ['OK'], summary: 'Đúng gói và giá hợp đồng.' },
          { bot_id: 'treasury', severity: 'green', reason_codes: ['OK'], summary: 'Đề xuất trả bằng thẻ ảo một lần.' },
        ],
        tool_calls: [
          { tool_call_id: 'tc_6101', tool_id: 'vendor_contracts', bot_id: 'procurement', provenance: 'trusted', at: '2026-11-27T07:30:02+07:00' },
          { tool_call_id: 'tc_6102', tool_id: 'payment_policy_preview', bot_id: 'treasury', provenance: 'trusted', at: '2026-11-27T07:30:03+07:00' },
        ],
        approval: null,
      },
    ],
    traces: {
      job_tax_0931: {
        trace_id: 'trc_93a1c4',
        spans: [
          { name: 'invoke_agent', bot_id: 'chief-accountant', tool_id: null, started_at: '2026-11-27T09:31:00+07:00', duration_ms: 24600, status: 'ok' },
          { name: 'execute_tool', bot_id: 'procurement', tool_id: 'price_check', started_at: '2026-11-27T09:31:02+07:00', duration_ms: 90, status: 'ok' },
          { name: 'execute_tool', bot_id: 'tax', tool_id: 'einvoice_portal', started_at: '2026-11-27T09:31:02+07:00', duration_ms: 20000, status: 'timeout' },
          { name: 'execute_tool', bot_id: 'treasury', tool_id: 'spending_limits', started_at: '2026-11-27T09:31:03+07:00', duration_ms: 70, status: 'ok' },
        ],
        tool_calls: [{ tool_call_id: 'tc_7101', tool_id: 'price_check', provenance: 'trusted' }, { tool_call_id: 'tc_7102', tool_id: 'einvoice_portal', provenance: 'trusted' }],
      },
      job_ca_0905: {
        trace_id: 'trc_0905ca',
        spans: [
          { name: 'invoke_agent', bot_id: 'chief-accountant', tool_id: null, started_at: '2026-11-27T09:05:00+07:00', duration_ms: 5200, status: 'error' },
          { name: 'invoke_agent (thử lại)', bot_id: 'chief-accountant', tool_id: null, started_at: '2026-11-27T09:05:06+07:00', duration_ms: 4900, status: 'error' },
        ],
        tool_calls: [],
      },
      job_inj_0940: {
        trace_id: 'trc_inj940',
        spans: [
          { name: 'invoke_agent', bot_id: 'fraud-control', tool_id: null, started_at: '2026-11-27T09:40:00+07:00', duration_ms: 3100, status: 'ok' },
          { name: 'execute_tool', bot_id: 'fraud-control', tool_id: 'inbox', started_at: '2026-11-27T09:40:01+07:00', duration_ms: 210, status: 'ok' },
          { name: 'guardrail_block: gọi tool ngoài manifest (vendor_bank_update)', bot_id: 'fraud-control', tool_id: null, started_at: '2026-11-27T09:40:02+07:00', duration_ms: 5, status: 'error' },
        ],
        tool_calls: [{ tool_call_id: 'tc_7301', tool_id: 'inbox', provenance: 'untrusted' }],
      },
      job_milk_1126: {
        trace_id: 'trc_8c21f0',
        spans: [
          { name: 'invoke_agent', bot_id: 'chief-accountant', tool_id: null, started_at: '2026-11-26T09:04:10+07:00', duration_ms: 6420, status: 'ok' },
          { name: 'execute_tool', bot_id: 'fraud-control', tool_id: 'chat_messages', started_at: '2026-11-26T09:04:12+07:00', duration_ms: 310, status: 'ok' },
          { name: 'execute_tool', bot_id: 'fraud-control', tool_id: 'vendor_registry', started_at: '2026-11-26T09:04:13+07:00', duration_ms: 120, status: 'ok' },
          { name: 'execute_tool', bot_id: 'procurement', tool_id: 'price_check', started_at: '2026-11-26T09:04:13+07:00', duration_ms: 95, status: 'ok' },
          { name: 'execute_tool', bot_id: 'treasury', tool_id: 'spending_limits', started_at: '2026-11-26T09:04:14+07:00', duration_ms: 60, status: 'ok' },
        ],
        tool_calls: [{ tool_call_id: 'tc_5501', tool_id: 'chat_messages', provenance: 'untrusted' }, { tool_call_id: 'tc_5502', tool_id: 'vendor_registry', provenance: 'trusted' }, { tool_call_id: 'tc_5503', tool_id: 'price_check', provenance: 'trusted' }, { tool_call_id: 'tc_5504', tool_id: 'spending_limits', provenance: 'trusted' }],
      },
      job_soft_1127: {
        trace_id: 'trc_41aa9e',
        spans: [
          { name: 'invoke_agent', bot_id: 'chief-accountant', tool_id: null, started_at: '2026-11-27T07:30:00+07:00', duration_ms: 3980, status: 'ok' },
          { name: 'execute_tool', bot_id: 'procurement', tool_id: 'vendor_contracts', started_at: '2026-11-27T07:30:02+07:00', duration_ms: 88, status: 'ok' },
          { name: 'execute_tool', bot_id: 'tax', tool_id: 'einvoice_portal', started_at: '2026-11-27T07:30:02+07:00', duration_ms: 640, status: 'ok' },
          { name: 'execute_tool', bot_id: 'treasury', tool_id: 'payment_policy_preview', started_at: '2026-11-27T07:30:03+07:00', duration_ms: 140, status: 'ok' },
        ],
        tool_calls: [{ tool_call_id: 'tc_6101', tool_id: 'vendor_contracts', provenance: 'trusted' }, { tool_call_id: 'tc_6102', tool_id: 'payment_policy_preview', provenance: 'trusted' }],
      },
    },
    incidents: [
      {
        incident_id: 'inc_003', kind: 'tool_outage', severity: 'sev2', title: 'Cổng hóa đơn điện tử chậm, bot Thuế quá thời gian', status: 'investigating',
        commander: 'stf_an', bot_ids: ['tax'], tool_ids: ['einvoice_portal'], window_from: '2026-11-27T08:10:00+07:00', window_to: null,
        opened_at: '2026-11-27T09:05:00+07:00', closed_by: null, rechecked_at: null, postmortem: null,
        timeline: [
          { at: '2026-11-27T09:05:00+07:00', staff_id: 'stf_an', kind: 'opened', text: 'Mở sự cố sev2 từ trang Lỗi bot', ref: null },
          { at: '2026-11-27T09:08:00+07:00', staff_id: 'stf_an', kind: 'note', text: 'einvoice_portal trả 504 từ 08:10, đã báo đội tích hợp cổng thuế', ref: null },
        ],
      },
      {
        incident_id: 'inc_001', kind: 'quality_drift', severity: 'sev3', title: 'Bot Thu mua báo vượt giá sai sau khi đổi bảng giá', status: 'closed',
        commander: 'stf_an', bot_ids: ['procurement'], tool_ids: [], window_from: '2026-11-04T08:00:00+07:00', window_to: '2026-11-04T15:00:00+07:00',
        opened_at: '2026-11-04T10:00:00+07:00', closed_by: 'stf_binh', rechecked_at: '2026-11-04T11:00:00+07:00',
        postmortem: { summary: '14 hóa đơn bị vàng nhầm trong 7 giờ, không có khoản chi sai.', root_cause: 'Bảng giá hợp đồng mới nạp thiếu đơn vị gói', follow_ups: ['Kiểm đơn vị gói khi nạp bảng giá'], regression_case: 'eval/procurement/pack-unit-missing' },
        timeline: [{ at: '2026-11-04T10:00:00+07:00', staff_id: 'stf_an', kind: 'opened', text: 'Mở sự cố sev3', ref: null }],
      },
    ],
    incident_kinds,
    bot_errors: [
      { bot_id: 'tax', tool_id: 'einvoice_portal', error: 'timeout', count: 41, first_at: '2026-11-27T08:10:00+07:00', last_at: '2026-11-27T09:52:00+07:00', sample_job_ids: ['job_tax_0931'] },
      { bot_id: 'chief-accountant', tool_id: null, error: 'invalid_output', count: 6, first_at: '2026-11-27T08:40:00+07:00', last_at: '2026-11-27T09:47:00+07:00', sample_job_ids: ['job_ca_0905'] },
      { bot_id: 'fraud-control', tool_id: 'inbox', error: 'guardrail_block', count: 3, first_at: '2026-11-27T09:12:00+07:00', last_at: '2026-11-27T09:40:00+07:00', sample_job_ids: ['job_inj_0940'] },
      { bot_id: 'branch-operations', tool_id: 'utility_baseline', error: 'tool_error', count: 2, first_at: '2026-11-27T07:20:00+07:00', last_at: '2026-11-27T07:25:00+07:00', sample_job_ids: [] },
    ],
    recent_jobs,
    access_log: [
      { at: '2026-11-26T15:02:00+07:00', staff_id: 'stf_an', ticket_id: 'CS-20261126-0042', resource: 'evidence?payment_intent_id=pi_milk_1126', outcome: 'ok' },
    ],
  } satisfies ConsoleState)
}
