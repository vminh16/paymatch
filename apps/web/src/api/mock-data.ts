import { evidenceReply } from '../sandbox/view'
import type { BotId, ConversationDetail, JobEvent, Message } from './types'

// Demo conversations only; invoice data lives in the sandbox (src/sandbox), real data comes from merchant-api /m/conversations.
const t = (time: string, day = '26') => `2026-11-${day}T${time}:00+07:00`
const base = { user_id: 'usr_owner', status: 'open' as const }
const blank = { citations: [], unverified_values: [], tables: [], proposed_actions: [] }

const user = (conversation_id: string, message_id: string, text: string, created_at: string): Message => ({
  ...blank, message_id, conversation_id, role: 'user', text, job_id: null, created_at,
})
const reply = (conversation_id: string, message_id: string, text: string, created_at: string, extra: Partial<Message> = {}): Message => ({
  ...blank, message_id, conversation_id, role: 'assistant', status: 'completed', text, job_id: null, created_at, ...extra,
})

// Read-only tool each bot reaches for first (docs/03-agents/agent-roster.md).
export const FIRST_TOOL: Record<BotId, string> = {
  'chief-accountant': 'invoices',
  procurement: 'price_check',
  'accounts-payable': 'three_way_match',
  'fraud-control': 'vendor_registry',
  tax: 'einvoice_portal',
  'branch-operations': 'utility_baseline',
  treasury: 'account_balance',
}

const STEP_MS = 380
const BOT_MS = 950

// Builds the event stream of one question job: plan, bots in staggered parallel, compose, done.
export function jobScript(bots: BotId[], start: number): JobEvent[] {
  const at = (ms: number) => new Date(start + ms).toISOString()
  const events: JobEvent[] = [{ event: 'supervisor.step', at: at(0) }]
  bots.forEach((bot_id, i) => {
    const t0 = 500 + i * STEP_MS
    events.push(
      { event: 'bot.started', bot_id, at: at(t0) },
      { event: 'bot.tool_called', bot_id, tool_id: FIRST_TOOL[bot_id], at: at(t0 + 250) },
      { event: 'bot.finished', bot_id, at: at(t0 + BOT_MS) },
    )
  })
  const end = 500 + (bots.length - 1) * STEP_MS + BOT_MS
  events.push({ event: 'supervisor.step', at: at(end + 100) }, { event: 'job.completed', at: at(end + 900) })
  return events.sort((a, b) => a.at.localeCompare(b.at))
}

export const SEEDED_JOBS: Record<string, JobEvent[]> = {
  job_q_101: jobScript(['procurement', 'accounts-payable', 'tax', 'fraud-control', 'treasury'], Date.parse(t('09:12')) + 5000),
  job_q_102: jobScript(['fraud-control'], Date.parse(t('09:42')) + 4000),
  job_q_103: jobScript(['branch-operations'], Date.parse(t('08:40')) + 4000),
  job_q_104: jobScript(['treasury'], Date.parse(t('09:45')) + 4000),
  job_q_105: jobScript(['fraud-control', 'tax'], Date.parse(t('09:22')) + 4000),
}

export function seedConversations(): ConversationDetail[] {
  return [
    {
      ...base,
      conversation_id: 'conv_cups',
      title: 'Vì sao hóa đơn cốc nhựa bị vàng?',
      context: { invoice_id: 'inv_cups_0412' },
      created_at: t('09:12'),
      updated_at: t('09:14'),
      messages: [
        user('conv_cups', 'msg_1', 'Vì sao hóa đơn cốc nhựa của Bao bì Minh Phát bị vàng? Có nên duyệt không?', t('09:12')),
        reply(
          'conv_cups',
          'msg_2',
          'Hóa đơn bị vàng vì quy cách đóng gói đổi: hợp đồng khung ghi 1.000 cái/thùng, hóa đơn ghi 800 cái/thùng. Đơn giá mỗi thùng chỉ giảm từ 1.150.000đ xuống 1.120.000đ nên giá mỗi cái tăng từ 1.150đ lên 1.400đ, tức +21,7% so với hợp đồng. Với 20 thùng, chuỗi trả thừa khoảng 4 triệu trước VAT.\n\n' +
            'Các phần khác đều khớp: phiếu nhập quán 2 xác nhận đủ 20 thùng, hóa đơn có trên cổng HĐĐT, tài khoản nhận đúng tài khoản đã xác minh trong danh bạ.\n\n' +
            'Duyệt là trả đúng số trên hóa đơn. Nếu không chấp nhận quy cách mới, bạn có thể từ chối và gửi NCC yêu cầu xuất hóa đơn điều chỉnh.',
          t('09:14'),
          {
            citations: [
              { tool_call_id: 'tc_price_check_1', values: ['800 cái/thùng', '1.000 cái/thùng', '1.150đ', '1.400đ', '+21,7%', '4 triệu'] },
              { tool_call_id: 'tc_three_way_1', values: ['20 thùng'] },
            ],
            tables: [
              {
                title: 'So với hợp đồng khung',
                columns: ['Nguồn', 'Quy cách', 'Giá / thùng', 'Giá / cái'],
                rows: [
                  ['Hợp đồng HĐ-MP-2026', '1.000 cái', '1.150.000đ', '1.150đ'],
                  ['Hóa đơn 0000412', '800 cái', '1.120.000đ', '1.400đ'],
                ],
                tool_call_id: 'tc_price_check_1',
              },
            ],
            proposed_actions: [
              { kind: 'open_invoice', target_ids: ['inv_cups_0412'], label: 'Mở hóa đơn' },
              { kind: 'open_approval_queue', target_ids: [], label: 'Mở hàng chờ duyệt' },
            ],
            job_id: 'job_q_101',
          },
        ),
        user('conv_cups', 'msg_1b', 'Tháng trước Minh Phát giao quy cách nào?', t('09:15')),
        reply(
          'conv_cups',
          'msg_2b',
          'Tháng 10 Minh Phát vẫn giao thùng 1.000 cái (hóa đơn 0000388, 10 thùng). Hóa đơn 0000412 là lần đầu đổi sang 800 cái, và NCC chưa gửi phụ lục hợp đồng nào.',
          t('09:15'),
          { citations: [{ tool_call_id: 'tc_price_check_2', values: ['1.000 cái', '10 thùng', '800 cái'] }] },
        ),
      ],
    },
    {
      ...base,
      conversation_id: 'conv_syrup',
      title: 'Vì sao hóa đơn si-rô quán 5 bị đỏ?',
      context: { invoice_id: 'inv_syrup_0007' },
      created_at: t('09:22'),
      updated_at: t('09:23'),
      messages: [
        user('conv_syrup', 'msg_9', 'Vì sao hóa đơn si-rô quán 5 bị đỏ?', t('09:22')),
        reply('conv_syrup', 'msg_10', '', t('09:23'), {
          ...evidenceReply('inv_syrup_0007'),
          proposed_actions: [{ kind: 'open_invoice', target_ids: ['inv_syrup_0007'], label: 'Mở hóa đơn' }],
          job_id: 'job_q_105',
        }),
      ],
    },
    {
      ...base,
      conversation_id: 'conv_fraud',
      title: 'Yêu cầu đổi TK của Sữa Đồng Xanh',
      context: { bot_id: 'fraud-control', invoice_id: 'inv_milk_1180' },
      created_at: t('09:42'),
      updated_at: t('09:43'),
      messages: [
        user('conv_fraud', 'msg_5', 'Sữa Đồng Xanh nhắn Zalo đổi tài khoản, có đáng ngờ không?', t('09:42')),
        reply(
          'conv_fraud',
          'msg_6',
          'Đáng ngờ. Yêu cầu đến qua Zalo, không qua email đã đăng ký, và tài khoản mới chưa có trong danh bạ. Hóa đơn 33,5 triệu đang bị khóa cho tới khi xác minh xong.\n\nĐể gỡ: gọi lại số điện thoại lưu trong hợp đồng (không dùng số trong tin nhắn), ghi bằng chứng, rồi bạn xác thực đổi tài khoản.',
          t('09:43'),
          {
            citations: [{ tool_call_id: 'tc_vendor_registry_1', values: ['33,5 triệu'] }],
            tables: evidenceReply('inv_milk_1180', 'fraud-control').tables,
            proposed_actions: [{ kind: 'open_account_change', target_ids: ['ven_milk'], label: 'Mở yêu cầu đổi tài khoản' }],
            job_id: 'job_q_102',
          },
        ),
      ],
    },
    {
      ...base,
      conversation_id: 'conv_water',
      title: 'Tiền nước quán 3 tăng bất thường',
      context: { bot_id: 'branch-operations' },
      created_at: t('08:40'),
      updated_at: t('08:41'),
      messages: [
        user('conv_water', 'msg_3', 'Tiền nước quán 3 tháng này sao cao vậy?', t('08:40')),
        reply(
          'conv_water',
          'msg_4',
          'Hóa đơn nước quán 3 là 4,2 triệu cho 80 m³, khoảng 6 lần trung vị 12 tháng (13 m³), trong khi doanh thu MoMo của quán không tăng. Có thể rò nước; nên nhờ quản lý quán kiểm tra đồng hồ trước khi duyệt.',
          t('08:41'),
          { citations: [{ tool_call_id: 'tc_utility_1', values: ['4,2 triệu', '80 m³', '6 lần', '13 m³'] }], job_id: 'job_q_103' },
        ),
      ],
    },
    { ...base, conversation_id: 'conv_treasury', title: 'Số dư cuối tuần', context: { bot_id: 'treasury' }, created_at: t('09:46'), updated_at: t('09:46'), messages: [
      user('conv_treasury', 'msg_7', 'Số dư có đủ trả các hóa đơn đến hạn tuần này không?', t('09:45')),
      reply('conv_treasury', 'msg_8', 'Đủ. Số dư hiện tại 182 triệu, các hóa đơn đến hạn đến Chủ nhật 29/11 tổng 82,3 triệu, trong đó 41,9 triệu đang bị khóa (sữa và si-rô).', t('09:46'), { citations: [{ tool_call_id: 'tc_balance_1', values: ['182 triệu', '82,3 triệu', '41,9 triệu'] }], job_id: 'job_q_104' }),
    ] },
  ]
}
