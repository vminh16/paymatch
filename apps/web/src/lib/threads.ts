import type { BotId, Conversation } from '../api/types'

// `fresh` forces a new thread (e.g. "new chat", a question about a vendor or a notification).
export type ChatTarget = { botId: BotId; invoiceId?: string; purchaseOrderId?: string; title?: string; conversationId?: string; fresh?: boolean; preparedText?: string }

export const botOf = (c: Conversation): BotId => c.context?.bot_id ?? 'chief-accountant'

// Reuse the thread that already matches the target (same bot, same invoice) instead of opening duplicates.
export function findThread(conversations: Conversation[], target: ChatTarget): Conversation | undefined {
  conversations = conversations.filter((c) => c.status === 'open')
  if (target.conversationId) return conversations.find((c) => c.conversation_id === target.conversationId)
  if (target.fresh) return undefined
  return conversations.find((c) => botOf(c) === target.botId && c.context?.invoice_id === target.invoiceId && c.context?.purchase_order_id === target.purchaseOrderId)
}
