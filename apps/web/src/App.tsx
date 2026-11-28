import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useLayoutEffect, useState } from 'react'
import { addUserNote, createConversation, getConversation, listConversations, sendMessage } from './api/conversations'
import type { BotId, ProposedAction } from './api/types'
import { AccountMenu, SettingsDialog } from './components/Account'
import { ChatView } from './components/ChatView'
import { RightPane, type Pane } from './components/RightPane'
import { Sidebar } from './components/Sidebar'
import { DemoDock, DEMO_MODE } from './demo/DemoDock'
import { Landing } from './landing/Landing'
import { SignIn, type SignInKind } from './landing/SignIn'
import { applyPreferences, DEFAULT_PREFERENCES, loadPreferences, usePreferences, watchSystemTheme } from './lib/preferences'
import { clearSession, readSession, saveSession } from './lib/session'
import { botOf, findThread, type ChatTarget } from './lib/threads'
import { getMe, type Session } from './api/auth'
import { ApiError, getState, ingest } from './sandbox/core'
import { XmlUnparseable } from './sandbox/xml'
import { useTenantEvents } from './api/queries'

const PENDING_POLL_MS = 500
const TITLE_MAX = 60
const CHIEF: BotId = 'chief-accountant'
const FIRST_CONVERSATION = 'conv_cups'

export default function App() {
  const qc = useQueryClient()
  const [session, setSession] = useState<Session | null>(readSession)

  // Load the first screen's data before switching, so the chat fades in complete instead of popping in piece by piece.
  const signIn = async (next: Session) => {
    saveSession(next)
    await Promise.all([
      qc.prefetchQuery({ queryKey: ['me'], queryFn: () => getMe(next) }),
      qc.prefetchQuery({ queryKey: ['conversations'], queryFn: listConversations }),
      qc.prefetchQuery({ queryKey: ['conversation', FIRST_CONVERSATION], queryFn: () => getConversation(FIRST_CONVERSATION) }),
    ])
    setSession(next)
  }
  const signOut = () => {
    clearSession()
    qc.clear()
    setSession(null)
  }

  return (
    <>
      <AnimatePresence mode="wait">
        <motion.div key={session?.session_jwt ?? 'signed-out'} className="h-full" initial={{ opacity: 0, scale: 0.985 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3, ease: [0.2, 0.7, 0.2, 1] }}>
          {session ? <Workspace session={session} onSignOut={signOut} /> : <SignedOut onSignIn={signIn} />}
        </motion.div>
      </AnimatePresence>
      {DEMO_MODE && <DemoDock />}
    </>
  )
}

// Before sign-in: the public landing page, then the merchant sign-in. The console is a separate app.
function SignedOut({ onSignIn }: { onSignIn: (s: Session) => void }) {
  const [view, setView] = useState<'landing' | SignInKind>('landing')
  useLayoutEffect(() => applyPreferences(DEFAULT_PREFERENCES), [])
  useEffect(() => watchSystemTheme(() => applyPreferences(DEFAULT_PREFERENCES)), [])
  return (
    <AnimatePresence mode="wait">
      <motion.div key={view === 'landing' ? 'landing' : 'signin'} className="h-full" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}>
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
  // Before paint, so the user's theme never flashes in after the public pages' colours.
  useLayoutEffect(() => applyPreferences(prefs), [prefs])
  useEffect(() => watchSystemTheme(() => applyPreferences(loadPreferences(user.user_id))), [user.user_id])
  const [activeId, setActiveId] = useState<string | null>(FIRST_CONVERSATION)
  const [draft, setDraft] = useState<ChatTarget>({ botId: CHIEF })
  const [pane, setPane] = useState<Pane | null>(null)

  const conversations = useQuery({ queryKey: ['conversations'], queryFn: listConversations })
  const conversation = useQuery({
    queryKey: ['conversation', activeId],
    queryFn: () => getConversation(activeId!),
    enabled: activeId !== null,
    // Stand-in for the SSE stream: poll until the assistant reply leaves `pending`.
    refetchInterval: (q) => (q.state.data?.messages.some((m) => m.status === 'pending') ? PENDING_POLL_MS : false),
  })
  const current = activeId ? (conversation.data ?? null) : null
  const bot = current ? botOf(current) : draft.botId

  const open = (target: ChatTarget) => {
    const thread = findThread(conversations.data ?? [], target)
    setDraft(target)
    setActiveId(thread?.conversation_id ?? null)
    if (target.invoiceId) setPane({ kind: 'invoice', invoiceId: target.invoiceId })
  }

  // Proposed actions are buttons that lead to the normal screens; nothing here approves or pays.
  const runAction = (a: ProposedAction) => {
    if (a.kind === 'open_invoice' && a.target_ids[0]) setPane({ kind: 'invoice', invoiceId: a.target_ids[0] })
    if (a.kind === 'open_approval_queue') setPane({ kind: 'queue' })
    if (a.kind === 'open_account_change' && a.target_ids[0]) {
      const blocked = getState().invoices.find((i) => i.vendor_id === a.target_ids[0] && i.status === 'blocked')
      if (blocked) setPane({ kind: 'invoice', invoiceId: blocked.invoice_id })
    }
    if (a.kind === 'preview_bulk_approval') setPane({ kind: 'bulk' })
  }

  // XML upload: ingest runs the parser and starts the job; the new thread shows the investigation live.
  const upload = (file: { name: string; xml: string }): string | null => {
    try {
      const inv = ingest({ source: 'upload', xml: file.xml })
      void createConversation(`Hóa đơn tải lên: ${file.name}`.slice(0, TITLE_MAX), { invoice_id: inv.invoice_id }).then(async (c) => {
        await addUserNote(c.conversation_id, `Tải lên ${file.name}`)
        setDraft({ botId: CHIEF, invoiceId: inv.invoice_id })
        setActiveId(c.conversation_id)
        qc.invalidateQueries({ queryKey: ['conversations'] })
      })
      return null
    } catch (e) {
      return e instanceof ApiError || e instanceof XmlUnparseable ? e.message.replace(/^XML_UNPARSEABLE: /, 'File không đọc được: ') : 'Không đọc được file này'
    }
  }

  const send = useMutation({
    mutationFn: async (text: string) => {
      const context = { ...(draft.botId !== CHIEF && { bot_id: draft.botId }), ...(draft.invoiceId && { invoice_id: draft.invoiceId }) }
      const id = activeId ?? (await createConversation((draft.title || text).slice(0, TITLE_MAX), Object.keys(context).length ? context : null)).conversation_id
      await sendMessage(id, text)
      return id
    },
    onSuccess: (id) => {
      setActiveId(id)
      qc.invalidateQueries({ queryKey: ['conversations'] })
      qc.invalidateQueries({ queryKey: ['conversation', id] })
    },
  })

  return (
    <div className="flex h-full">
      <Sidebar
        conversations={conversations.data ?? []}
        activeId={activeId}
        activeBot={bot}
        onOpen={open}
        onPane={setPane}
        footer={<AccountMenu session={session} onSettings={() => setSettingsOpen(true)} onStats={() => setPane({ kind: 'stats' })} onSignOut={onSignOut} />}
      />
      <div className="relative my-2 mr-2 flex min-w-0 flex-1 overflow-hidden rounded-2xl border border-line bg-canvas">
        {activeId && !current ? (
          <main aria-busy="true" className="flex-1" />
        ) : (
          <ChatView
            key={activeId ?? `draft-${draft.botId}-${draft.invoiceId ?? ''}-${draft.title ?? ''}`}
            conversation={current}
            bot={bot}
            invoiceId={activeId ? undefined : draft.invoiceId}
            draftTitle={activeId ? undefined : draft.title}
            sending={send.isPending}
            onSend={(t) => send.mutate(t)}
            onNew={(b) => open({ botId: b, fresh: true })}
            onAction={runAction}
            onUpload={upload}
            onOpenInvoice={(id) => setPane({ kind: 'invoice', invoiceId: id })}
            paneInvoiceId={pane?.kind === 'invoice' ? pane.invoiceId : null}
          />
        )}
        <AnimatePresence>{pane && <RightPane key="pane" pane={pane} userName={user.name} onClose={() => setPane(null)} onPane={setPane} onChat={open} />}</AnimatePresence>
      </div>
      {settingsOpen && <SettingsDialog session={session} onClose={() => setSettingsOpen(false)} />}
    </div>
  )
}
