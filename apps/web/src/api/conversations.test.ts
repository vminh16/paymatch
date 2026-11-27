import { describe, expect, it } from 'vitest'
import { createConversation, getConversation, sendMessage } from './conversations'

describe('fake conversations api', () => {
  it('adds the question and a pending reply', async () => {
    const { conversation_id: id } = await createConversation('Thử', { bot_id: 'tax' })
    const res = await sendMessage(id, '  Hôm nay có gì?  ')
    const conv = await getConversation(id)
    expect(conv.messages.map((m) => [m.role, m.status])).toEqual([['user', undefined], ['assistant', 'pending']])
    expect(conv.messages[0].text).toBe('Hôm nay có gì?')
    expect(conv.messages[1].message_id).toBe(res.reply_message_id)
    expect(conv.context).toEqual({ bot_id: 'tax' })
  })

  it('rejects empty and over-long text', async () => {
    await expect(sendMessage('conv_cups', '   ')).rejects.toThrow('VALIDATION_FAILED')
    await expect(sendMessage('conv_cups', 'x'.repeat(2001))).rejects.toThrow('VALIDATION_FAILED')
  })
})
