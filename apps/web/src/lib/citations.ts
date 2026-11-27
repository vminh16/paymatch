export type Segment = { text: string; cited: boolean }

// Splits assistant text so values backed by a tool call can be marked; longest values win on overlap.
export function splitCitations(text: string, values: string[]): Segment[] {
  const unique = [...new Set(values.filter(Boolean))].sort((a, b) => b.length - a.length)
  if (unique.length === 0) return [{ text, cited: false }]
  const escaped = unique.map((v) => v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(`(${escaped.join('|')})`, 'g')
  return text
    .split(pattern)
    .filter((part) => part !== '')
    .map((part) => ({ text: part, cited: unique.includes(part) }))
}
