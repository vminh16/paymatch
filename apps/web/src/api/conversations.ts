import { evidenceReply } from '../sandbox/view'
import { jobScript, SEEDED_JOBS, seedConversations } from './mock-data'
import type { BotId, Conversation, ConversationDetail, JobEvent, Message } from './types'

// shortcut: in-memory fake of merchant-api /m/conversations; swap for httpx-equivalent fetch calls when core is up.
const store = seedConversations()
const jobs: Record<string, JobEvent[]> = { ...SEEDED_JOBS }
const MAX_TEXT = 2000
const DEMO_TEXT = 'Bản demo chưa có dữ liệu thật cho câu hỏi này. Khi nối với hệ thống, câu trả lời sẽ kèm nguồn cho từng con số.'

const now = () => new Date().toISOString()
const newId = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 10)}`
const find = (id: string) => {
  const conv = store.find((c) => c.conversation_id === id)
  if (!conv) throw new Error(`NOT_FOUND: ${id}`)
  return conv
}

export async function listConversations(): Promise<Conversation[]> {
  return store
    .filter((c) => c.status === 'open')
    .map(({ messages: _messages, ...c }) => c)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
}

export async function getConversation(id: string): Promise<ConversationDetail> {
  const conv = find(id)
  // Copy each message: the fake mutates replies in place, and shared references would hide the change from React Query.
  return { ...conv, messages: conv.messages.map((m) => ({ ...m })) }
}

export async function createConversation(title: string, context: Conversation['context'] = null): Promise<Conversation> {
  const conv: ConversationDetail = {
    conversation_id: newId('conv'),
    user_id: 'usr_owner',
    title,
    context,
    status: 'open',
    created_at: now(),
    updated_at: now(),
    messages: [],
  }
  store.unshift(conv)
  return conv
}

const blankMessage = { citations: [], unverified_values: [], tables: [], proposed_actions: [] }

// The user's own note in the thread (e.g. "uploaded file X"); no bot reply, the invoice card carries the investigation.
export async function addUserNote(conversationId: string, text: string) {
  const conv = find(conversationId)
  conv.messages.push({ ...blankMessage, message_id: newId('msg'), conversation_id: conversationId, role: 'user', text, job_id: null, created_at: now() })
  conv.updated_at = now()
}

export async function sendMessage(conversationId: string, text: string) {
  const trimmed = text.trim()
  if (!trimmed || trimmed.length > MAX_TEXT) throw new Error('VALIDATION_FAILED: text')
  const conv = find(conversationId)
  const userMsg: Message = { ...blankMessage, message_id: newId('msg'), conversation_id: conversationId, role: 'user', text: trimmed, job_id: null, created_at: now() }
  const reply: Message = { ...blankMessage, message_id: newId('msg'), conversation_id: conversationId, role: 'assistant', status: 'pending', text: '', job_id: newId('job'), created_at: now() }
  conv.messages.push(userMsg, reply)
  conv.updated_at = now()
  const script = jobScript(pickBots(conv.context?.bot_id, trimmed), Date.now())
  jobs[reply.job_id!] = script
  const invoiceId = conv.context?.invoice_id
  setTimeout(() => {
    Object.assign(reply, invoiceId ? evidenceReply(invoiceId, conv.context?.bot_id) : { text: DEMO_TEXT }, { status: 'completed' })
  }, Date.parse(script.at(-1)!.at) - Date.now())
  return { message_id: userMsg.message_id, reply_message_id: reply.message_id, job_id: reply.job_id }
}

// Events emitted so far: the fake replays the script on the clock, like the SSE stream would.
export async function getJobEvents(jobId: string): Promise<JobEvent[]> {
  const nowIso = now()
  return (jobs[jobId] ?? []).filter((e) => e.at <= nowIso)
}

// shortcut: keyword routing stands in for the supervisor's own choice of bots; remove with the fake.
const KEYWORDS: [RegExp, BotId][] = [
  [/giá|quy cách|hợp đồng/i, 'procurement'],
  [/phiếu nhập|công nợ|đơn đặt/i, 'accounts-payable'],
  [/tài khoản|gian lận|đổi tk|lừa/i, 'fraud-control'],
  [/thuế|vat|mst|hóa đơn điện tử/i, 'tax'],
  [/điện|nước|quán/i, 'branch-operations'],
  [/số dư|hạn mức|trả|chi/i, 'treasury'],
]

function pickBots(botId: BotId | undefined, text: string): BotId[] {
  if (botId && botId !== 'chief-accountant') return [botId]
  const hits = KEYWORDS.filter(([re]) => re.test(text)).map(([, id]) => id)
  return hits.length > 0 ? hits : ['procurement', 'accounts-payable', 'treasury']
}
