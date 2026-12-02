import type { BotMemoryReference } from '../api/types'

export function MemoryReferences({ notes }: { notes?: BotMemoryReference[] }) {
  if (!notes?.length) return null
  return (
    <section aria-label="Ghi nhớ tham khảo" className="mt-2 rounded-lg bg-ground px-3 py-2 text-sm">
      <h4 className="text-xs font-medium text-muted">Ghi nhớ tham khảo</h4>
      <ul className="space-y-1.5 pt-1">
        {notes.map((note) => <li key={note.memory_id} className="break-words whitespace-pre-wrap">{note.content}</li>)}
      </ul>
    </section>
  )
}
