import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { getInvoice } from '../api/invoices'
import { listInvoiceJobs } from '../api/jobs'
import { saveManualFields, type ManualFields } from '../api/documents'
import { ApiError } from '../api/http'
import { operationMessage, uncertainWrite } from '../api/operation-errors'
import { readSession } from '../lib/session'
import { vnd } from '../lib/format'
import { Button } from './ui/button'

type Values = Record<keyof ManualFields, string>
type Attempt = { fields: ManualFields; etag: string; key: string }
type Draft = { values: Values; attempt?: Attempt }
const labels: [keyof Values, string, string][] = [['seller_tax_id', 'Mã số thuế người bán', 'text'], ['symbol', 'Ký hiệu hóa đơn', 'text'], ['number', 'Số hóa đơn', 'text'], ['issued_on', 'Ngày lập', 'date'], ['total_vnd', 'Tổng thanh toán (đồng)', 'number'], ['vat_total_vnd', 'Tiền thuế GTGT (đồng)', 'number']]

export function ManualFieldsForm({ invoiceId }: { invoiceId: string }) {
  // Invoice IDs are globally unique; user + invoice scopes drafts to this user and tenant.
  const user = readSession()?.user.user_id
  const storageKey = `paymatch.manual.${user}.${invoiceId}`
  const qc = useQueryClient()
  const invoice = useQuery({queryKey:['invoice', invoiceId], queryFn: () => getInvoice(invoiceId), retry:false})
  const jobs = useQuery({queryKey:['invoice-jobs',invoiceId],queryFn:()=>listInvoiceJobs(invoiceId),retry:false,refetchInterval:Number(import.meta.env.VITE_DOCUMENT_POLL_MS || 2000)})
  const [draft, setDraft] = useState<Draft | undefined>(() => { try { return JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') ?? undefined } catch { return undefined } })
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string>()
  const [conflict, setConflict] = useState(false)
  const [refreshed, setRefreshed] = useState(false)
  const [saved, setSaved] = useState(false)
  const busy = useRef(false)
  // Each invoice has its own mounted form; old results only invalidate their own query keys.
  const saveDraft = (next: Draft) => { sessionStorage.setItem(storageKey, JSON.stringify(next)); setDraft(next) }
  const data = invoice.data
  const values: Values = draft?.values ?? Object.fromEntries(labels.map(([field]) => [field, data?.[field] == null ? '' : String(data[field])])) as Values
  const latest = jobs.data?.at(-1)
  const active = latest?.status === 'queued' || latest?.status === 'running'
  const etag = (data as (typeof data & { etag?: string }))?.etag
  const send = async (attempt: Attempt) => {
    if (busy.current || readSession()?.user.user_id !== user) return
    busy.current = true; setPending(true); setError(undefined)
    try {
      const updated = await saveManualFields(invoiceId, attempt.fields, attempt.etag, attempt.key)
      sessionStorage.removeItem(storageKey)
      setDraft(undefined); setSaved(true)
      if (readSession()?.user.user_id !== user) return
      qc.setQueryData(['invoice',invoiceId],updated)
      await Promise.all([['invoice-jobs',invoiceId],['invoices'],['findings',invoiceId],['approval-queue']].map(queryKey=>qc.invalidateQueries({queryKey})))
    } catch (e) {
      if (readSession()?.user.user_id !== user) return
      setError(operationMessage(e))
      if (!uncertainWrite(e) && !(e instanceof ApiError && e.status === 401)) {
        saveDraft({values})
        setConflict(e instanceof ApiError && e.status === 412)
      }
    } finally { busy.current=false;setPending(false) }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (busy.current || conflict || draft?.attempt || !etag) return
    const total = Number(values.total_vnd), vat = Number(values.vat_total_vnd)
    if (!values.seller_tax_id.trim() || !values.symbol.trim() || !/^\d+$/.test(values.number) || !/^\d{4}-\d{2}-\d{2}$/.test(values.issued_on) || !values.total_vnd || !values.vat_total_vnd || !Number.isSafeInteger(total) || !Number.isSafeInteger(vat)) {
      setError('Hãy nhập đầy đủ thông tin, số hóa đơn bằng chữ số và số tiền nguyên đồng.'); return
    }
    const attempt = {fields:{...values,total_vnd:total,vat_total_vnd:vat}, etag, key:crypto.randomUUID()}
    saveDraft({values,attempt});void send(attempt)
  }
  const reload = async () => {
    if (busy.current) return
    busy.current=true;setPending(true)
    try {
      const fresh = await getInvoice(invoiceId)
      qc.setQueryData(['invoice',invoiceId],fresh)
      setConflict(false);setRefreshed(true);setError(undefined)
    } catch(e) { setError(operationMessage(e,'read')) }
    finally {busy.current=false;setPending(false)}
  }
  if (invoice.isError || jobs.isError) return <div role="alert"><p>Không tải được dữ liệu nhập tay. {operationMessage(invoice.error ?? jobs.error,'read')}</p><Button onClick={()=>{void invoice.refetch();void jobs.refetch()}}>Thử tải lại dữ liệu nhập tay</Button></div>
  if (!data || !jobs.data) return <p role="status">Đang tải dữ liệu nhập tay…</p>
  const meta = data.manual_fields as { entered_by: string; entered_at: string } | null
  const editable = ['new','investigating','pending_approval','blocked','approved','scheduled','payment_failed'].includes(data.status)
  return <section id={`manual-fields-${invoiceId}`} aria-label="Nhập số liệu chứng từ" className="min-w-0 space-y-3 rounded-xl border border-line p-3">
    <h3 className="font-semibold">Nhập số liệu từ ảnh hoặc PDF</h3>
    <p className="text-sm text-muted">Đối chiếu với chứng từ gốc bên trên. Lưu sẽ bắt đầu lần kiểm tra mới và thay thế phê duyệt trước.</p>
    {saved && <p role="status">Đã lưu số liệu. Đang tải tiến độ kiểm tra mới…</p>}
    {latest ? <p role="status">{latest.status === 'queued' ? 'Lần kiểm tra mới đang xếp hàng.' : latest.status === 'running' ? 'Đang kiểm tra chứng từ.' : latest.status === 'completed' ? 'Lần kiểm tra gần nhất đã hoàn tất.' : latest.status === 'failed' ? 'Lần kiểm tra gần nhất chưa hoàn tất. Có thể nhập số liệu và kiểm tra lại.' : 'Chưa tải được trạng thái kiểm tra.'}</p> : <p>Chưa có lần kiểm tra nào cho chứng từ này.</p>}
    {meta && <p className="text-sm">Số liệu nhập lúc {new Date(meta.entered_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}. Người nhập đã được ghi nhận trên máy chủ.</p>}
    {editable && <form noValidate onSubmit={submit} className="grid min-w-0 grid-cols-1 gap-3 @md:grid-cols-2">
      {labels.map(([field,label,type])=><label key={field} className="min-w-0 text-sm">{label}<input aria-label={label} type={type} required step={type==='number' ? 1:undefined} value={values[field]} disabled={pending || !!draft?.attempt} onChange={e=>{setSaved(false);saveDraft({values:{...values,[field]:e.target.value}})}} className="mt-1 block w-full min-w-0 rounded border border-line bg-paper p-2" /></label>)}
      {values.total_vnd !== '' && Number.isSafeInteger(Number(values.total_vnd)) && <p className="text-sm">Tổng tiền đã nhập: <span className="whitespace-nowrap">{vnd(Number(values.total_vnd))}</span></p>}
      <Button type="submit" disabled={pending || active || conflict || !!draft?.attempt || !etag}>Lưu và kiểm tra lại</Button>
      {active && <p className="text-sm">Chờ lần kiểm tra hiện tại hoàn tất trước khi lưu.</p>}
    </form>}
    {error && <p role="alert">{error}</p>}
    {draft?.attempt && <Button disabled={pending} onClick={()=>void send(draft.attempt!)}>Thử lại yêu cầu đã gửi</Button>}
    {conflict && <Button disabled={pending} onClick={()=>void reload()}>Tải phiên bản mới, giữ nội dung nhập</Button>}
    {refreshed && <p>Đã tải phiên bản mới. Kiểm tra nội dung nhập rồi bấm lưu để xác nhận.</p>}
  </section>
}
