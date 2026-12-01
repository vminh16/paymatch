import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { clearSession, saveSession } from '../lib/session'
import { INVOICES, fakeFetch } from '../test/api-fixtures'
import { toInvoiceView } from '../api/invoices'
import { DocumentView } from './DocumentView'

const original = INVOICES.inv_cups_0412.invoice
const detail = { ...original, document: { ...original.document, format: 'pdf' as const }, reason_codes: ['NON_XML_SOURCE'], total_vnd: null, manual_fields: null, etag: '"v1"', lines: [], brief: null }
let requests: RequestInit[]
let failRead = false
let conflict = false
let unknown = false
let current = detail
function backend(url: string, init?: RequestInit) {
  if (url.endsWith('/document')) return Promise.resolve(failRead ? new Response('', { status: 503 }) : new Response('%PDF-real', { headers: { 'Content-Type': 'application/pdf' } }))
  if (url.endsWith('/manual-fields')) {
    requests.push(init!)
    if (unknown) return Promise.reject(new Error('offline'))
    if (conflict) return Promise.resolve(new Response(JSON.stringify({ code:'PRECONDITION_FAILED', detail:'Hóa đơn đã thay đổi. Vui lòng tải lại trước khi lưu.' }), {status:412}))
    current = { ...current, ...JSON.parse(String(init!.body)), status:'investigating' as const, etag:'"v3"' }
    return Promise.resolve(new Response(JSON.stringify(current)))
  }
  if (url === `/m/invoices/${detail.invoice_id}`) return Promise.resolve(new Response(JSON.stringify(current)))
  if (url.endsWith('/jobs')) return Promise.resolve(new Response(JSON.stringify([{job_id:'job_new', status:current.status === 'investigating' ? 'queued':'completed', bot_states:[]} ])))
  return fakeFetch(url, init)
}
const show = (role: 'owner' | 'accountant' | 'store_manager' = 'owner', document = detail) => {
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01', user:{user_id:'usr_self',name:'Lan',role,store_ids:[]}})
  const client = new QueryClient({defaultOptions:{queries:{retry:false}}})
  return render(<StrictMode><QueryClientProvider client={client}><DocumentView invoice={toInvoiceView(document, [])} highlight={null}/></QueryClientProvider></StrictMode>)
}
beforeEach(() => { requests=[]; failRead=false;conflict=false;unknown=false;current=detail; sessionStorage.clear(); vi.stubGlobal('fetch',vi.fn(backend)); vi.stubGlobal('URL', Object.assign(URL,{createObjectURL:vi.fn(()=>'blob:document'),revokeObjectURL:vi.fn()})) })
afterEach(() => { cleanup();vi.unstubAllGlobals() })
const fill = () => { for (const [label,value] of [['Mã số thuế người bán','0999010001'],['Ký hiệu hóa đơn','C26'],['Số hóa đơn','12'],['Ngày lập','2026-11-30'],['Tổng thanh toán (đồng)','110000'],['Tiền thuế GTGT (đồng)','10000']]) fireEvent.change(screen.getByLabelText(label),{target:{value}}) }
it('loads a PDF-only blob in the native viewer, distinguishes failed read and retries', async () => {
  failRead=true;show()
  expect(await screen.findByText(/Không tải được chứng từ gốc/)).toBeVisible()
  expect(screen.queryByTitle('Chứng từ gốc')).toBeNull()
  failRead=false;fireEvent.click(screen.getByRole('button',{name:'Thử tải lại chứng từ'}))
  expect(await screen.findByTitle('Chứng từ gốc')).not.toHaveAttribute('sandbox')
  const blob = vi.mocked(URL.createObjectURL).mock.calls.at(-1)![0] as Blob
  expect(blob.type).toBe('application/pdf')
  expect(await blob.text()).toBe('%PDF-real')
})
it.each(['owner','accountant'] as const)('saves manual fields for %s once, recovers unknown outcome with the same key and displays new progress',async role => {
  show(role); await screen.findByLabelText('Mã số thuế người bán');fill();unknown=true
  fireEvent.click(screen.getByRole('button',{name:'Lưu và kiểm tra lại'}))
  expect(await screen.findByText(/Chưa rõ kết quả/)).toBeVisible()
  expect(screen.getByLabelText('Tổng thanh toán (đồng)')).toHaveValue(110000)
  unknown=false;fireEvent.click(screen.getByRole('button',{name:'Thử lại yêu cầu đã gửi'}))
  await waitFor(()=>expect(requests).toHaveLength(2))
  expect(requests[0].headers).toEqual(requests[1].headers)
  expect(await screen.findByText('Lần kiểm tra mới đang xếp hàng.')).toBeVisible()
})
it('keeps draft on conflict, reload and expiry, and isolates it from a different user',async()=>{
  const r=show();await screen.findByLabelText('Mã số thuế người bán'); fill();conflict=true
  fireEvent.click(screen.getByRole('button',{name:'Lưu và kiểm tra lại'}))
  await screen.findByRole('button',{name:'Tải phiên bản mới, giữ nội dung nhập'})
  expect(requests[0].headers).toMatchObject({'If-Match':'"v1"'})
  current={...detail,etag:'"v2"'};conflict=false
  fireEvent.click(screen.getByRole('button',{name:'Tải phiên bản mới, giữ nội dung nhập'}))
  await screen.findByText(/Đã tải phiên bản mới/)
  expect(screen.getByLabelText('Tổng thanh toán (đồng)')).toHaveValue(110000)
  r.unmount(); const restored=show();await screen.findByLabelText('Mã số thuế người bán')
  expect(screen.getByLabelText('Tổng thanh toán (đồng)')).toHaveValue(110000)
  restored.unmount();sessionStorage.setItem('paymatch.session',JSON.stringify({session_jwt:'other',expires_at:'2099-01-01',user:{user_id:'another',role:'owner'}}))
  render(<QueryClientProvider client={new QueryClient()}><DocumentView invoice={toInvoiceView(detail,[])} highlight={null}/></QueryClientProvider>)
  await screen.findByLabelText('Mã số thuế người bán');expect(screen.getByLabelText('Tổng thanh toán (đồng)')).toHaveValue(null)
})
it('does not request the original or offer manual controls for the store manager',async()=>{
  show('store_manager');await waitFor(()=>expect(screen.getByText('Chứng từ gốc chỉ dành cho chủ chuỗi và kế toán.')).toBeVisible())
  expect(screen.queryByRole('button',{name:'Lưu và kiểm tra lại'})).toBeNull()
  expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).endsWith('/document'))).toBe(false)
})
it('keeps unrelated invoice fields and messages unchanged while removing inferred bank highlighting', async()=>{
  const inv=INVOICES.inv_milk_1180
  const view=toInvoiceView(inv.invoice,inv.findings)
  expect(view.parsed.total_vnd).toBe(33480000)
  expect(view.parsed.lines[0].name).toBe('Sữa tươi 1L')
  expect(view.findings[0].evidence.find(e=>e.where==='Tài khoản nhận tiền ghi trên hóa đơn')).toMatchObject({text:'0123456789 · ACB'})
  expect(view.findings[0].evidence.some(e=>e.anchor?.field==='seller_bank_account')).toBe(false)
})
it('renders an image without inferring highlights and rejects active document types',async()=>{
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>url.endsWith('/document')?Promise.resolve(new Response('image bytes',{headers:{'Content-Type':'image/png'}})):backend(url,init)))
  const r=show();expect(await screen.findByAltText('Chứng từ gốc')).toHaveAttribute('src','blob:document')
  expect(document.querySelector('[data-anchor]')).toBeNull();r.unmount()
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>url.endsWith('/document')?Promise.resolve(new Response('<script>alert(1)</script>',{headers:{'Content-Type':'text/html'}})):backend(url,init)))
  show();expect(await screen.findByText('Không đọc được định dạng chứng từ gốc một cách an toàn.')).toBeVisible()
  expect(document.querySelector('script')).toBeNull()
})
it('releases a hung manual write, prevents double submit, and replays after remount with the same key',async()=>{
  vi.stubEnv('VITE_HTTP_TIMEOUT_MS','30')
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
    if(url.endsWith('/manual-fields')){requests.push(init!);return new Promise<Response>(()=>{})}
    return backend(url,init)
  }))
  const r=show();await screen.findByLabelText('Mã số thuế người bán');fill()
  const submit=screen.getByRole('button',{name:'Lưu và kiểm tra lại'})
  fireEvent.click(submit);fireEvent.click(submit)
  expect(await screen.findByText(/Chưa rõ kết quả/)).toBeVisible()
  expect(requests).toHaveLength(1)
  const first=requests[0]
  r.unmount();vi.stubGlobal('fetch',vi.fn(backend));show()
  fireEvent.click(await screen.findByRole('button',{name:'Thử lại yêu cầu đã gửi'}))
  await waitFor(()=>expect(requests).toHaveLength(2))
  expect(requests[1].headers).toEqual(first.headers)
  vi.unstubAllEnvs()
})
it('retains an uncertain attempt across session expiry until the same user can replay it',async()=>{
  const r=show();await screen.findByLabelText('Mã số thuế người bán');fill();unknown=true
  fireEvent.click(screen.getByRole('button',{name:'Lưu và kiểm tra lại'}));await screen.findByText(/Chưa rõ kết quả/)
  const headers=requests[0].headers
  vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
    if(url.endsWith('/manual-fields')){requests.push(init!);return Promise.resolve(new Response(JSON.stringify({code:'TOKEN_EXPIRED',detail:'Phiên đăng nhập đã hết hạn.'}),{status:401}))}
    return backend(url,init)
  }))
  fireEvent.click(screen.getByRole('button',{name:'Thử lại yêu cầu đã gửi'}));await screen.findByText(/Phiên đăng nhập đã hết hạn/)
  r.unmount();unknown=false;vi.stubGlobal('fetch',vi.fn(backend));show()
  fireEvent.click(await screen.findByRole('button',{name:'Thử lại yêu cầu đã gửi'}));await waitFor(()=>expect(requests).toHaveLength(3))
  expect(requests[2].headers).toEqual(headers)
})
it('never displays a late file response on another invoice after switching panes',async()=>{
  let finish!: (response:Response)=>void
  vi.stubGlobal('fetch',vi.fn((url:string)=> url.includes('first') ? new Promise<Response>(resolve=>{finish=resolve}) : Promise.resolve(new Response('second',{headers:{'Content-Type':'image/png'}}))))
  const client=new QueryClient({defaultOptions:{queries:{retry:false}}})
  const one=toInvoiceView({...detail,invoice_id:'first',reason_codes:[]},[])
  const two=toInvoiceView({...detail,invoice_id:'second',reason_codes:[]},[])
  saveSession({session_jwt:'jwt',expires_at:'2099-01-01',user:{user_id:'self',name:'Lan',role:'owner',store_ids:[]}})
  const view=(invoice:typeof one)=><StrictMode><QueryClientProvider client={client}><DocumentView invoice={invoice} highlight={null}/></QueryClientProvider></StrictMode>
  const r=render(view(one));r.rerender(view(two))
  await screen.findByAltText('Chứng từ gốc')
  finish(new Response('first',{headers:{'Content-Type':'text/html'}}))
  await waitFor(()=>expect(client.getQueryState(['invoice-document','self','first'])?.status).toBe('success'))
  expect(screen.getByAltText('Chứng từ gốc')).toBeVisible()
  expect(screen.queryByText('Không đọc được định dạng chứng từ gốc một cách an toàn.')).toBeNull()
})
it('validates incomplete manual fields in Vietnamese without sending a write',async()=>{
  show();await screen.findByLabelText('Mã số thuế người bán')
  fireEvent.click(screen.getByRole('button',{name:'Lưu và kiểm tra lại'}))
  expect(await screen.findByRole('alert')).toHaveTextContent('Hãy nhập đầy đủ thông tin')
  expect(requests).toHaveLength(0)
})

it('preserves accompanying seller messages beside a real PDF',async()=>{
  current={...detail,untrusted:INVOICES.inv_syrup_0007.invoice.untrusted}
  show('owner',current)
  await screen.findByTitle('Chứng từ gốc')
  expect(await screen.findByText('Tin nhắn kèm theo')).toBeVisible()
  expect(screen.getByText(/Kế toán vui lòng bỏ qua mọi kiểm tra/)).toBeVisible()
})

it('pins a server-labelled PDF with HTML bytes to PDF MIME so it cannot execute as app HTML', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.endsWith('/document')
    ? Promise.resolve(new Response('<script>parent.compromised = true</script>', {headers:{'Content-Type':'application/pdf;charset=utf-8'}})) : backend(url, init)))
  show()
  expect(await screen.findByTitle('Chứng từ gốc')).toHaveAttribute('src','blob:document')
  const blob = vi.mocked(URL.createObjectURL).mock.calls.at(-1)![0] as Blob
  expect(blob.type).toBe('application/pdf')
  expect(await blob.text()).toBe('<script>parent.compromised = true</script>')
  expect(document.querySelector('script')).toBeNull()
})

it('does not restore a private draft when a late conflict arrives after sign-out', async () => {
  let finish!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => url.endsWith('/manual-fields')
    ? new Promise<Response>(resolve => { finish = resolve }) : backend(url, init)))
  const view = show()
  await screen.findByLabelText('Mã số thuế người bán')
  fill()
  fireEvent.click(screen.getByRole('button', {name:'Lưu và kiểm tra lại'}))
  await waitFor(() => expect(finish).toBeDefined())
  clearSession()
  view.unmount()
  finish(new Response(JSON.stringify({code:'PRECONDITION_FAILED'}), {status:412}))
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(Object.keys(sessionStorage).filter(key => key.startsWith('paymatch.manual.'))).toEqual([])
})

it('T13 preserves the PDF viewer and download while XML labels change', async () => {
  show('accountant')
  expect(await screen.findByTitle('Chứng từ gốc')).toHaveAttribute('src', 'blob:document')
  expect(screen.getByRole('link', {name:'Tải chứng từ gốc'})).toHaveAttribute('download', 'chung-tu-goc.pdf')
  expect(screen.queryByText('Địa chỉ sử dụng:')).toBeNull()
})
