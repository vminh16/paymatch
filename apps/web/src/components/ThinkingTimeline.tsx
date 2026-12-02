import { displayText } from '../lib/display-text'
import { Check, ChevronUp, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { useJobProgress } from '../api/queries'
import type { BotId, JobEvent } from '../api/types'
import { BOT_IDS, BOTS } from '../bots'
import { cn } from '../lib/cn'
import { buildWorkSteps, type Step } from '../lib/job-steps'
import { BotAvatar } from './BotAvatar'

export const TOOL_LABEL: Record<string, string> = {
  invoices: 'đọc hóa đơn',
  vendor_contracts: 'xem hợp đồng nhà cung cấp',
  price_check: 'so đơn giá với hợp đồng',
  price_history: 'xem lịch sử giá mua',
  purchase_orders: 'xem đơn đặt hàng',
  goods_receipts: 'xem phiếu nhập kho',
  payables_ledger: 'xem sổ công nợ',
  three_way_match: 'đối chiếu PO, phiếu nhập, hóa đơn',
  inbox: 'đọc email liên quan',
  chat_messages: 'đọc tin nhắn liên quan',
  vendor_registry: 'kiểm tài khoản trong danh bạ NCC',
  cross_alerts: 'kiểm tra cảnh báo chéo',
  official_fraud_list: 'tra danh sách gian lận chính thức',
  einvoice_portal: 'tra cổng hóa đơn điện tử',
  tax_id_lookup: 'tra mã số thuế',
  tax_risk_list: 'tra danh sách rủi ro thuế',
  utility_bills: 'xem hóa đơn điện nước',
  utility_baseline: 'so điện nước với 12 tháng trước',
  momo_revenue: 'xem doanh thu MoMo',
  account_balance: 'xem số dư và hạn trả',
  spending_limits: 'kiểm tra hạn mức chi',
  payment_policy_preview: 'xem trước kết quả kiểm tra chi tiền',
  invoice_search: 'tìm hóa đơn',
  invoice_explain: 'xem giải thích về hóa đơn',
  spending_summary: 'xem tổng chi',
  vendor_stats: 'xem thống kê nhà cung cấp',
  price_trend: 'xem xu hướng giá',
  queue_status: 'xem hàng chờ duyệt',
  utility_summary: 'xem tổng hợp tiền điện nước',
  payment_history: 'xem lịch sử thanh toán',
  daily_digest: 'tổng hợp tình hình trong ngày',
  bot_memory: 'xem ghi nhớ của bot',
  ...Object.fromEntries(BOT_IDS.filter((id) => id !== 'chief-accountant').map((id) => [`ask_${id}`, `hỏi ${BOTS[id].name}`])),
}

function stepText(step: Step): { who: BotId; running: string; done: string } {
  if (step.kind !== 'bot' && step.kind !== 'tool') {
    return step.kind === 'plan'
      ? { who: 'chief-accountant', running: 'Kế toán trưởng đang đọc câu hỏi, chọn bot cần hỏi…', done: 'Kế toán trưởng chọn bot cần hỏi' }
      : { who: 'chief-accountant', running: 'Kế toán trưởng đang viết câu trả lời, kiểm từng con số…', done: 'Kế toán trưởng viết câu trả lời, số liệu có nguồn' }
  }
  const tool = step.tool_id
  const task = tool ? (Object.hasOwn(TOOL_LABEL, tool) ? TOOL_LABEL[tool] : 'tra cứu dữ liệu') : 'nhận việc'
  const name = (BOTS[step.bot_id]?.name ?? 'Trợ lý')
  return { who: step.bot_id, running: `${name} đang ${task}…`, done: `${name} ${task}` }
}

const seconds = (events: JobEvent[]) => {
  // Progress timestamps share the runtime clock; completion uses the demo clock.
  const times = events.filter((e) => e.event !== 'job.completed').map((e) => Date.parse(e.at))
  if (times.length < 2 || times.some((t, i) => !Number.isFinite(t) || (i > 0 && t < times[i - 1]))) return null
  const ms = times.at(-1)! - times[0]
  return `${(ms / 1000).toLocaleString('vi-VN', { maximumFractionDigits: 1 })} giây`
}

export function ThinkingTimeline({ jobId, pending, conversationId }: { jobId: string; pending: boolean; conversationId?: string }) {
  const progress = useJobProgress(jobId, conversationId, !pending)
  const steps = buildWorkSteps(progress.events)
  return <>
    <Timeline steps={steps} live={pending} duration={pending ? null : seconds(progress.events)} />
    {pending && progress.draft && <div className="mt-2 text-sm whitespace-pre-line"><p className="font-medium">Bản nháp chưa kiểm nguồn</p>{displayText(progress.draft)}</div>}
  </>
}

// One block for both phases: open while the bots work, folded to a summary once the answer is in.
function Timeline({ steps, live, duration }: { steps: Step[]; live: boolean; duration: string | null }) {
  const [userOpen, setUserOpen] = useState<boolean | null>(null)
  const open = userOpen ?? live
  const bots = [...new Set(steps.map((s) => stepText(s).who))]
  const stateOf = (bot: BotId) => {
    const own = steps.filter((s) => stepText(s).who === bot)
    return own.some((s) => s.status === 'failed') ? 'failed' : own.every((s) => s.status === 'done') ? 'done' : live ? 'working' : 'unconfirmed'
  }
  const current = [...steps].reverse().find((s) => s.status === 'running')
  const title = live
    ? current ? stepText(current).running : steps.length ? 'Đang chuyển sang bước tiếp theo…' : 'Đang nhận câu hỏi…'
    : `Đã làm gì · ${steps.length} bước${duration ? ` · ${duration}` : ''}`
  return (
    <div role={live ? 'status' : undefined} className="mt-1.5">
      <button
        onClick={() => setUserOpen(!open)}
        aria-expanded={open}
        aria-label={`${title}. ${open ? 'Thu gọn' : 'Mở'} các bước`}
        className="-ml-1.5 flex items-center gap-2 rounded-lg px-1.5 py-1 text-left text-[13px] text-muted hover:bg-hover hover:text-ink"
      >
        {live && <span aria-hidden className="size-2 shrink-0 animate-pulse rounded-full bg-accent" />}
        <span>{title}</span>
        <ChevronUp size={15} aria-hidden className={cn('shrink-0 transition-transform duration-200', !open && 'rotate-180')} />
      </button>
      {bots.length > 0 && <ul aria-label="Bot đang tham gia" className="mt-1 flex flex-wrap gap-1.5">
        {bots.map((b) => {
          const state = stateOf(b)
          const working = state === 'working'
          return <li key={b} className={cn('flex items-center gap-1.5 rounded-full border py-0.5 pr-2.5 pl-0.5 text-xs', working ? 'border-accent/40 bg-accent/10 text-ink' : 'border-line text-muted')}>
            <BotAvatar id={b} size={20} animated={working} mood={working ? 'thinking' : 'idle'} />
            {BOTS[b]?.name ?? 'Trợ lý'}
            <span className="sr-only">{{ working: 'đang làm', done: 'đã xong', failed: 'gặp lỗi', unconfirmed: 'chưa xác nhận xong' }[state]}</span>
            {state === 'done' && <Check size={12} aria-hidden className="text-green" />}
            {state === 'failed' && <X size={12} aria-hidden className="text-red" />}
          </li>
        })}
      </ul>}
      {/* grid-rows 0fr→1fr animates height without measuring, so it stays smooth. */}
      <div className={cn('grid transition-[grid-template-rows,opacity] duration-300 ease-out', open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0')}>
        <ol className="relative overflow-hidden" inert={!open}>
          <span aria-hidden className="absolute top-4 bottom-4 left-[19px] w-px bg-line" />
          <AnimatePresence initial={false}>
            {steps.map((step, i) => {
              const text = stepText(step)
              return (
                <motion.li key={i} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22 }} className="relative flex items-center gap-3 py-1.5 pl-1">
                  <span className="relative z-10 rounded-full bg-canvas p-0.5">
                    <BotAvatar id={text.who} size={28} animated={live && step.status === 'running'} mood={live && step.status === 'running' ? 'thinking' : 'idle'} />
                  </span>
                  <span className="text-sm text-muted">{step.status !== 'running' ? text.done : live ? text.running : `${BOTS[text.who]?.name ?? 'Trợ lý'} · Chưa có xác nhận hoàn tất`}</span>
                  {step.status === 'failed' ? <X size={15} aria-label="lỗi" className="text-red" /> : step.status === 'done' ? <Check size={15} aria-label="xong" className="text-green" /> : null}
                </motion.li>
              )
            })}
          </AnimatePresence>
        </ol>
      </div>
    </div>
  )
}
