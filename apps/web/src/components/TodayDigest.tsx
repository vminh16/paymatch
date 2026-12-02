import { snapshotTime, sourceLabel } from '../labels'
import { BusinessHelp } from './BusinessHelp'
import { motion } from 'motion/react'
import { useState } from 'react'
import { useDailyDigest, type DailyDigest, type DigestDueDay, type DigestUpcomingPayment } from '../api/digest'
import { vietnamDate } from '../api/money'
import { operationMessage } from '../api/operation-errors'
import type { ProposedAction } from '../api/types'
import { cn } from '../lib/cn'
import { vnd } from '../lib/format'
import { readSession } from '../lib/session'
import type { ChatTarget } from '../lib/threads'
import { Section, Stat, type Pane } from './RightPane'
import { Button } from './ui/button'

const SEV_BAR_CLS: Record<string, string> = {
  green: 'bg-green',
  yellow: 'bg-[#e0a100]',
  red: 'bg-red',
  pending: 'bg-line',
}

function digestAssistantPrompt(d: DailyDigest) {
  return `Hôm nay có gì? Tóm tắt tình hình ngày ${vietnamDate(d.date)}: hóa đơn mới theo nguồn, phân bổ màu, khoản tự chi, hóa đơn bị chặn kèm lý do, hàng chờ duyệt và lịch đến hạn ${d.due_vs_balance.window_days} ngày tới so với số dư ví; dẫn chứng từng số liệu.`
}

type CardProps = {
  onAskAssistant: (title: string, prompt: string) => void
  onOpenDetail: () => void
  onAction: (action: ProposedAction) => void
}

export function TodayDigestCard({ onAskAssistant, onOpenDetail, onAction }: CardProps) {
  const role = readSession()?.user.role
  const query = useDailyDigest(undefined, !!role)

  if (!role) return null

  if (query.isPending && !query.data) {
    return (
      <section aria-label="Tóm tắt hôm nay" className="mb-4 rounded-2xl border border-line bg-surface p-4">
        <p role="status" className="text-sm text-muted">
          Đang tải tóm tắt hôm nay…
        </p>
      </section>
    )
  }

  if (query.error && !query.data) {
    return (
      <section aria-label="Tóm tắt hôm nay" className="mb-4 rounded-2xl border border-line bg-surface p-4">
        <p role="alert" className="text-sm text-red">
          Không tải được tóm tắt hôm nay. {operationMessage(query.error, 'read')}
        </p>
        <Button variant="outline" size="sm" className="mt-2" onClick={() => void query.refetch()}>
          Thử lại
        </Button>
      </section>
    )
  }

  const d = query.data
  if (!d) return null

  const ownerOrAccountant = role === 'owner' || role === 'accountant'
  const sourceSummary = d.new_by_source
    .filter((s) => s.count > 0)
    .map((s) => `${sourceLabel(s.source)}: ${s.count}`)
    .join(' · ')

  return (
    <section aria-label="Tóm tắt hôm nay" className="mb-4 rounded-2xl border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold">Hôm nay · {vietnamDate(d.date)}</h3>
          <p className="text-xs text-muted">Số liệu do hệ thống tính từ dữ liệu thật · cập nhật {snapshotTime(d.as_of)}</p>
        </div>
        <div className="ml-auto flex flex-wrap gap-1.5">
          <Button variant="outline" size="sm" onClick={onOpenDetail}>
            Xem chi tiết
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => onAskAssistant(`Hôm nay ${vietnamDate(d.date)}`, digestAssistantPrompt(d))}
          >
            Nhờ trợ lý nhận xét hôm nay
          </Button>
        </div>
      </div>

      {query.error && (
        <p role="alert" className="mt-2 text-xs text-red">
          Không tải lại được; đang hiện dữ liệu lần trước.{' '}
          <button type="button" className="underline" onClick={() => void query.refetch()}>
            Thử lại
          </button>
        </p>
      )}

      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat
          label="Mới hôm nay"
          value={vnd(d.new_today.total_vnd)}
          hint={sourceSummary ? `${d.new_today.count} HĐ · ${sourceSummary}` : `${d.new_today.count} hóa đơn`}
        />
        <Stat
          label="Tự chi hôm nay"
          value={vnd(d.auto_paid_today.total_vnd)}
          hint={`${d.auto_paid_today.count} khoản qua PayMatch`}
        />
        <Stat
          label="Chờ duyệt"
          value={vnd(d.awaiting_approval.total_vnd)}
          hint={`${d.awaiting_approval.count} hóa đơn`}
        />
        <Stat
          label="Bị chặn"
          value={vnd(d.blocked.total_vnd)}
          hint={`${d.blocked.count} hóa đơn · tách riêng`}
        />
      </div>

      {d.new_today.count > 0 && (
        <div className="mt-3">
          <div
            className="flex h-2 w-full overflow-hidden rounded-full bg-ground"
            aria-label="Phân bổ màu hóa đơn hôm nay"
          >
            {d.by_severity
              .filter((b) => b.share_pct > 0)
              .map((b) => (
                <motion.div
                  key={b.severity}
                  className={cn('h-full', SEV_BAR_CLS[b.severity])}
                  initial={{ width: 0 }}
                  animate={{ width: `${b.share_pct}%` }}
                  title={`${b.label}: ${b.count} hóa đơn`}
                />
              ))}
          </div>
          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
            {d.by_severity
              .filter((b) => b.count > 0)
              .map((b) => (
                <span key={b.severity} className="inline-flex items-center gap-1 whitespace-nowrap">
                  <span aria-hidden className={cn('size-2 rounded-full', SEV_BAR_CLS[b.severity])} />
                  {b.label}{b.severity !== 'pending' && <BusinessHelp concept={b.severity} />}: <strong className="font-medium text-ink tabular-nums">{b.count}</strong>
                </span>
              ))}
          </div>
        </div>
      )}

      <div className="mt-3 rounded-xl bg-ground px-3 py-2 text-xs leading-relaxed">
        {d.due_vs_balance.wallet_balance_vnd !== null ? (
          <p>
            Đến hạn {d.due_vs_balance.window_days} ngày tới ({vietnamDate(d.due_vs_balance.from)} –{' '}
            {vietnamDate(d.due_vs_balance.to)}):{' '}
            <strong className="whitespace-nowrap tabular-nums">{vnd(d.due_vs_balance.due.total_vnd)}</strong> (
            {d.due_vs_balance.due.count} HĐ) · Số dư ví <BusinessHelp concept="wallet" />:{' '}
            <strong className="whitespace-nowrap tabular-nums">{vnd(d.due_vs_balance.wallet_balance_vnd)}</strong>
            {d.due_vs_balance.remaining_vnd !== null && (
              <>
                {' '}
                · Còn lại:{' '}
                <strong
                  className={cn(
                    'whitespace-nowrap tabular-nums',
                    d.due_vs_balance.sufficient === false && 'text-red',
                  )}
                >
                  {vnd(d.due_vs_balance.remaining_vnd)}
                </strong>
              </>
            )}
            .
          </p>
        ) : (
          <p>
            Đến hạn {d.due_vs_balance.window_days} ngày tới (thuộc quán được giao):{' '}
            <strong className="whitespace-nowrap tabular-nums">{vnd(d.due_vs_balance.due.total_vnd)}</strong> (
            {d.due_vs_balance.due.count} hóa đơn).
          </p>
        )}
        <p className="mt-1 text-muted">{d.approval_guidance}</p>
      </div>

      {!!d.upcoming_payments?.length && <UpcomingNotice payments={d.upcoming_payments} total={d.upcoming?.total_vnd ?? null} onOpenDetail={onOpenDetail} />}

      {ownerOrAccountant && (d.awaiting_approval.count > 0 || d.blocked.count > 0 || d.can_bulk_approve) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {d.awaiting_approval.count > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => onAction({ kind: 'open_approval_queue', target_ids: [], label: 'Mở hàng chờ duyệt' })}
            >
              Mở hàng chờ duyệt ({d.awaiting_approval.count})
            </Button>
          )}
          {d.blocked.count > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => onAction({ kind: 'open_blocked_list', target_ids: [], label: 'Mở danh sách bị chặn' })}
            >
              Mở danh sách bị chặn ({d.blocked.count})
            </Button>
          )}
          {d.can_bulk_approve && (
            <Button
              variant="outline"
              size="sm"
              onClick={() =>
                onAction({
                  kind: 'preview_bulk_approval',
                  target_ids: d.bulk_eligible_invoice_ids,
                  label: 'Xem trước duyệt hàng loạt',
                })
              }
            >
              Xem trước duyệt hàng loạt ({d.bulk_eligible.count})
            </Button>
          )}
        </div>
      )}
    </section>
  )
}

export function TodayDigestPane({
  onPane,
  onChat,
}: {
  onPane: (p: Pane) => void
  onChat: (t: ChatTarget) => void
}) {
  const role = readSession()?.user.role
  const [selectedDate, setSelectedDate] = useState<string | undefined>(undefined)
  const query = useDailyDigest(selectedDate, !!role)

  if (!role) return null

  if (query.isPending && !query.data) {
    return (
      <p role="status" className="p-5 text-sm text-muted">
        Đang tải tóm tắt hôm nay…
      </p>
    )
  }

  if (query.error && !query.data) {
    return (
      <div className="space-y-2 p-5">
        <p role="alert" className="text-sm text-red">
          Không tải được tóm tắt hôm nay. {operationMessage(query.error, 'read')}
        </p>
        <Button variant="outline" onClick={() => void query.refetch()}>
          Tải lại dữ liệu
        </Button>
      </div>
    )
  }

  const d = query.data
  if (!d) return null
  const ownerOrAccountant = role === 'owner' || role === 'accountant'

  return (
    <>
      <div className="space-y-3 border-b border-line px-5 py-4">
        <label className="flex items-center justify-between gap-2 text-sm">
          <span>Ngày nghiệp vụ</span>
          <input
            type="date"
            value={selectedDate ?? d.date}
            onChange={(e) => setSelectedDate(e.target.value || undefined)}
            className="rounded-lg border border-line bg-surface px-2 py-1 text-sm"
          />
        </label>
        {query.isFetching && (
          <p role="status" className="text-xs text-muted">
            Đang cập nhật dữ liệu…
          </p>
        )}
        {query.error && (
          <p role="alert" className="text-xs text-red">
            Không tải lại được; đang hiện dữ liệu lần trước.{' '}
            <button type="button" className="underline" onClick={() => void query.refetch()}>
              Thử lại
            </button>
          </p>
        )}
        <div className="grid grid-cols-2 gap-2">
          <Stat label="Mới hôm nay" value={vnd(d.new_today.total_vnd)} hint={`${d.new_today.count} hóa đơn`} />
          <Stat
            label="Tự chi hôm nay"
            value={vnd(d.auto_paid_today.total_vnd)}
            hint={`${d.auto_paid_today.count} khoản`}
          />
          <Stat
            label="Chờ duyệt hiện tại"
            value={vnd(d.awaiting_approval.total_vnd)}
            hint={`${d.awaiting_approval.count} hóa đơn`}
          />
          <Stat label="Bị chặn hiện tại" value={vnd(d.blocked.total_vnd)} hint={`${d.blocked.count} hóa đơn`} />
        </div>
        <Button
          variant="primary"
          className="w-full"
          onClick={() =>
            onChat({
              botId: 'chief-accountant',
              fresh: true,
              title: `Hôm nay ${vietnamDate(d.date)}`,
              preparedText: digestAssistantPrompt(d),
            })
          }
        >
          Nhờ trợ lý nhận xét hôm nay
        </Button>
      </div>

      <Section title="Hóa đơn mới theo nguồn">
        <ul className="space-y-1.5 text-sm">
          {d.new_by_source.map((s) => (
            <li key={s.source} className="flex items-center justify-between gap-2">
              <span>{sourceLabel(s.source)}</span>
              <span className="whitespace-nowrap tabular-nums text-muted">
                {s.count} HĐ · <strong className="font-medium text-ink">{vnd(s.total_vnd)}</strong>
              </span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Phân bổ theo màu (hóa đơn mới)">
        <div className="space-y-2 text-sm">
          {d.by_severity.map((b) => (
            <div key={b.severity}>
              <div className="flex items-center justify-between gap-2 text-xs">
                <span>{b.label}{b.severity !== 'pending' && <BusinessHelp concept={b.severity} />}</span>
                <span className="whitespace-nowrap tabular-nums">
                  {b.count} HĐ · {vnd(b.total_vnd)} ({b.share_pct.toLocaleString('vi-VN')}%)
                </span>
              </div>
              <div className="mt-1 h-2 w-full overflow-hidden rounded bg-ground">
                <motion.div
                  className={cn('h-full rounded', SEV_BAR_CLS[b.severity])}
                  initial={{ width: 0 }}
                  animate={{ width: `${b.share_pct}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </Section>

      <Section title={`Đến hạn ${d.due_vs_balance.window_days} ngày tới so với số dư`}>
        <div className="grid grid-cols-1 gap-2">
          <Stat
            label="Tổng đến hạn trong kỳ"
            value={vnd(d.due_vs_balance.due.total_vnd)}
            hint={`${d.due_vs_balance.due.count} hóa đơn · ${vietnamDate(d.due_vs_balance.from)} đến ${vietnamDate(d.due_vs_balance.to)}`}
          />
          {d.due_vs_balance.wallet_balance_vnd !== null && (
            <>
              <Stat
                label="Số dư ví MoMo Doanh Nghiệp"
                value={vnd(d.due_vs_balance.wallet_balance_vnd)}
                hint={d.due_vs_balance.wallet_as_of ? `Cập nhật ${vietnamDate(d.due_vs_balance.wallet_as_of)}` : undefined}
              />
              <Stat
                label="Còn lại sau khi trả hết"
                value={vnd(d.due_vs_balance.remaining_vnd)}
                hint={
                  d.due_vs_balance.sufficient === true
                    ? 'Đủ số dư cho các khoản đến hạn'
                    : d.due_vs_balance.sufficient === false
                      ? 'Cần bổ sung tiền vào ví'
                      : 'Chưa đủ số tiền trên chứng từ'
                }
              />
            </>
          )}
        </div>
        <div className="mt-3">
          <DueDaysChart days={d.due_vs_balance.days} />
        </div>
      </Section>

      <Section title="Sắp trừ tiền">
        {!d.upcoming_payments?.length ? (
          <p className="text-sm text-muted">Chưa có khoản nào đã duyệt chờ chi.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {d.upcoming_payments.map((p) => (
              <li key={p.invoice_id} className="border-b border-line pb-2 last:border-b-0">
                <p className="font-medium">
                  {p.vendor_name} · <span className="whitespace-nowrap tabular-nums">{vnd(p.amount_vnd)}</span>
                </p>
                <p className="text-xs text-muted">
                  Hóa đơn {p.number} · {p.scheduled_for ? `trừ tiền ngày ${vietnamDate(p.scheduled_for)}` : 'đang xếp lịch chi'} ·{' '}
                  {p.by_mandate ? 'quy tắc tự chi đã duyệt, chưa ai bấm duyệt' : 'đã có người duyệt'}
                </p>
                <Button variant="outline" size="sm" className="mt-1" onClick={() => onPane({ kind: 'invoice', invoiceId: p.invoice_id })}>
                  Xem hoặc hủy lịch chi
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Tự chi đã trả hôm nay">
        {d.auto_paid_payments.length === 0 ? (
          <p className="text-sm text-muted">Chưa có khoản tự chi nào trong ngày.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {d.auto_paid_payments.map((p, idx) => (
              <li key={`${p.invoice_id}-${idx}`} className="border-b border-line pb-2 last:border-b-0">
                <p className="font-medium">
                  {p.vendor_name} · <span className="whitespace-nowrap tabular-nums">{vnd(p.amount_vnd)}</span>
                </p>
                <p className="text-xs text-muted">
                  Hóa đơn {p.number} · {vietnamDate(p.settled_at)} · {p.source_label}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-1"
                  onClick={() => onPane({ kind: 'invoice', invoiceId: p.invoice_id })}
                >
                  Xem hóa đơn
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title="Hóa đơn bị chặn hiện tại"
        action={
          ownerOrAccountant && d.blocked.count > 0 ? (
            <button
              type="button"
              className="text-xs font-medium text-ink underline"
              onClick={() => onPane({ kind: 'queue', filter: 'blocked' })}
            >
              Mở danh sách
            </button>
          ) : undefined
        }
      >
        {d.blocked_invoices.length === 0 ? (
          <p className="text-sm text-muted">Không có hóa đơn nào đang bị chặn.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {d.blocked_invoices.map((inv) => (
              <li key={inv.invoice_id} className="border-b border-line pb-2 last:border-b-0 [overflow-wrap:anywhere]">
                <p className="font-medium">
                  {inv.vendor_name} · <span className="whitespace-nowrap tabular-nums">{vnd(inv.amount_vnd)}</span>
                </p>
                <p className="text-xs text-muted">
                  {[inv.symbol, inv.number, inv.store_name].filter(Boolean).join(' · ')}
                </p>
                <p className="mt-0.5 text-xs text-red">{inv.reason_labels.join(' · ')}</p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-1"
                  onClick={() => onPane({ kind: 'invoice', invoiceId: inv.invoice_id })}
                >
                  Xem hóa đơn
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section
        title="Chờ duyệt hiện tại"
        action={
          ownerOrAccountant && d.awaiting_approval.count > 0 ? (
            <button
              type="button"
              className="text-xs font-medium text-ink underline"
              onClick={() => onPane({ kind: 'queue' })}
            >
              Mở hàng chờ
            </button>
          ) : undefined
        }
      >
        <p className="mb-2 text-xs text-muted">{d.approval_guidance}</p>
        {d.can_bulk_approve && (
          <Button
            variant="outline"
            size="sm"
            className="mb-2 w-full"
            onClick={() => onPane({ kind: 'bulk', invoiceIds: d.bulk_eligible_invoice_ids })}
          >
            Xem trước duyệt hàng loạt ({d.bulk_eligible.count} HĐ · {vnd(d.bulk_eligible.total_vnd)})
          </Button>
        )}
        {d.awaiting_approval_invoices.length === 0 ? (
          <p className="text-sm text-muted">Không có hóa đơn chờ duyệt.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {d.awaiting_approval_invoices.map((inv) => (
              <li key={inv.invoice_id} className="border-b border-line pb-2 last:border-b-0 [overflow-wrap:anywhere]">
                <p className="font-medium">
                  {inv.vendor_name} · <span className="whitespace-nowrap tabular-nums">{vnd(inv.amount_vnd)}</span>
                </p>
                <p className="text-xs text-muted">
                  {[inv.symbol, inv.number, inv.store_name].filter(Boolean).join(' · ')}
                  {inv.due_on ? ` · hạn ${vietnamDate(inv.due_on)}` : ''}
                </p>
                {inv.reason_labels.length > 0 && (
                  <p className="mt-0.5 text-xs text-amber">{inv.reason_labels.join(' · ')}</p>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-1"
                  onClick={() => onPane({ kind: 'invoice', invoiceId: inv.invoice_id })}
                >
                  Xem hóa đơn
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <p className="px-5 py-4 text-xs text-muted">{d.scope_note}</p>
    </>
  )
}

function DueDaysChart({ days }: { days: DigestDueDay[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const selected = hover === null ? null : days[hover]
  if (days.length === 0) return null
  return (
    <figure aria-label="Lịch đến hạn theo ngày" className="relative min-w-0">
      <div className="flex h-28 items-end gap-1 border-b border-line">
        {days.map((day, index) => (
          <button
            key={day.date}
            type="button"
            aria-label={`${vietnamDate(day.date)}: ${vnd(day.total_vnd)} · ${day.count} hóa đơn`}
            onMouseEnter={() => setHover(index)}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(index)}
            onBlur={() => setHover(null)}
            className="flex h-full min-w-0 flex-1 items-end justify-center focus-visible:outline-2 focus-visible:outline-accent"
          >
            <motion.span
              className="w-full max-w-8 rounded-t bg-accent"
              initial={{ height: 0 }}
              animate={{ height: `${day.height_pct}%` }}
            />
          </button>
        ))}
      </div>
      <div className="mt-1 flex gap-1">
        {days.map((day) => (
          <span key={day.date} className="min-w-0 flex-1 text-center text-[10px] text-muted tabular-nums">
            <span className="sr-only">{vietnamDate(day.date)}</span>
            {day.date.slice(8)}/{day.date.slice(5, 7)}
          </span>
        ))}
      </div>
      {selected && (
        <div role="tooltip" className="pointer-events-none absolute top-1 left-0 rounded-lg bg-ink p-2 text-xs text-surface">
          {vietnamDate(selected.date)} · {vnd(selected.total_vnd)} · {selected.count} hóa đơn
        </div>
      )}
    </figure>
  )
}

// Auto-pay must never be silent: say what will leave the wallet, when, and that it can still be stopped.
function UpcomingNotice({ payments, total, onOpenDetail }: { payments: DigestUpcomingPayment[]; total: number | null; onOpenDetail?: () => void }) {
  const auto = payments.filter((p) => p.by_mandate).length
  const first = payments.find((p) => p.scheduled_for)?.scheduled_for
  return (
    <div role="note" aria-label="Sắp trừ tiền" className="mt-3 rounded-xl border border-line px-3 py-2 text-xs leading-relaxed">
      <p>
        <strong>Sắp trừ tiền:</strong> {payments.length} khoản · <strong className="whitespace-nowrap tabular-nums">{vnd(total)}</strong>
        {first && <> · sớm nhất ngày {vietnamDate(first)}</>}
        {auto > 0 && <> · {auto} khoản do quy tắc tự chi duyệt</>}.
      </p>
      <p className="mt-1 text-muted">Bạn vẫn hủy được từng khoản trước ngày chi.</p>
      {onOpenDetail && <Button variant="outline" size="sm" className="mt-2" onClick={onOpenDetail}>Xem các khoản sắp chi</Button>}
    </div>
  )
}
