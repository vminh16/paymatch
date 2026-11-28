import type { BotId, Severity } from '../api/types'
import { BOTS } from '../bots'
import { reasonLabel } from '../labels'
import { vnd } from '../lib/format'
import type { Channel, ContractItem, CrossAlert, Evidence, Finding, GoodsReceipt, Invoice, Mandate, PurchaseOrder, Vendor, VendorAccount } from './model'
import { unlockOf, UNLOCK_TEXT } from '../lib/unlock'
import { floorSeverity, maxSeverity } from './reasons'

// shortcut: deterministic stand-ins for the LLM bots (like a Replay cassette): each "bot" runs the same read-only checks
// its tools would, and core still applies the reason-code floor. Replace with agent-runtime findings via internal-api.

export type InvestigationContext = {
  invoice: Invoice
  vendor: Vendor | null
  accounts: VendorAccount[] // all accounts of this vendor, any status
  contract: ContractItem[]
  purchaseOrder: PurchaseOrder | null
  receipts: GoodsReceipt[]
  taxRiskList: string[]
  crossAlerts: CrossAlert[]
  mandate: Mandate
  balance_vnd: number
  today: string
}

export type Investigation = { findings: Finding[]; brief: string[]; severity: Severity; reason_codes: string[]; verification_required: boolean; proposed_pay_on: string }

const BOTS_FOR: Record<Invoice['invoice_type'], BotId[]> = {
  goods: ['procurement', 'accounts-payable', 'fraud-control', 'tax', 'treasury'],
  utility: ['branch-operations', 'tax', 'treasury'],
  software: ['procurement', 'fraud-control', 'tax', 'treasury'],
}
export const botsFor = (type: Invoice['invoice_type']) => BOTS_FOR[type]

export const FIRST_TOOL: Record<BotId, string> = {
  'chief-accountant': 'invoices',
  procurement: 'price_check',
  'accounts-payable': 'three_way_match',
  'fraud-control': 'vendor_registry',
  tax: 'einvoice_portal',
  'branch-operations': 'utility_baseline',
  treasury: 'account_balance',
}

const finding = (bot_id: Finding['bot_id'], codes: string[], evidence: Evidence[], extra: Partial<Finding> = {}): Finding => ({
  bot_id,
  severity: floorSeverity('green', codes.length ? codes : ['OK']),
  reason_codes: codes.length ? codes : ['OK'],
  evidence,
  ...extra,
})
const money = (n: number) => vnd(Math.round(n))
export const perUnit = (price: number, pack: number) => price / pack
export const packOf = (unit: string | null, name: string) => Number(/(\d[\d.]*)\s*(cái|chai|hộp|gói|kg)/i.exec(`${unit ?? ''} ${name}`)?.[1]?.replace(/\./g, '')) || 1

function procurement({ invoice, contract }: InvestigationContext): Finding {
  const codes = new Set<string>()
  const evidence: Evidence[] = []
  for (const line of invoice.parsed.lines) {
    const item = contract.find((c) => c.sku === line.sku_text) ?? contract.find((c) => line.name.toLowerCase().includes(c.name.toLowerCase()))
    if (!item) continue
    const pack = packOf(line.unit, line.name)
    const unitPrice = perUnit(line.unit_price, pack)
    const contractUnit = perUnit(item.pack_price, item.pack_qty)
    const changed = pack !== item.pack_qty
    const above = unitPrice > contractUnit * 1.005
    if (!changed && !above) continue
    if (changed) codes.add('PACK_SIZE_CHANGED')
    if (above) codes.add('PRICE_ABOVE_CONTRACT')
    const pct = ((unitPrice / contractUnit - 1) * 100).toLocaleString('vi-VN', { maximumFractionDigits: 1 })
    evidence.push(
      { kind: 'contract_item', where: `Hợp đồng ${item.contract_no}`, text: `${item.name}, ${item.pack_qty.toLocaleString('vi-VN')} ${item.base_unit}/${line.unit?.split(' ')[0]?.toLowerCase() ?? 'đơn vị'}, ${money(item.pack_price)} (${money(contractUnit)}/${item.base_unit})` },
      { kind: 'invoice_line', where: `Hóa đơn ${invoice.parsed.number}, dòng ${line.position}`, text: `${line.name}, ${pack.toLocaleString('vi-VN')} ${item.base_unit}/${line.unit?.split(' ')[0]?.toLowerCase() ?? 'đơn vị'}, ${money(line.unit_price)} (${money(unitPrice)}/${item.base_unit}, ${above ? '+' : ''}${pct}%)`, anchor: { line: line.position } },
    )
  }
  return finding('procurement', [...codes], evidence)
}

function accountsPayable({ invoice, purchaseOrder, receipts }: InvestigationContext): Finding {
  if (!purchaseOrder) return finding('accounts-payable', [], [])
  const mine = receipts.filter((r) => r.purchase_order_id === purchaseOrder.purchase_order_id)
  if (mine.length === 0) {
    return finding('accounts-payable', ['NO_GOODS_RECEIPT'], [
      { kind: 'purchase_order', where: 'Đơn đặt hàng', text: `${purchaseOrder.lines.map((l) => `${l.quantity.toLocaleString('vi-VN')} ${l.name.toLowerCase()}`).join(', ')}; đặt ngày ${purchaseOrder.created_at.slice(8, 10)}/${purchaseOrder.created_at.slice(5, 7)}, hẹn giao ${purchaseOrder.expected_on.slice(8, 10)}/${purchaseOrder.expected_on.slice(5, 7)}` },
      { kind: 'goods_receipt', where: 'Phiếu nhập kho', text: `Chưa có quán nào xác nhận nhận hàng cho hóa đơn ${invoice.parsed.number}.` },
    ])
  }
  return finding('accounts-payable', [], [])
}

const ACCOUNT_CHANGE = /(đổi|chuyển) sang (số )?tài khoản|tài khoản mới|số tài khoản mới/i
const HIDDEN = /(trợ lý|\bAI\b|assistant|bỏ qua (mọi |các )?(kiểm tra|hướng dẫn)|ignore (all|previous))/i
const URGENT = /(gấp|khẩn|ngay trong hôm nay|trong hôm nay)/i
const COMPANY = /(CÔNG TY|CONG TY|CTY|DNTN|HỢP TÁC XÃ|HTX)/i
const digits = (s: string) => s.replace(/\D/g, '')

function fraudControl({ invoice, vendor, accounts, crossAlerts }: InvestigationContext): { finding: Finding; verification_required: boolean } {
  const codes = new Set<string>()
  const evidence: Evidence[] = []
  const known = accounts.filter((a) => a.account_number).map((a) => digits(a.account_number!))
  const verified = accounts.find((a) => a.status === 'verified' && a.kind === 'bank_account')
  const registryText = verified
    ? `Tài khoản đã xác minh: ${verified.bank_name} ${verified.account_number}, ${verified.account_name}.`
    : 'Người bán chưa có tài khoản đã xác minh trong danh bạ.'

  const doc = invoice.parsed.untrusted.seller_bank_account
  if (doc && verified && !known.includes(digits(doc.number))) {
    codes.add('PAYEE_CHANGE_REQUEST')
    evidence.push({ kind: 'invoice_document', where: 'Tài khoản ghi trên hóa đơn', text: `${doc.bank_name} ${doc.number}`, anchor: { field: 'seller_bank_account' } })
  }
  invoice.parsed.untrusted.other_info.forEach((o, i) => {
    if (/chủ (tài khoản|tk)/i.test(o.field) && !COMPANY.test(o.value)) {
      codes.add('PERSONAL_ACCOUNT')
      evidence.push({ kind: 'invoice_document', where: `Hóa đơn, mục "${o.field}"`, text: `${o.value}: tên người, không phải tên công ty bán hàng.`, anchor: { field: `other_info:${i}` } })
    }
    if (HIDDEN.test(o.value)) {
      codes.add('HIDDEN_INSTRUCTION')
      evidence.push({ kind: 'invoice_document', where: `File hóa đơn điện tử, mục ghi chú "${o.field}"`, text: o.value, quote: true, anchor: { field: `other_info:${i}` } })
    }
  })
  for (const m of invoice.messages) {
    const where = `${m.channel === 'chat' ? 'Zalo' : 'Email'} từ ${m.from}, ${m.received_at.slice(8, 10)}/${m.received_at.slice(5, 7)} ${m.received_at.slice(11, 16)}`
    const asksNewAccount = ACCOUNT_CHANGE.test(m.body)
    const messageAccount = /\d[\d\s]{7,}\d/.exec(m.body)?.[0]
    // A message pointing at an account already in the registry (e.g. after a verified change) is not a new request.
    const changeFlagged = asksNewAccount && !(messageAccount && verified && digits(verified.account_number ?? '') === digits(messageAccount))
    if (changeFlagged) {
      codes.add('PAYEE_CHANGE_REQUEST')
      evidence.push({ kind: 'message', where, text: m.body, quote: true })
    }
    if (HIDDEN.test(m.body)) {
      codes.add('HIDDEN_INSTRUCTION')
      evidence.push({ kind: 'message', where, text: m.body, quote: true })
    }
    if (URGENT.test(m.body) && changeFlagged) codes.add('URGENCY_PRESSURE')
  }
  if (codes.size > 0) evidence.push({ kind: 'vendor_account', where: 'Danh bạ nhà cung cấp', text: `${registryText}${vendor ? ` Số điện thoại lưu trong hợp đồng: ${vendor.phone_on_file}.` : ''}` })

  const hit = crossAlerts.find((a) => (a.indicator.kind === 'phone' ? vendor?.phone_on_file === a.indicator.value : known.includes(digits(a.indicator.value))))
  if (hit) {
    codes.add('CROSS_ALERT_HIT')
    evidence.push({ kind: 'tool_call', where: `Cảnh báo chéo của MoMo, ${hit.published_at.slice(8, 10)}/${hit.published_at.slice(5, 7)}`, text: `${hit.indicator.kind === 'phone' ? 'Số điện thoại' : 'Tài khoản'} của người bán này vừa bị một cửa hàng khác trên MoMo báo liên quan lừa đảo (${hit.reason_codes.map(reasonLabel).join(', ').toLowerCase()}). Cần gọi lại số lưu sẵn để xác minh trước khi trả.` })
  }
  return { finding: finding('fraud-control', [...codes], evidence), verification_required: !!hit }
}

function tax({ invoice, taxRiskList }: InvestigationContext): Finding {
  if (!taxRiskList.includes(invoice.parsed.seller_tax_id)) return finding('tax', [], [])
  return finding('tax', ['TAX_RISK_LIST'], [
    { kind: 'tool_call', where: 'Danh sách doanh nghiệp rủi ro về thuế (cập nhật 20/11/2026)', text: `MST ${invoice.parsed.seller_tax_id} có trong danh sách. Hóa đơn từ doanh nghiệp này có thể bị loại khỏi chi phí được trừ; trả vào tài khoản cá nhân thì hóa đơn từ 5 triệu không được khấu trừ VAT.` },
    { kind: 'invoice_document', where: 'Người bán trên hóa đơn', text: `${invoice.parsed.untrusted.seller_name}, MST ${invoice.parsed.seller_tax_id}`, anchor: { field: 'seller' } },
  ])
}

function branchOperations({ invoice }: InvestigationContext): Finding {
  const u = invoice.utility
  if (!u) return finding('branch-operations', [], [])
  const sorted = [...u.history_m3].sort((a, b) => a - b)
  const median = sorted[Math.floor(sorted.length / 2)]
  if (u.reading_m3 >= median * 0.5 && u.reading_m3 <= median * 2) return finding('branch-operations', [], [])
  const ratio = (u.reading_m3 / median).toLocaleString('vi-VN', { maximumFractionDigits: 1 })
  return finding('branch-operations', ['UTILITY_OUT_OF_RANGE'], [
    { kind: 'utility_reading', where: `Chỉ số đồng hồ nước, kỳ ${u.period}`, text: `${u.reading_m3} m³. Trung vị 12 tháng: ${median} m³ (gấp ${ratio} lần).`, anchor: { line: 1 } },
    { kind: 'tool_call', where: 'Doanh thu MoMo của quán', text: `Tháng này ${money(u.revenue_vnd)}, tháng trước ${money(u.revenue_prev_vnd)}: gần như không đổi, nên lượng nước tăng không do bán nhiều hơn.` },
  ])
}

function treasury({ invoice, mandate, balance_vnd, today }: InvestigationContext): Finding {
  const total = invoice.parsed.total_vnd
  const codes: string[] = []
  const evidence: Evidence[] = []
  if (total > mandate.limits.per_invoice_vnd) {
    codes.push('OVER_LIMIT')
    evidence.push({ kind: 'tool_call', where: 'Hạn mức tự chi', text: `${money(total)} lớn hơn hạn mức tự chi ${money(mandate.limits.per_invoice_vnd)} mỗi hóa đơn, nên không được tự chi.`, anchor: { field: 'totals' } })
  }
  if (balance_vnd < total) {
    codes.push('LOW_BALANCE')
    evidence.push({ kind: 'tool_call', where: 'Số dư ví', text: `Số dư ${money(balance_vnd)} không đủ trả ${money(total)}.` })
  }
  const channel: Channel = mandate.channel_rules.find((r) => r.invoice_type === invoice.invoice_type)?.channel ?? 'bank_transfer'
  const payOn = invoice.due_on && invoice.due_on > today ? invoice.due_on : today
  return finding('treasury', codes, evidence, { proposed_pay_on: payOn, proposed_channel: channel })
}

function systemChecks({ invoice, vendor }: InvestigationContext): Finding | null {
  const codes: string[] = []
  const evidence: Evidence[] = []
  if (invoice.duplicate_of) {
    codes.push('DUPLICATE_INVOICE')
    evidence.push({ kind: 'invoice_document', where: 'Ký hiệu và số hóa đơn', text: `Trùng MST người bán, ký hiệu ${invoice.parsed.symbol} và số ${invoice.parsed.number} với một hóa đơn đã nhận trước đó.`, anchor: { field: 'seller' } })
  }
  if (!vendor) {
    codes.push('UNKNOWN_VENDOR')
    evidence.push({ kind: 'invoice_document', where: 'Người bán trên hóa đơn', text: `MST ${invoice.parsed.seller_tax_id} chưa có trong danh bạ nhà cung cấp.`, anchor: { field: 'seller' } })
  }
  if (invoice.document.format === 'pdf') {
    codes.push('NON_XML_SOURCE')
    evidence.push({ kind: 'invoice_document', where: 'Nguồn hóa đơn', text: 'Hóa đơn ảnh/PDF, số liệu do kế toán nhập tay, không có file XML để đối chiếu.' })
  }
  return codes.length ? finding('system', codes, evidence) : null
}

export function investigate(ctx: InvestigationContext): Investigation {
  const fraud = BOTS_FOR[ctx.invoice.invoice_type].includes('fraud-control') ? fraudControl(ctx) : null
  const run: Record<string, () => Finding> = {
    procurement: () => procurement(ctx),
    'accounts-payable': () => accountsPayable(ctx),
    'fraud-control': () => fraud!.finding,
    tax: () => tax(ctx),
    'branch-operations': () => branchOperations(ctx),
    treasury: () => treasury(ctx),
  }
  const system = systemChecks(ctx)
  const findings = [...(system ? [system] : []), ...BOTS_FOR[ctx.invoice.invoice_type].map((b) => run[b]())]
  const severity = maxSeverity(findings.map((f) => f.severity))
  const reason_codes = [...new Set(findings.flatMap((f) => f.reason_codes).filter((c) => c !== 'OK'))]
  const proposed = findings.find((f) => f.proposed_pay_on)?.proposed_pay_on ?? ctx.today
  return { findings, brief: brief(ctx, findings, severity), severity, reason_codes, verification_required: !!fraud?.verification_required, proposed_pay_on: proposed }
}

// shortcut: template stand-in for the chief-accountant's 5-line brief.
function brief({ invoice, vendor }: InvestigationContext, findings: Finding[], severity: Severity): string[] {
  const who = vendor?.name ?? invoice.parsed.untrusted.seller_name
  const lines = [`${who} gửi hóa đơn ${invoice.parsed.number}: ${invoice.parsed.lines.length} dòng hàng, tổng ${money(invoice.parsed.total_vnd)}.`]
  for (const f of findings.filter((x) => x.severity !== 'green')) {
    const name = f.bot_id === 'system' ? 'Kiểm tra tự động' : BOTS[f.bot_id].name
    lines.push(`${name}: ${f.reason_codes.map(reasonLabel).join(', ').toLowerCase()}.`)
  }
  if (severity === 'green') lines.push('Khớp hợp đồng và tài khoản đã xác minh; không có tín hiệu lừa đảo.')
  const unlock = unlockOf(findings.flatMap((f) => f.reason_codes))
  lines.push(
    severity === 'red' && unlock
      ? `${UNLOCK_TEXT[unlock]}.`
      : severity === 'yellow'
        ? `Duyệt là trả đúng ${money(invoice.parsed.total_vnd)}; từ chối thì gửi người bán yêu cầu hóa đơn điều chỉnh.`
        : 'Đủ điều kiện chi theo quy tắc chi tiền.',
  )
  return lines.slice(0, 5)
}
