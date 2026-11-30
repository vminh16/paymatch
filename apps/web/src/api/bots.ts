import { useQuery } from '@tanstack/react-query'
import { BOTS } from '../bots'
import { http } from './http'

export type Bot = {
  bot_id: string; scope: 'system' | 'tenant'; enabled: boolean; archived: boolean; active_version: number | null; updated_at: string
  versions: { version: number; status: 'draft' | 'pending_review' | 'active' | 'disabled' | 'archived'; manifest: { id: string; name: string; description: string; task_types?: string[]; required_for?: string[] }; created_by: string; created_at: string; reviewed_by: string | null }[]
}
export const listBots = () => http<Bot[]>('/m/bots')
export const activeManifest = (bot: Bot) => bot.versions.find((v) => v.version === bot.active_version && v.status === 'active')?.manifest
export const acceptsQuestions = (bot: Bot) => bot.enabled && !bot.archived && bot.bot_id !== 'chief-accountant' && !!activeManifest(bot)?.task_types?.includes('question')
export const useBots = (enabled = true) => useQuery({ enabled, queryKey: ['bots'], queryFn: listBots, retry: false })
export function useBotDisplay(id: string) {
  const manifest = useBots().data?.map((b) => ({ id: b.bot_id, manifest: activeManifest(b) })).find((b) => b.id === id)?.manifest
  return { ...(BOTS[id] ?? { ...BOTS['chief-accountant'], name: 'Trợ lý', role: 'Hỏi đáp' }), ...(manifest ? { name: manifest.name, role: manifest.description } : {}) }
}
