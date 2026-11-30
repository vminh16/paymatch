import { useInfiniteQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { listSources, type MerchantSourcesResponse, type SourceItem, type SourceType } from '../api/digest'
import { operationMessage } from '../api/operation-errors'
import { vietnamDate } from '../api/money'
import { STATUS_LABEL } from '../labels'
import { cn } from '../lib/cn'
import { readSession } from '../lib/session'
import { Button } from './ui/button'

type FilterKey = 'all' | SourceType

const FILTERS: { id: FilterKey; label: string }[] = [
  { id: 'all', label: 'Tất cả' },
  { id: 'email', label: 'Email' },
  { id: 'utility_bill', label: 'Điện nước' },
  { id: 'chat', label: 'Zalo' },
  { id: 'upload', label: 'Tải lên' },
]

const PAGE_SIZE = 25

type Props = {
  onOpenInvoice: (invoiceId: string) => void
}

export function SourcesList({ onOpenInvoice }: Props) {
  const userId = readSession()?.user.user_id ?? ''
  const [filter, setFilter] = useState<FilterKey>('all')

  // useInfiniteQuery refreshes ALL loaded pages sequentially on ['sources'] invalidation
  // so SSE arrivals never leave later pages stale, shifted, or hidden.
  const query = useInfiniteQuery<MerchantSourcesResponse, Error, { pages: MerchantSourcesResponse[] }, [string, string, FilterKey], string | undefined>({
    queryKey: ['sources', userId, filter],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) =>
      listSources({
        type: filter === 'all' ? undefined : filter,
        limit: PAGE_SIZE,
        cursor: pageParam,
      }),
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
    enabled: !!userId,
    retry: false,
  })

  const pages = query.data?.pages ?? []
  const seen = new Set<string>()
  const items: SourceItem[] = []
  for (const page of pages) {
    for (const item of page.items) {
      const key = `${item.source_type}-${item.source_id}`
      if (!seen.has(key)) {
        seen.add(key)
        items.push(item)
      }
    }
  }
  const counts = pages[0]?.counts
  const truncationNotice = pages[0]?.truncation_notice ?? null

  return (
    <div className="pt-1">
      <div className="mb-2 flex flex-wrap gap-1 px-1" role="group" aria-label="Lọc theo loại nguồn">
        {FILTERS.map((f) => {
          const count = counts ? counts[f.id] : null
          const active = filter === f.id
          return (
            <button
              key={f.id}
              type="button"
              aria-pressed={active}
              onClick={() => setFilter(f.id)}
              className={cn(
                'rounded-lg border px-2 py-1 text-xs font-medium whitespace-nowrap transition-colors',
                active
                  ? 'border-ink bg-ink text-surface'
                  : 'border-line bg-surface text-muted hover:bg-hover hover:text-ink',
              )}
            >
              {f.label}
              {count !== null && <span className="ml-1 tabular-nums opacity-80">({count})</span>}
            </button>
          )
        })}
      </div>

      <p className="mx-1 mb-2 rounded-lg border border-amber/40 bg-amber-soft/50 px-2.5 py-1.5 text-[11.5px] leading-snug text-ink">
        Dữ liệu nguồn ngoài (chưa tin cậy): hiển thị nguyên văn dạng chữ, không tách trộn với số tiền tin cậy.
      </p>

      {truncationNotice && (
        <p role="status" className="mx-1 mb-2 rounded-lg border border-line bg-ground px-2.5 py-1.5 text-[11.5px] text-muted">
          {truncationNotice}
        </p>
      )}

      {query.isPending && pages.length === 0 && (
        <p role="status" className="p-3 text-sm text-muted">
          Đang tải nguồn đầu vào…
        </p>
      )}

      {query.error && pages.length === 0 && (
        <div className="space-y-2 p-3">
          <p role="alert" className="text-sm text-red">
            Không tải được nguồn đầu vào. {operationMessage(query.error, 'read')}
          </p>
          <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
            Thử lại
          </Button>
        </div>
      )}

      {query.error && pages.length > 0 && !query.isFetchNextPageError && (
        <p role="alert" className="px-2 py-1.5 text-xs text-red">
          Không tải lại được; đang hiện dữ liệu lần trước.{' '}
          <button type="button" className="underline" onClick={() => void query.refetch()}>
            Thử lại
          </button>
        </p>
      )}

      {pages.length > 0 && items.length === 0 && (
        <p className="px-2.5 py-3 text-sm text-muted">Chưa có nguồn đầu vào nào trong mục này.</p>
      )}

      {items.length > 0 && (
        <ul className="space-y-2 px-1">
          {items.map((item) => (
            <SourceRow key={`${item.source_type}-${item.source_id}`} item={item} onOpenInvoice={onOpenInvoice} />
          ))}
        </ul>
      )}

      {query.isFetchNextPageError && (
        <p role="alert" className="px-2 py-2 text-xs text-red">
          Không tải thêm được. {operationMessage(query.error, 'read')}
        </p>
      )}

      {query.hasNextPage && (
        <div className="px-1 pt-2">
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
          >
            {query.isFetchingNextPage ? 'Đang tải thêm…' : 'Xem thêm nguồn'}
          </Button>
        </div>
      )}
    </div>
  )
}

function SourceRow({ item, onOpenInvoice }: { item: SourceItem; onOpenInvoice: (invoiceId: string) => void }) {
  const [expanded, setExpanded] = useState(false)
  const contentText = item.content?.text ?? ''
  const isLong = contentText.length > 140
  const invoiceDocLabel = [item.invoice_symbol, item.invoice_number].filter((p) => p && p.trim()).join(' · ')
  const timeLabel = item.received_at
    ? vietnamDate(item.received_at)
    : item.period_label
      ? `Kỳ hóa đơn: ${item.period_label}`
      : 'Chưa rõ thời gian nhận'

  return (
    <li className="min-w-0 rounded-xl border border-line bg-surface p-2.5 text-xs [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="shrink-0 whitespace-nowrap rounded-md bg-ground px-1.5 py-0.5 font-medium text-ink">
          {item.source_label}
        </span>
        <span className="shrink-0 whitespace-nowrap rounded-md bg-amber-soft px-1.5 py-0.5 text-[11px] font-medium text-amber">
          Chưa tin cậy
        </span>
        <span className="ml-auto shrink-0 whitespace-nowrap text-[11px] text-muted tabular-nums">
          {timeLabel}
        </span>
      </div>

      {/* Render strictly as plain escaped text; never HTML. */}
      <p className="mt-1.5 font-medium text-ink">{item.title.text}</p>
      {item.sender?.text && <p className="mt-0.5 text-[11.5px] text-muted">Từ: {item.sender.text}</p>}

      {contentText && (
        <div className="mt-1.5 rounded-lg bg-ground px-2 py-1.5 text-[12px] leading-relaxed whitespace-pre-wrap text-ink">
          {isLong && !expanded ? `${contentText.slice(0, 140)}…` : contentText}
          {isLong && (
            <button
              type="button"
              onClick={() => setExpanded((e) => !e)}
              className="mt-1 block text-[11.5px] font-medium text-muted underline hover:text-ink"
            >
              {expanded ? 'Thu gọn' : 'Xem nguyên văn'}
            </button>
          )}
        </div>
      )}

      <p className="mt-1.5 text-[11px] text-muted">{item.untrusted_notice}</p>

      <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-line pt-2">
        {item.invoice_id ? (
          <Button
            variant="outline"
            size="sm"
            className="h-auto py-1 text-xs whitespace-normal"
            onClick={() => onOpenInvoice(item.invoice_id!)}
          >
            {invoiceDocLabel ? `Mở hóa đơn · ${invoiceDocLabel}` : 'Mở hóa đơn liên quan'}
            {item.invoice_status ? ` (${STATUS_LABEL[item.invoice_status]})` : ''}
          </Button>
        ) : (
          <span className="text-[11.5px] text-muted">Chưa tạo hóa đơn</span>
        )}
        {item.store_name && <span className="text-[11px] text-muted">{item.store_name}</span>}
      </div>
    </li>
  )
}
