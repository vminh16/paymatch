import type { Conversation, JobEvent } from '../api/types'
export const conversations: Conversation[] = [
  { conversation_id: 'conv_cups', user_id: 'u', title: 'Cốc', context: { invoice_id: 'inv_cups_0412' }, status: 'open', created_at: '', updated_at: '' },
  { conversation_id: 'conv_water', user_id: 'u', title: 'Nước', context: { bot_id: 'branch-operations' }, status: 'open', created_at: '', updated_at: '' },
]
export const events: JobEvent[] = [
  { event: 'supervisor.step', at: '1970-01-01T00:00:00.000Z' },
  { event: 'bot.started', bot_id: 'procurement', at: '1970-01-01T00:00:00.400Z' },
  { event: 'bot.tool_called', bot_id: 'procurement', tool_id: 'price_check', at: '1970-01-01T00:00:00.800Z' },
  { event: 'bot.finished', bot_id: 'procurement', at: '1970-01-01T00:00:01.000Z' },
  { event: 'bot.started', bot_id: 'tax', at: '1970-01-01T00:00:01.200Z' },
  { event: 'bot.finished', bot_id: 'tax', at: '1970-01-01T00:00:02.000Z' },
  { event: 'job.completed', at: '1970-01-01T00:00:03.000Z' },
]
