import { afterEach, expect, it, vi } from 'vitest'
import { archiveConversation, createConversation, getConversation, listConversations, sendMessage } from './conversations'
import { saveSession } from '../lib/session'

afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear() })
const reply = (data: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(data), { status }))
it('reads every page and sends context and stable idempotency keys over authenticated HTTP', async () => {
  saveSession({ session_jwt: 'jwt', expires_at: '2099-01-01', user: { user_id: 'u', name: 'Lan', role: 'owner', store_ids: [] } })
  const fetch = vi.fn((url: string, init?: RequestInit) => {
    if ((init?.method ?? 'GET') === 'GET' && !init?.body && url.startsWith('/m/conversations?')) return reply(url.includes('cursor=') ? { items: [{ conversation_id: 'second' }], next_cursor: null } : { items: [{ conversation_id: 'first' }], next_cursor: 'next page' })
    return reply({ conversation_id: 'con', message_id: 'msg', reply_message_id: 'reply', job_id: 'job' })
  })
  vi.stubGlobal('fetch', fetch)
  expect((await listConversations()).map((c) => c.conversation_id)).toEqual(['first', 'second'])
  await createConversation('Thuế', { bot_id: 'tax', invoice_id: 'inv' }, 'create-key')
  await getConversation('con')
  await sendMessage('con', 'Hỏi', 'send-key')
  await sendMessage('con', 'Hỏi', 'send-key')
  await archiveConversation('con', 'archive-key')
  const writes = fetch.mock.calls.filter(([, init]) => init?.body)
  expect(writes.map(([, init]) => init?.headers)).toEqual(['create-key', 'send-key', 'send-key', 'archive-key'].map((key) => ({ Authorization: 'Bearer jwt', 'Content-Type': 'application/json', 'Idempotency-Key': key })))
  expect(JSON.parse(String(writes[0][1]?.body))).toEqual({ title: 'Thuế', context: { bot_id: 'tax', invoice_id: 'inv' } })
  expect(writes.map(([url]) => url)).toEqual(['/m/conversations', '/m/conversations/con/messages', '/m/conversations/con/messages', '/m/conversations/con:archive'])
})
