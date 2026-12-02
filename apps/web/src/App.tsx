import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { archiveConversation, createConversation, getConversation, listConversations, sendMessage } from './api/conversations'
import { ApiError } from './api/http'
import { uploadInvoice } from './api/invoices'
import type { BotId, ProposedAction } from './api/types'
import { AccountMenu, SettingsDialog } from './components/Account'
import { ChatView } from './components/ChatView'
import { RightPane, type Pane } from './components/RightPane'
import { Sidebar } from './components/Sidebar'
import { DemoDock, DEMO_MODE, OPEN_INVOICE_EVENT } from './demo/DemoDock'
import { Landing } from './landing/Landing'
import { SignIn, type SignInKind } from './landing/SignIn'
import { applyPreferences, DEFAULT_PREFERENCES, loadPreferences, usePreferences, watchSystemTheme } from './lib/preferences'
import { clearSession, expireSession, readSession, saveSession } from './lib/session'
import { botOf, findThread, type ChatTarget } from './lib/threads'
import { getMe, type Session } from './api/auth'
import { operationMessage, uncertainWrite } from './api/operation-errors'
import { acceptsQuestions, useBots } from './api/bots'
import { ActionFeedback } from './components/ui/action-feedback'
import { Button } from './components/ui/button'
import { useTenantEvents } from './api/queries'

const PENDING_POLL_MS = Number(import.meta.env.VITE_CHAT_REFRESH_MS || 5000)
const CHAT_MIN_WIDTH = 560
const TITLE_MAX = 60
const CHIEF: BotId = 'chief-accountant'

type SendAttempt = { text: string; createKey: string; sendKey: string; id: string | null; before: string[] }
type ChatWork = { updatedAt?: number; dismissed?: boolean; target?: ChatTarget; text: string; error: string | null; pending: boolean; mustRefresh: boolean; conflict: boolean; createdId: string | null; attempt: SendAttempt | null }
const EMPTY_WORK: ChatWork = { text: '', error: null, pending: false, mustRefresh: false, conflict: false, createdId: null, attempt: null }
const UNKNOWN_RECHECKED = 'Chưa rõ máy chủ đã nhận câu hỏi hay chưa dù đã làm mới. Gửi lại đúng câu hỏi sẽ dùng cùng mã yêu cầu.'
const UNKNOWN_SEND = 'Chưa rõ máy chủ đã nhận câu hỏi hay chưa. Hãy làm mới; gửi lại sẽ dùng cùng mã yêu cầu.'

export default function App() {
  const qc = useQueryClient()
  const [session, setSession] = useState<Session | null>(readSession)
  const [expired, setExpired] = useState(false)
  useLayoutEffect(() => {
    const expire = () => { clearSession({ preserveChat: true }); setExpired(true); setSession(null); qc.clear() }
    window.addEventListener('paymatch.session-expired', expire)
    return () => window.removeEventListener('paymatch.session-expired', expire)
  }, [qc])
  useEffect(() => {
    if (!session) return
    let timer: ReturnType<typeof setTimeout>
    const check = () => {
      clearTimeout(timer)
      const remaining = Date.parse(session.expires_at) - Date.now()
      if (remaining <= 0) expireSession(session.session_jwt)
      else timer = setTimeout(check, Math.min(remaining, 2 ** 31 - 1))
    }
    check()
    window.addEventListener('focus', check)
    return () => { clearTimeout(timer); window.removeEventListener('focus', check) }
  }, [session])

  // Load the first screen's data before switching, so the chat fades in complete instead of popping in piece by piece.
  const signIn = async (next: Session) => {
    saveSession(next)
    await Promise.all([
      qc.prefetchQuery({ queryKey: ['me'], queryFn: () => getMe(next) }),
      qc.prefetchQuery({ queryKey: ['conversations'], queryFn: listConversations, retry: false }),
    ])
    if (readSession()?.session_jwt === next.session_jwt) { setExpired(false); setSession(next) }
  }
  const signOut = () => {
    clearSession()
    qc.clear()
    setExpired(false)
    setSession(null)
  }

  return (
    <>
      <AnimatePresence mode="wait">
        <motion.div key={session?.session_jwt ?? 'signed-out'} className="h-full" initial={{ opacity: 0, scale: 0.985 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3, ease: [0.2, 0.7, 0.2, 1] }}>
          {session ? <Workspace session={session} onSignOut={signOut} /> : <SignedOut expired={expired} onSignIn={signIn} />}
        </motion.div>
      </AnimatePresence>
      {DEMO_MODE && <DemoDock session={session} />}
    </>
  )
}

// Before sign-in: the public landing page, then the merchant sign-in. The console is a separate app.
function SignedOut({ onSignIn, expired }: { onSignIn: (s: Session) => void; expired: boolean }) {
  const [view, setView] = useState<'landing' | SignInKind>(expired ? 'store' : 'landing')
  useLayoutEffect(() => applyPreferences(DEFAULT_PREFERENCES), [])
  useEffect(() => watchSystemTheme(() => applyPreferences(DEFAULT_PREFERENCES)), [])
  return (
    <AnimatePresence mode="wait">
      <motion.div key={view === 'landing' ? 'landing' : 'signin'} className="h-full" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
        {expired && <p role="alert" className="bg-surface p-3 text-sm">Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại để tiếp tục câu hỏi.</p>}
        {view === 'landing' ? <Landing onSignIn={setView} /> : <SignIn kind={view} onSignIn={onSignIn} onBack={() => setView('landing')} />}
      </motion.div>
    </AnimatePresence>
  )
}

function Workspace({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const qc = useQueryClient()
  const user = session.user
  const prefs = usePreferences(user.user_id)
  useTenantEvents()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [tourContainer, setTourContainer] = useState<HTMLDivElement | null>(null)
  // Before paint, so the user's theme never flashes in after the public pages' colours.
  useLayoutEffect(() => applyPreferences(prefs), [prefs])
  useEffect(() => watchSystemTheme(() => applyPreferences(loadPreferences(user.user_id))), [user.user_id])
  const [activeId, setActiveId] = useState<string | null>(() => sessionStorage.getItem(`paymatch.chat.${user.user_id}`))
  const [draft, setDraft] = useState<ChatTarget>(() => { try { return JSON.parse(sessionStorage.getItem(`paymatch.chat-target.${user.user_id}`) ?? 'null') ?? { botId: CHIEF } } catch { return { botId: CHIEF } } })
  const [draftKey, setDraftKey] = useState(() => sessionStorage.getItem(`paymatch.chat-draft.${user.user_id}`) ?? crypto.randomUUID())
  const [pane, setPane] = useState<Pane | null>(null)
  const [notice, setNotice] = useState<{ id: string; text: string } | null>(null)
  useEffect(() => {
    const openInvoice = (e: Event) => setPane({ kind: 'invoice', invoiceId: (e as CustomEvent<string>).detail })
    window.addEventListener(OPEN_INVOICE_EVENT, openInvoice)
    return () => window.removeEventListener(OPEN_INVOICE_EVENT, openInvoice)
  }, [])
  // Persist before sending so reload keeps the draft and idempotency keys.
  const workKey = `paymatch.chat-work.${user.user_id}`
  const [work, setWork] = useState<Record<string, ChatWork>>(() => {
    try {
      const stored = JSON.parse(sessionStorage.getItem(workKey) ?? '{}') as Record<string, ChatWork>
      return Object.fromEntries(Object.entries(stored).map(([id, value]) => [id, { ...EMPTY_WORK, ...value, pending: false, ...(value.attempt && { error: UNKNOWN_SEND, mustRefresh: true }) }]))
    } catch { return {} }
  })
  const latest = useRef(work)
  const getWork = (id: string) => latest.current[id] ?? EMPTY_WORK
  const updateWork = (id: string, patch: Partial<ChatWork>) => {
    if (readSession()?.session_jwt !== session.session_jwt) return
    const next = { ...latest.current, [id]: { ...getWork(id), ...patch, ...(patch.text !== undefined && { updatedAt: Date.now() }), ...(patch.error && { dismissed: false }) } }
    latest.current = next
    sessionStorage.setItem(workKey, JSON.stringify(next))
    setWork(next)
  }
  const scope = activeId ?? draftKey
  const local = work[scope] ?? EMPTY_WORK
  const { error: sendError, mustRefresh, conflict } = local
  const selectedScope = useRef(scope)
  useLayoutEffect(() => { selectedScope.current = scope }, [scope])
  const update = (patch: Partial<ChatWork>) => updateWork(scope, patch)
  useEffect(() => {
    sessionStorage.setItem(`paymatch.chat-target.${user.user_id}`, JSON.stringify(draft))
    sessionStorage.setItem(`paymatch.chat-draft.${user.user_id}`, draftKey)
  }, [draft, draftKey, user.user_id])
  const bots = useBots()
  useEffect(() => {
    const key = `paymatch.chat.${user.user_id}`
    if (activeId) sessionStorage.setItem(key, activeId)
    else sessionStorage.removeItem(key)
  }, [activeId, user.user_id])

  const conversations = useQuery({ queryKey: ['conversations'], queryFn: listConversations, retry: false })
  const conversation = useQuery({
    queryKey: ['conversation', activeId],
    queryFn: () => getConversation(activeId!),
    enabled: activeId !== null,
    retry: false,
    refetchOnWindowFocus: 'always',
    // REST also recovers missed SSE events, reloads and dropped connections.
    refetchInterval: (q) => (q.state.data?.messages.some((m) => m.status === 'pending') ? PENDING_POLL_MS : false),
  })
  const inaccessible = conversation.error instanceof ApiError && [403, 404].includes(conversation.error.status)
  const current = activeId && !inaccessible ? (conversation.data ?? null) : null
  const bot = current ? botOf(current) : draft.botId

  const open = (target: ChatTarget) => {
    if (local.text.trim() && !local.pending) updateWork(scope, { target: current ? { botId: botOf(current), conversationId: current.conversation_id } : draft })
    const available = (conversations.data ?? []).filter((c) => qc.getQueryData<{ status: string }>(['conversation', c.conversation_id])?.status !== 'archived')
    const thread = findThread(available, target)
    if (!thread) {
      const key = target.fresh ? crypto.randomUUID() : `draft-${target.botId}-${target.invoiceId ?? ''}-${target.title ?? ''}`
      const saved = getWork(key)
      const savedId = saved.attempt?.id ?? saved.createdId
      const archived = savedId && (conversations.data?.some((c) => c.conversation_id === savedId && c.status === 'archived') || qc.getQueryData<{ status: string }>(['conversation', savedId])?.status === 'archived')
      if (archived) updateWork(key, { createdId: null, attempt: null, mustRefresh: false, conflict: false, error: null })
      setDraftKey(key)
    }
    setDraft(target)
    setActiveId(thread?.conversation_id ?? null)
    if (target.invoiceId) setPane({ kind: 'invoice', invoiceId: target.invoiceId })
  }

  // Proposed actions are buttons that lead to the normal screens; nothing here approves or pays.
  const runAction = (a: ProposedAction) => {
    if (a.kind === 'open_invoice' && a.target_ids[0]) setPane({ kind: 'invoice', invoiceId: a.target_ids[0] })
    if (a.kind === 'preview_bulk_approval' && user.role === 'owner') {
      setPane({ kind: 'bulk', invoiceIds: a.target_ids.length > 0 ? a.target_ids : undefined })
    }
    if (a.kind === 'open_approval_queue' && user.role !== 'store_manager') setPane({ kind: 'queue' })
    if (a.kind === 'open_blocked_list' && user.role !== 'store_manager') setPane({ kind: 'queue', filter: 'blocked' })
    if (a.kind === 'open_vendor' && user.role !== 'store_manager' && a.target_ids[0]) setPane({ kind: 'vendor', vendorId: a.target_ids[0] })
    if (a.kind === 'open_account_change' && user.role !== 'store_manager' && a.target_ids[0]) setPane({ kind: 'vendor', vendorId: a.target_ids[0], accountChange: true })
    if (a.kind === 'reinvestigate_invoice' && user.role !== 'store_manager' && a.target_ids[0]) setPane({ kind: 'invoice', invoiceId: a.target_ids[0], reinvestigate: true })
  }

  const upload = async (file: File | Blob, name: string): Promise<string | null> => {
    try {
      const { invoice_id } = await uploadInvoice(file, name)
      if (!/\.xml$/i.test(name)) setPane({ kind: 'invoice', invoiceId: invoice_id })
      void qc.invalidateQueries({ queryKey: ['invoices'] })
      void qc.invalidateQueries({ queryKey: ['sources'] })
      void qc.invalidateQueries({ queryKey: ['digest'] })
      const c = await createConversation(`Hóa đơn tải lên: ${name}`.slice(0, TITLE_MAX), { invoice_id })
      setNotice({ id: c.conversation_id, text: `Tải lên ${name}` })
      setDraft({ botId: CHIEF, invoiceId: invoice_id })
      setActiveId(c.conversation_id)
      qc.invalidateQueries({ queryKey: ['conversations'] })
      return null
    } catch (e) {
      return operationMessage(e)
    }
  }

  const refresh = async () => {
    const request = getWork(scope).attempt
    const id = request?.id ?? activeId
    try {
      if (id) {
        const data = await getConversation(id)
        qc.setQueryData(['conversation', id], data)
        if (request && data.messages.some((m) => m.role === 'user' && m.text === request.text && !request.before.includes(m.message_id))) {
          update({ attempt: null, error: null, text: '' })
          if (selectedScope.current === scope) setActiveId(id)
        }
      } else {
        qc.setQueryData(['conversations'], await listConversations())
      }
      await qc.invalidateQueries({ queryKey: ['conversations'] })
      const invoiceId = current?.context?.invoice_id ?? draft.invoiceId
      if (invoiceId) await Promise.all([
        qc.refetchQueries({ queryKey: ['invoice', invoiceId], type: 'active' }),
        qc.refetchQueries({ queryKey: ['findings', invoiceId], type: 'active' }),
        qc.refetchQueries({ queryKey: ['stores'], type: 'active' }),
      ])
      update({ mustRefresh: false, conflict: false, error: getWork(scope).attempt ? UNKNOWN_RECHECKED : null })
      return true
    } catch (error) {
      update({ error: `${getWork(scope).attempt ? `${UNKNOWN_SEND} ` : ''}${operationMessage(error, 'read')}` })
      return false
    }
  }
  const submit = async (text: string): Promise<boolean> => {
    const state = getWork(scope)
    if (state.attempt && state.attempt.text !== text) {
      update({ error: 'Kết quả câu hỏi trước chưa rõ. Hãy gửi lại đúng câu hỏi đó để kiểm tra.' })
      return false
    }
    if (state.pending || state.mustRefresh || state.conflict || current?.status === 'archived' || current?.messages.some((m) => m.status === 'pending')) return false
    const request = state.attempt ?? { text, createKey: crypto.randomUUID(), sendKey: crypto.randomUUID(), id: state.createdId ?? activeId, before: current?.messages.map((m) => m.message_id) ?? [] }
    // A side pane that squeezes the chat hides the question being sent; fold it so the question stays readable.
    if (pane && (document.querySelector('main.\\@container')?.clientWidth ?? Infinity) < CHAT_MIN_WIDTH) setPane(null)
    update({ pending: true, attempt: request, text, target: current ? { botId: botOf(current), invoiceId: current.context?.invoice_id, purchaseOrderId: current.context?.purchase_order_id, conversationId: current.conversation_id } : draft })
    try {
      const context = { ...(draft.botId !== CHIEF && { bot_id: draft.botId }), ...(draft.invoiceId && { invoice_id: draft.invoiceId }), ...(draft.purchaseOrderId && { purchase_order_id: draft.purchaseOrderId }) }
      if (!request.id) {
        const created = await createConversation((draft.title || text).slice(0, TITLE_MAX), Object.keys(context).length ? context : null, request.createKey)
        if (readSession()?.session_jwt !== session.session_jwt) return false
        request.id = created.conversation_id
        qc.setQueryData(['conversation', request.id], { ...created, messages: [] })
        update({ createdId: request.id, attempt: { ...request } })
      }
      await sendMessage(request.id, text, request.sendKey)
      if (readSession()?.session_jwt !== session.session_jwt) return false
      update({ attempt: null, error: null, text: '' })
      if (selectedScope.current === scope) setActiveId(request.id)
      await qc.invalidateQueries({ queryKey: ['conversations'] })
      await qc.invalidateQueries({ queryKey: ['conversation', request.id] })
      return true
    } catch (error) {
      update({ error: operationMessage(error) })
      if (error instanceof ApiError && error.status === 409) {
        update({ attempt: null, conflict: true, error: 'Hội thoại có câu hỏi đang chờ hoặc đã lưu trữ. Hãy làm mới trước khi hỏi tiếp.' })
      } else if (uncertainWrite(error)) {
        update({ mustRefresh: true, error: UNKNOWN_SEND })
        await refresh()
        return getWork(scope).attempt === null
      } else update({ attempt: null })
      return false
    } finally { update({ pending: false }) }
  }
  const archive = async () => {
    if (!activeId || getWork(scope).pending) return
    update({ pending: true, target: { botId: bot, conversationId: activeId, title: current?.title ?? undefined } })
    try {
      const data = await archiveConversation(activeId)
      qc.setQueryData(['conversation', data.conversation_id], (prev: unknown) => ({ ...(prev as object), ...data }))
      qc.setQueryData(['conversations'], (prev: Awaited<ReturnType<typeof listConversations>> | undefined) => prev?.map((c) => c.conversation_id === data.conversation_id ? data : c))
      for (const [key, value] of Object.entries(latest.current)) {
        if (value.createdId === data.conversation_id) updateWork(key, { createdId: null, attempt: null })
      }
      update({ error: null })
      await qc.invalidateQueries({ queryKey: ['conversations'] })
      await qc.invalidateQueries({ queryKey: ['conversation', data.conversation_id] })
    } catch (error) {
      update({ error: operationMessage(error), mustRefresh: uncertainWrite(error) })
    } finally { update({ pending: false }) }
  }
  const unavailableBot = bot !== CHIEF && (!bots.data?.some((b) => b.bot_id === bot && acceptsQuestions(b)))
  const blocked = mustRefresh ? 'Kết quả chưa rõ. Cần đọc lại hội thoại trước khi gửi lại.' : conflict ? 'Đang chờ câu trả lời hoặc hội thoại đã lưu trữ. Hãy làm mới.' : unavailableBot ? (bots.isPending ? 'Đang tải danh sách bot…' : bots.isError ? 'Không tải được danh sách bot. Hãy bấm Làm mới hội thoại để thử lại.' : 'Bot này hiện không nhận câu hỏi. Hãy chọn Kế toán trưởng hoặc tải lại.') : null

  const otherDrafts = Object.entries(work).filter(([id, value]) => id !== scope && value.text.trim() && !value.pending && !value.error).sort((a, b) => (b[1].updatedAt ?? 0) - (a[1].updatedAt ?? 0))
  const backgroundErrors = Object.entries(work).filter(([id, value]) => id !== scope && value.error && !value.pending && !value.dismissed)

  return (
    <div className="flex h-full flex-col">
      <div ref={setTourContainer} className="ml-[60px] shrink-0" />
      <div className="flex min-h-0 flex-1">
        <Sidebar
          conversations={(conversations.data ?? []).filter((c) => c.status === 'open')}
          conversationsLoading={conversations.isPending}
          conversationsError={conversations.error}
          onRefresh={() => conversations.refetch()}
          activeId={activeId}
          activeBot={bot}
          onOpen={open}
          onPane={setPane}
          tourContainer={tourContainer}
          footer={<AccountMenu session={session} onSettings={() => setSettingsOpen(true)} onStats={() => setPane({ kind: 'stats' })} onSignOut={onSignOut} />}
        />
        <div className="relative my-2 mr-2 flex min-h-0 min-w-0 flex-1 overflow-hidden rounded-2xl border border-line bg-canvas">
          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            {otherDrafts.slice(0, 1).map(([id, value]) => <Button key={id} variant="outline" className="mx-3 mt-2 flex h-8 min-w-0 shrink-0 justify-start gap-2 text-xs" onClick={() => { setDraft(value.target ?? { botId: CHIEF }); setDraftKey(id); setActiveId(value.target?.conversationId ?? null) }}><span className="min-w-0 truncate">Quay lại bản nháp: {value.text.slice(0, TITLE_MAX)}</span>{otherDrafts.length > 1 && <span className="shrink-0 text-muted">{otherDrafts.length} bản nháp</span>}</Button>)}
            {backgroundErrors.slice(0, 1).map(([id, value]) => (
              <div key={id} role="alert" className="shrink-0 border-b border-line bg-surface p-3 text-sm [overflow-wrap:anywhere]">
                <div className="flex items-center justify-between gap-2"><p className="text-xs text-muted">{backgroundErrors.length} thông báo</p><Button size="sm" onClick={() => updateWork(id, { dismissed: true })}>Ẩn thông báo</Button></div>
                <p className="line-clamp-2">{value.error}</p>
                <Button className="max-w-full" onClick={() => { setDraft(value.target ?? { botId: CHIEF }); setDraftKey(id); setActiveId(value.target?.conversationId ?? (id === value.createdId || conversations.data?.some((c) => c.conversation_id === id) ? id : null)) }}><span className="min-w-0 truncate">{value.text ? 'Quay lại câu hỏi: ' : 'Quay lại hội thoại: '}{(value.text || value.target?.title || 'Hội thoại').slice(0, TITLE_MAX)}{(value.text || value.target?.title || '').length > TITLE_MAX && '…'}</span></Button>
              </div>
            ))}
            {activeId && !current ? (
              <main aria-busy={!conversation.error} className="flex-1 p-6"><h1 className="font-semibold">Hội thoại</h1>{conversation.error ? <><ActionFeedback message={conversation.error instanceof ApiError && conversation.error.status === 404 ? 'Không tìm thấy cuộc trò chuyện của bạn.' : operationMessage(conversation.error, 'read')} /><Button onClick={() => conversation.refetch()}>Tải lại hội thoại</Button><Button onClick={() => open({ botId: CHIEF, fresh: true })}>Cuộc trò chuyện mới</Button></> : <p role="status">Đang tải hội thoại…</p>}</main>
            ) : (
              <ChatView
                key={scope}
                conversation={current}
                bot={bot}
                invoiceId={activeId ? undefined : draft.invoiceId}
                purchaseOrderId={activeId ? undefined : draft.purchaseOrderId}
                draftTitle={activeId ? undefined : draft.title}
                sending={local.pending}
                sendingText={local.pending ? local.text : undefined}
                draftText={local.text || (!activeId && !local.updatedAt ? draft.preparedText : undefined)}
                onDraftChange={(text) => update({ text })}
                onSend={submit}
                blocked={blocked}
                error={sendError ?? (conversation.error ? operationMessage(conversation.error, 'read') : null)}
                onRefresh={() => { void refresh(); void bots.refetch() }}
                onArchive={activeId ? () => { void archive() } : undefined}
                localNotice={notice?.id === activeId ? notice.text : undefined}
                onNew={(b) => open({ botId: b, fresh: true })}
                onAction={runAction}
                onUpload={upload}
                onOpenInvoice={(id) => setPane({ kind: 'invoice', invoiceId: id })}
                onOpenSource={(source) => {
                  const period = source.from && source.to ? { from: source.from, to: source.to, openKey: crypto.randomUUID() } : undefined
                  if (source.kind === 'invoice' && source.id) setPane({ kind: 'invoice', invoiceId: source.id })
                  else if (source.kind === 'purchase_order' && source.id) setPane({ kind: 'purchase_order', purchaseOrderId: source.id })
                  else if (source.kind === 'vendor' && source.id) setPane({ kind: 'vendor', vendorId: source.id })
                  else if (source.kind === 'stats') setPane({ kind: 'stats', period })
                  else if (source.kind === 'payments') setPane({ kind: 'history', period })
                  else if (source.kind === 'cashflow') setPane({ kind: 'cashflow' })
                }}
                onOpenPurchaseOrder={(id) => setPane({ kind: 'purchase_order', purchaseOrderId: id })}
                onOpenToday={() => setPane({ kind: 'today' })}
                onOpenAnalysis={(conversationId, batchId) => setPane({ kind: 'analysis', conversationId, batchId })}
                onAskDigest={(title, prompt) => open({ botId: CHIEF, fresh: true, title, preparedText: prompt })}
                paneInvoiceId={pane?.kind === 'invoice' ? pane.invoiceId : null}
              />
            )}
          </div>
          <AnimatePresence>{pane && <RightPane key="pane" pane={pane} userName={user.name} onClose={() => setPane(null)} onPane={setPane} onChat={open} />}</AnimatePresence>
        </div>
      </div>
      {settingsOpen && <SettingsDialog session={session} onClose={() => setSettingsOpen(false)} />}
    </div>
  )
}
