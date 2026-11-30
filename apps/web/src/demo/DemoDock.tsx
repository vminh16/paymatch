import { useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { getMe, type Session } from '../api/auth'
import { ApiError, http } from '../api/http'
import type { ApiInvoiceSummary } from '../api/invoices'
import { operationMessage } from '../api/operation-errors'
import { STATUS_LABEL } from '../labels'
import { displayText } from '../lib/display-text'
import { dayLabel, vnd } from '../lib/format'
import { forgetTenantViewState, readSession } from '../lib/session'
import { vnTime, nextDayAt7 } from './clock'

// Demo operator controls on the real sim-world (/sim/scenario/*) and merchant-api (/m/demo:reset).
// Not part of the merchant UI: it sits outside the app frame and is only built in when demo mode is on.
export const DEMO_MODE = import.meta.env.DEV || import.meta.env.VITE_DEMO_MODE === 'true'
const POLL_MS = Number(import.meta.env.VITE_DEMO_POLL_MS || 2000)
const WAIT_MS = Number(import.meta.env.VITE_DEMO_WAIT_MS || 60000)
const INVESTIGATE_MS = Number(import.meta.env.VITE_DEMO_INVESTIGATE_MS || 300000)
// Only scenarios that arrive as an invoice can be sent here; card swipes and chat-only scams have their own flows.
const SENDABLE = /^(inbox|bill_pay)/
const COLOUR: Record<string, string> = { green: 'Xanh', yellow: 'Vàng', red: 'Đỏ' }
const SETTLED: ApiInvoiceSummary['status'][] = ['new', 'investigating']
export const OPEN_INVOICE_EVENT = 'paymatch.open-invoice'

type Scenario = { template_id: string; title: string; expected_severity: 'green' | 'yellow' | 'red' | null; channel?: string; tenant_id?: string | null; tenant_name?: string | null }
type Progress = { title: string; phase: 'sending' | 'waiting' | 'landed' | 'timeout' | 'slow' | 'elsewhere' | 'unknown' | 'failed'; invoices: ApiInvoiceSummary[]; message?: string }
type Sent = { message_id?: string | null; bill_id?: string | null; extra_message_ids?: string[] }

const invoiceName = (i: ApiInvoiceSummary) => `Hóa đơn ${i.number || 'chưa có số'}${i.vendor_name ? ` · ${i.vendor_name}` : ''}`
const simMessage = (e: unknown, what: string) => (e instanceof ApiError && e.status < 500 ? `Không ${what}. Hãy tải lại bảng điều khiển rồi thử lại.` : `Chưa rõ đã ${what.replace(/^được /, '')} hay chưa. Hãy kiểm tra danh sách hóa đơn trước khi thử lại.`)

export function DemoDock({ session, reload = () => window.location.reload() }: { session?: Session | null; reload?: () => void }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [tracked, setProgress] = useState<(Progress & { jwt?: string }) | null>(null)
  const [busy, setBusy] = useState(false)
  const [clockError, setClockError] = useState<string | null>(null)
  // Reset confirm and result belong to the session that opened them, like send progress.
  const [confirmFor, setConfirmFor] = useState<string | null>(null)
  const [resetFor, setReset] = useState<{ ok: boolean; text: string; jwt?: string } | null>(null)
  const resetKey = useRef<string | null>(null)
  const runRef = useRef(0)
  const token = session?.session_jwt
  // Progress belongs to the session that sent it: a sign-out or another sign-in hides it and stops polling.
  const progress = tracked && tracked.jwt === token ? tracked : null
  const confirmReset = !!token && confirmFor === token
  const reset = resetFor && resetFor.jwt === token ? resetFor : null
  useEffect(() => { runRef.current++ }, [token])

  const catalog = useQuery({ queryKey: ['sim', 'catalog'], queryFn: () => http<Scenario[]>('/sim/scenario/catalog'), enabled: open, retry: false })
  const clock = useQuery({ queryKey: ['sim', 'clock'], queryFn: () => http<{ now: string }>('/sim/scenario/clock'), enabled: open, retry: false })
  const me = useQuery({ queryKey: ['me'], queryFn: () => getMe(session!), enabled: open && !!session, retry: false })
  const scenarios = catalog.data?.filter((s) => SENDABLE.test(s.channel ?? '')) ?? []

  const watch = async (id: number, title: string, refs: string[], jwt: string) => {
    const started = Date.now()
    let landedAt: number | null = null
    const live = () => runRef.current === id && readSession()?.session_jwt === jwt
    while (live()) {
      await new Promise((r) => setTimeout(r, POLL_MS))
      if (!live()) return
      try {
        const pages = await Promise.all(refs.map((ref) => http<{ items: ApiInvoiceSummary[] }>(`/m/invoices?source_ref=${encodeURIComponent(ref)}&limit=5`, { token: jwt })))
        if (!live()) return
        const items = pages.flatMap((p) => p.items)
        if (items.length) {
          landedAt ??= Date.now()
          setProgress({ jwt, title, phase: 'landed', invoices: items })
          void qc.invalidateQueries({ queryKey: ['invoices'] })
          // Done only when every message or bill the scenario sent has landed and finished investigating.
          if (pages.every((p) => p.items.length) && items.every((i) => !SETTLED.includes(i.status))) return
        }
      } catch { /* a failed poll is retried on the next tick */ }
      if (landedAt === null && Date.now() - started > WAIT_MS) return setProgress({ jwt, title, phase: 'timeout', invoices: [] })
      if (landedAt !== null && Date.now() - landedAt > INVESTIGATE_MS) return setProgress((p) => p && { ...p, phase: 'slow' })
    }
  }

  const send = async (s: Scenario) => {
    if (busy) return
    const id = ++runRef.current
    const jwt = token
    const title = displayText(s.title)
    setBusy(true)
    setProgress({ jwt, title, phase: 'sending', invoices: [] })
    let sent: Sent
    try {
      sent = await http<Sent>('/sim/scenario/invoices:send', { body: { template_id: s.template_id } })
    } catch (e) {
      if (runRef.current === id) setProgress({ jwt, title, phase: e instanceof ApiError && e.status < 500 ? 'failed' : 'unknown', invoices: [], message: simMessage(e, 'gửi được kịch bản') })
      return
    } finally { setBusy(false) }
    if (runRef.current !== id) return
    const refs = [sent.message_id ?? sent.bill_id, ...(sent.extra_message_ids ?? [])].filter((r): r is string => !!r)
    let myTenant = me.data?.tenant.tenant_id
    if (s.tenant_id && session && !myTenant) {
      try { myTenant = (await qc.fetchQuery({ queryKey: ['me'], queryFn: () => getMe(session) })).tenant.tenant_id } catch { /* unknown: follow the invoice anyway */ }
      if (runRef.current !== id) return
    }
    if (s.tenant_id && myTenant && s.tenant_id !== myTenant) {
      return setProgress({ jwt, title, phase: 'elsewhere', invoices: [], message: `Hóa đơn đã gửi tới chuỗi ${s.tenant_name ?? 'khác'} — đăng nhập tài khoản của chuỗi đó để xem.` })
    }
    if (!jwt || !refs.length) return setProgress({ jwt, title, phase: 'waiting', invoices: [], message: jwt ? 'Đã gửi. Hãy mở danh sách hóa đơn để xem.' : 'Đã gửi. Đăng nhập để theo dõi hóa đơn mới.' })
    setProgress({ jwt, title, phase: 'waiting', invoices: [] })
    void watch(id, title, refs, jwt)
  }

  const advance = async () => {
    if (busy || !clock.data) return
    setBusy(true)
    setClockError(null)
    try {
      qc.setQueryData(['sim', 'clock'], await http<{ now: string }>('/sim/scenario/clock:advance', { body: { to: nextDayAt7(clock.data.now) } }))
      await qc.invalidateQueries()
    } catch (e) {
      setClockError(simMessage(e, 'chuyển được sang ngày tiếp theo'))
      void clock.refetch()
    } finally { setBusy(false) }
  }

  const doReset = async () => {
    if (busy) return
    setBusy(true)
    setReset(null)
    runRef.current++
    const jwt = token
    resetKey.current ??= crypto.randomUUID()
    try {
      await http('/m/demo:reset', { body: {}, headers: { 'Idempotency-Key': resetKey.current }, token: jwt })
      resetKey.current = null
      if (readSession()?.session_jwt !== jwt) return // the session changed meanwhile: not this screen's result
      setReset({ ok: true, jwt, text: 'Đã khôi phục dữ liệu demo. Đang tải lại trang…' })
      // A full reload restarts the tenant event stream from the new sequence and drops every cache; the stored chat and
      // draft state would otherwise reopen invoices the reset just deleted (404 after reload).
      forgetTenantViewState()
      reload()
    } catch (e) {
      // merchant-api says in Vietnamese which part was not reset; show it as is.
      const text = e instanceof ApiError && /[À-ỹ]/.test(e.message) && e.status >= 400 ? displayText(e.message) : operationMessage(e)
      if (readSession()?.session_jwt !== jwt) return
      setReset({ ok: false, jwt, text: e instanceof ApiError ? text : 'Chưa rõ đã khôi phục xong chưa. Bấm khôi phục lại; thao tác này làm lại từ đầu và an toàn.' })
    } finally { setBusy(false) }
  }

  const now = clock.data && vnTime(clock.data.now)
  return (
    <div className="fixed right-3 bottom-3 z-50 flex flex-col items-end gap-2">
      {open && (
        <section aria-label="Bảng điều khiển demo" className="flex max-h-[80vh] w-80 flex-col rounded-2xl border border-dashed border-muted/50 bg-surface p-3 shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]">
          <header className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-semibold">Bảng điều khiển demo</h2>
              <p className="text-xs text-muted">Người điều khiển demo dùng, không thuộc app của chủ chuỗi.</p>
              <p className="text-xs" aria-live="polite">
                {now ? <>Giờ nghiệp vụ: {dayLabel(now.date)} {now.time}</> : clock.isError ? 'Không tải được giờ nghiệp vụ.' : 'Đang tải giờ nghiệp vụ…'}
                {clock.isError && <button className="ml-1 underline" onClick={() => clock.refetch()}>Thử lại</button>}
              </p>
            </div>
            <button aria-label="Đóng bảng điều khiển demo" onClick={() => setOpen(false)} className="grid size-7 place-items-center rounded-lg text-muted hover:bg-hover"><X size={15} aria-hidden /></button>
          </header>

          {progress && (
            <div role="status" className="mt-2 rounded-xl bg-hover/60 p-2 text-xs [overflow-wrap:anywhere]">
              <p className="font-medium">{progress.title}</p>
              {progress.phase === 'sending' && <p>Đang gửi kịch bản…</p>}
              {progress.phase === 'waiting' && <p>{progress.message ?? 'Đã gửi. Đang chờ PayMatch nhận thư (vài giây)…'}</p>}
              {progress.phase === 'timeout' && <p>PayMatch chưa nhận hóa đơn này sau {Math.round(WAIT_MS / 1000)} giây. Hãy kiểm tra PayMatch đang chạy rồi mở danh sách hóa đơn.</p>}
              {progress.phase === 'slow' && <p>Các trợ lý chưa kết luận sau {Math.round(INVESTIGATE_MS / 60000)} phút; mở hóa đơn để xem tiến độ.</p>}
              {progress.phase === 'elsewhere' && <p>{progress.message}</p>}
              {(progress.phase === 'failed' || progress.phase === 'unknown') && <p className="text-red">{progress.message}</p>}
              {progress.invoices.map((i) => (
                <p key={i.invoice_id} className="mt-1 flex flex-wrap items-center gap-x-2">
                  <span>{invoiceName(i)} · {vnd(i.total_vnd)} · {STATUS_LABEL[i.status]}{i.severity ? ` · ${COLOUR[i.severity]}` : ''}{SETTLED.includes(i.status) && progress.phase !== 'slow' ? ' · các trợ lý đang kiểm tra…' : ''}</span>
                  <button className="underline" onClick={() => window.dispatchEvent(new CustomEvent(OPEN_INVOICE_EVENT, { detail: i.invoice_id }))}>Mở hóa đơn</button>
                </p>
              ))}
            </div>
          )}

          <h3 className="mt-2 text-xs font-semibold text-muted">Gửi kịch bản</h3>
          <ul className="mt-1 min-h-0 flex-1 space-y-1.5 overflow-y-auto">
            {catalog.isPending && <li role="status" className="text-xs text-muted">Đang tải danh sách kịch bản…</li>}
            {catalog.isError && <li role="alert" className="text-xs">Không tải được danh sách kịch bản. <button className="underline" onClick={() => catalog.refetch()}>Thử lại</button></li>}
            {catalog.isSuccess && !scenarios.length && <li className="text-xs text-muted">Không có kịch bản gửi được.</li>}
            {scenarios.map((s) => (
              <li key={s.template_id}>
                <button disabled={busy} onClick={() => void send(s)} className="w-full rounded-xl border border-line px-3 py-2 text-left hover:bg-hover disabled:opacity-60">
                  <span className="block text-[13px] font-medium [overflow-wrap:anywhere]">{displayText(s.title)}</span>
                  {s.expected_severity && <span className="block text-xs text-muted">Kỳ vọng: {COLOUR[s.expected_severity]}</span>}
                </button>
              </li>
            ))}
          </ul>

          <div className="mt-2 space-y-1.5 border-t border-line pt-2">
            <button disabled={busy || !clock.data} onClick={() => void advance()} className="w-full rounded-xl border border-line px-3 py-2 text-left text-[13px] hover:bg-hover disabled:opacity-60">Sang ngày tiếp theo</button>
            {clockError && <p role="alert" className="text-xs text-red">{clockError}</p>}
            <button disabled title="Cảnh báo chéo do nhân viên MoMo tạo trong console MoMo" className="w-full rounded-xl border border-line px-3 py-2 text-left text-[13px] opacity-60">Cảnh báo chéo: Làm trong console MoMo</button>
            {session?.user.role === 'owner' ? (
              confirmReset ? (
                <div role="group" aria-label="Xác nhận khôi phục dữ liệu demo" className="rounded-xl border border-red/40 p-2 text-xs">
                  <p>Xóa mọi hóa đơn, hội thoại, lệnh chi và đưa đồng hồ về đầu demo? Giữ tài khoản, nhà cung cấp, hợp đồng, đơn hàng, phiếu nhập kho và quy tắc chi.</p>
                  <div className="mt-1.5 flex gap-2">
                    <button disabled={busy} onClick={() => void doReset()} className="rounded-lg bg-red px-2 py-1 text-white disabled:opacity-60">{busy ? 'Đang khôi phục…' : 'Khôi phục'}</button>
                    <button disabled={busy} onClick={() => setConfirmFor(null)} className="rounded-lg px-2 py-1 hover:bg-hover">Hủy</button>
                  </div>
                </div>
              ) : (
                <button disabled={busy} onClick={() => { setReset(null); setConfirmFor(token ?? null) }} className="w-full rounded-xl px-3 py-2 text-left text-[13px] text-muted hover:bg-hover">Khôi phục dữ liệu demo</button>
              )
            ) : (
              <p className="px-1 text-xs text-muted">Đăng nhập bằng vai chủ chuỗi để khôi phục dữ liệu demo.</p>
            )}
            {reset && <p role={reset.ok ? 'status' : 'alert'} className={`px-1 text-xs ${reset.ok ? 'text-green' : 'text-red'}`}>{reset.text}</p>}
          </div>
        </section>
      )}
      <button
        aria-label="Bảng điều khiển demo"
        aria-expanded={open}
        title="Bảng điều khiển demo"
        onClick={() => setOpen((o) => !o)}
        className="grid size-9 place-items-center rounded-full border border-dashed border-muted/60 bg-surface text-muted hover:text-ink"
      >
        <FlaskConical size={16} aria-hidden />
      </button>
    </div>
  )
}
