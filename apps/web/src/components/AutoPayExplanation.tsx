import { useQuery } from '@tanstack/react-query'
import { getInvoice } from '../api/invoices'
import { getApprovalPreview } from '../api/decisions'
import { useMandateData } from '../api/operation-queries'
import { gateReasonLabel } from '../labels'
import { vnd } from '../lib/format'
import { readSession } from '../lib/session'
import { BusinessHelp } from './BusinessHelp'

// Explain existing policy data only. The Gate remains the authority on eligibility.
export function AutoPayExplanation({ invoiceId, vendorId, amount }: { invoiceId: string; vendorId?: string | null; amount: number | null }) {
  const canReadPolicy = ['owner', 'accountant'].includes(readSession()?.user.role ?? '')
  const data = useMandateData()
  const preview = useQuery({ queryKey: ['approval-preview', invoiceId], queryFn: () => getApprovalPreview(invoiceId), enabled: readSession()?.user.role === 'owner', retry: false })
  const invoice = useQuery({ queryKey: ['invoice', invoiceId], queryFn: () => getInvoice(invoiceId), enabled: canReadPolicy && vendorId === undefined, retry: false })
  if (!canReadPolicy) return <p className="my-2 text-xs text-muted">Quy tắc tự chi do chủ chuỗi quản lý. Hãy nhờ chủ chuỗi xem điều kiện còn thiếu.</p>
  const seller = vendorId === undefined ? invoice.data?.vendor_id : vendorId
  const mandate = data.mandate
  const reasons: string[] = []
  if (mandate === null) reasons.push('Bạn chưa ký quy tắc tự chi.')
  if (mandate && mandate.mode !== 'auto_pay') reasons.push(mandate.mode === 'ask_first' ? 'Quy tắc đã ký yêu cầu hỏi chủ chuỗi trước khi chi.' : 'Quy tắc đã ký chỉ cho đối soát, chưa cho tự chi.')
  if (mandate?.mode === 'auto_pay') {
    if (seller === null) reasons.push('Người bán chưa có trong danh bạ để chọn vào danh sách tự chi.')
    if (seller && !mandate.auto_pay_vendor_ids.includes(seller)) reasons.push('Người bán này chưa được chọn vào danh sách tự chi.')
    if (seller && data.suspensions?.some(s => s.vendor_id === seller && !s.lifted_at)) reasons.push('Tự chi cho người bán này đang tạm dừng; mở quy tắc chi tiền để xem và xử lý.')
    if (amount !== null && amount > mandate.limits.per_invoice_vnd) reasons.push(`Số tiền vượt hạn mức mỗi hóa đơn bạn đã ký: ${vnd(mandate.limits.per_invoice_vnd)}.`)
    if (amount !== null && data.platform && amount > data.platform.auto_pay_per_invoice_vnd) reasons.push(`Số tiền vượt trần tự chi mỗi hóa đơn của MoMo: ${vnd(data.platform.auto_pay_per_invoice_vnd)}.`)
  }
  for (const r of preview.data?.gate_reasons ?? []) if (r.code !== 'APPROVAL_MISSING') reasons.push(gateReasonLabel(r.code))
  return <div className="my-2 rounded-xl bg-ground p-3 text-xs text-muted">
    <p className="font-medium text-ink">Vì sao còn chờ duyệt? <BusinessHelp concept="auto_pay" /></p>
    {reasons.length ? <ul className="mt-1 space-y-1">{[...new Set(reasons)].map(r => <li key={r}>{r}</li>)}</ul> : <p className="mt-1">{data.loading || preview.isFetching || invoice.isFetching ? 'Đang đọc điều kiện tự chi…' : 'Chưa xác định được điều kiện còn thiếu từ dữ liệu đã tải; mở hóa đơn để xem kiểm tra của cổng thanh toán.'}</p>}
    {mandate?.mode === 'auto_pay' && <p className="mt-1">Quy tắc đã ký: tối đa {vnd(mandate.limits.per_invoice_vnd)}/hóa đơn, {vnd(mandate.limits.per_day_vnd)}/ngày; chi trong {mandate.auto_pay_window.start}–{mandate.auto_pay_window.end} (giờ Việt Nam). Cổng thanh toán kiểm lại tổng đã chi và khung giờ lúc chi.</p>}
    {(data.error || preview.error || invoice.error) && <p role="status">Chưa đọc đủ điều kiện hiện tại. Hãy mở hóa đơn và làm mới trước khi quyết định.</p>}
  </div>
}
