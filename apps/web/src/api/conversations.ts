import { http } from './http'
import type { Conversation, ConversationDetail } from './types'

const path = (id: string) => `/m/conversations/${encodeURIComponent(id)}`
const headers = (key: string) => ({ 'Idempotency-Key': key })

export async function listConversations(): Promise<Conversation[]> {
  const result: Conversation[] = []
  const params = new URLSearchParams({ limit: '100' })
  for (;;) {
    const page = await http<{ items: Conversation[]; next_cursor: string | null }>(`/m/conversations?${params}`)
    result.push(...page.items)
    if (!page.next_cursor) return result
    params.set('cursor', page.next_cursor)
  }
}
export const getConversation = (id: string) => http<ConversationDetail>(path(id))
export const createConversation = (title: string, context: Conversation['context'] = null, key: string = crypto.randomUUID()) =>
  http<Conversation>('/m/conversations', { body: { title, context }, headers: headers(key) })
// The caller retains this key until the send's outcome is known, including across a retry.
export const sendMessage = (id: string, text: string, key: string) =>
  http<{ message_id: string; reply_message_id: string; job_id: string }>(`${path(id)}/messages`, { body: { text }, headers: headers(key) })
export const archiveConversation = (id: string, key: string = crypto.randomUUID()) =>
  http<Conversation>(`${path(id)}:archive`, { body: {}, headers: headers(key) })
