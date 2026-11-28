import { http } from './http'

export type ApiNotification = {
  notification_id: string
  kind: 'cross_alert_affected' | 'payment_failed' | 'daily_summary' | 'verification_needed' | 'bot_review_needed' | 'escrow_expiring'
  invoice_ids: string[]
  title: string
  body: string
  read_at: string | null
  created_at: string
}

export async function listNotifications(): Promise<ApiNotification[]> {
  const items: ApiNotification[] = []
  let cursor: string | null = null
  do {
    const page: { items: ApiNotification[]; next_cursor: string | null } = await http(`/m/notifications?limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    items.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return items
}

export async function markNotificationRead(id: string): Promise<void> {
  await http(`/m/notifications/${id}:read`, { method: 'POST' })
}
