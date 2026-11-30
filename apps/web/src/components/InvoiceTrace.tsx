import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import { ApiError } from '../api/http'
import { displayText } from '../lib/display-text'
import { vnd } from '../lib/format'
import { readSession } from '../lib/session'
import { traceOf } from '../api/invoice-trace'
import { Button } from './ui/button'

export function InvoiceTrace({ invoiceId }: { invoiceId: string }) {
  const [open, setOpen] = useState(false)
  const user = readSession()?.user.user_id
  const query = useQuery({
    queryKey: ['invoice', invoiceId, 'trace', user],
    queryFn: () => traceOf(invoiceId),
    enabled: open,
    retry: false,
  })
  const data = query.data
  return (
    <section className="min-w-0 px-5 py-4 [overflow-wrap:anywhere]">
      <button onClick={() => setOpen(value => !value)} aria-expanded={open} className="flex w-full items-center text-xs font-medium text-muted hover:text-ink">
        Truy vết{data && ` (${data.items.length} bước)`}
        <ChevronDown size={15} aria-hidden className={`ml-auto shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && <>
        {query.isPending && <p role="status" className="mt-3 text-sm text-muted">Đang tải truy vết…</p>}
        {query.isError && <div className="mt-3 text-sm">
          <p role="alert">Không tải được truy vết. Vui lòng thử lại.{query.error instanceof ApiError && query.error.status < 500 && /[À-ỹ]/.test(query.error.message) && ` ${displayText(query.error.message)}`}</p>
          <Button onClick={() => void query.refetch()} disabled={query.isFetching}>Thử tải lại truy vết</Button>
        </div>}
        {data && data.items.length === 0 && <p className="mt-3 text-sm text-muted">Chưa có bước truy vết được ghi nhận.</p>}
        {data && <ol aria-label="Lịch sử hóa đơn" className="mt-3 space-y-3">
          {data.items.map((row, index) => <li key={index} className={`min-w-0 text-[13px] ${row.investigation ? 'border-l-2 border-line pl-3' : ''}`}>
            {row.investigation && data.items[index - 1]?.investigation?.number !== row.investigation.number && <div className="mb-2">
              <h3 className="font-medium">Lần điều tra {row.investigation.number}</h3>
              {row.investigation.replaced && <p className="text-xs text-muted">Đã thay thế</p>}
            </div>}
            <time dateTime={row.at} className="block text-xs text-muted tabular-nums">{new Date(row.at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}</time>
            <p><span className="font-medium">{row.actor}</span> · <span>{row.description}</span></p>
            <details className="mt-1 rounded-lg border border-line p-2">
              <summary className="cursor-pointer text-xs text-muted">Xem bằng chứng</summary>
              <div className="mt-2 space-y-1">
                <p>{row.evidence.source}</p>
                <p>{row.evidence.document}</p>
                <ul>{row.evidence.facts.map((fact, i) => <li key={i}>{fact}</li>)}</ul>
                {row.evidence.amount_vnd !== null && <p className="whitespace-nowrap tabular-nums">{vnd(row.evidence.amount_vnd)}</p>}
              </div>
            </details>
          </li>)}
        </ol>}
      </>}
    </section>
  )
}
