import { displayText } from '../lib/display-text'
import { Check, ChevronRight, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { useJobProgress } from '../api/queries'
import type { BotId, JobEvent } from '../api/types'
import { BOT_IDS, BOTS } from '../bots'
import { cn } from '../lib/cn'
import { buildSteps, type Step } from '../lib/job-steps'
import { BotAvatar } from './BotAvatar'

const SPOTLIGHT_MS = 1100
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
  if (step.kind !== 'bot') {
    return step.kind === 'plan'
      ? { who: 'chief-accountant', running: 'Đọc câu hỏi, chọn bot cần hỏi', done: 'Chọn bot cần hỏi' }
      : { who: 'chief-accountant', running: 'Viết câu trả lời, kiểm từng con số', done: 'Viết câu trả lời, số liệu có nguồn' }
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
  const steps = buildSteps(progress.events)
  if (pending) return <>
    <LiveStatus steps={steps} />
    {progress.draft && <div className="mt-2 text-sm whitespace-pre-line"><p className="font-medium">Bản nháp chưa kiểm nguồn</p>{displayText(progress.draft)}</div>}
  </>
  if (!steps.some((s) => s.kind === 'bot')) return null
  return <Trace steps={steps} duration={seconds(progress.events)} />
}

// While working: one line that hops between the bots currently running, so the team visibly takes turns.
function LiveStatus({ steps }: { steps: Step[] }) {
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const timer = window.setInterval(() => setTick((t) => t + 1), SPOTLIGHT_MS)
    return () => window.clearInterval(timer)
  }, [])

  const running = steps.filter((s) => s.status === 'running')
  const current = running.length > 0 ? running[tick % running.length] : steps.at(-1)
  const text = current ? stepText(current) : { who: 'chief-accountant' as BotId, running: 'Đang nhận câu hỏi…', done: '' }
  const asked = steps.filter((s): s is Extract<Step, { kind: 'bot' }> => s.kind === 'bot')

  return (
    <div role="status" className="mt-2 flex items-center gap-3">
      <span className="grid size-11 place-items-center">
        <AnimatePresence mode="wait" initial={false}>
          <motion.span
            key={text.who}
            initial={{ opacity: 0, scale: 0.6, y: 6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.6, y: -6 }}
            transition={{ duration: 0.22 }}
          >
            <BotAvatar id={text.who} size={42} mood="thinking" />
          </motion.span>
        </AnimatePresence>
      </span>
      <div className="min-w-0">
        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={text.running}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18 }}
            className="truncate text-sm font-medium"
          >
            {text.running}
          </motion.p>
        </AnimatePresence>
        {asked.length > 0 && (
          <div className="mt-1 flex items-center gap-1.5">
            {asked.map((s) => (
              <span key={s.bot_id} title={(BOTS[s.bot_id]?.name ?? 'Trợ lý')} className={cn('relative transition-opacity duration-300', s.status === 'running' ? 'opacity-100' : 'opacity-50')}>
                <BotAvatar id={s.bot_id} size={22} animated={false} />
                {s.status === 'done' && <Check size={10} strokeWidth={3.5} aria-hidden className="absolute -right-1 -bottom-0.5 rounded-full bg-green p-px text-surface" />}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// After the answer: a quiet summary line that unfolds into the full step list.
function Trace({ steps, duration }: { steps: Step[]; duration: string | null }) {
  const [open, setOpen] = useState(false)
  const bots = steps.flatMap((s) => (s.kind === 'bot' ? [s.bot_id] : []))
  return (
    <div className="mt-1.5">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        title={bots.map((b) => (BOTS[b]?.name ?? 'Trợ lý')).join(', ')}
        className="-ml-1.5 flex items-center gap-2 rounded-lg px-1.5 py-1 text-[13px] text-muted hover:bg-hover hover:text-ink"
      >
        <span className="flex -space-x-1.5">
          {bots.map((b) => (
            <BotAvatar key={b} id={b} size={24} animated={false} className="rounded-full bg-canvas ring-2 ring-canvas" />
          ))}
        </span>
        <span>
          Đã hỏi {bots.length} bot{duration && ` · ${duration}`}
        </span>
        <ChevronRight size={15} aria-hidden className={cn('transition-transform duration-200', open && 'rotate-90')} />
      </button>

      {/* grid-rows 0fr→1fr animates height without measuring, so it stays smooth. */}
      <div className={cn('grid transition-[grid-template-rows,opacity] duration-300 ease-out', open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0')}>
        <ol className="relative overflow-hidden" inert={!open}>
          <span aria-hidden className="absolute top-4 bottom-4 left-[19px] w-px bg-line" />
          {steps.map((step, i) => {
            const text = stepText(step)
            return (
              <li key={step.kind === 'bot' ? step.bot_id : `${step.kind}-${i}`} className="relative flex items-center gap-3 py-1.5 pl-1">
                <span className="relative z-10 rounded-full bg-canvas p-0.5">
                  <BotAvatar id={text.who} size={28} animated={false} />
                </span>
                <span className="text-sm text-muted">{step.status === 'running' ? `${BOTS[text.who]?.name ?? 'Trợ lý'} · Chưa có xác nhận hoàn tất` : text.done}</span>
                {step.status === 'failed' ? <X size={15} aria-label="lỗi" className="text-red" /> : step.status === 'done' ? <Check size={15} aria-label="xong" className="text-green" /> : null}
              </li>
            )
          })}
        </ol>
      </div>
    </div>
  )
}
