export type Segment = { text: string; cited: boolean }

// Same numeric forms as core: grouped thousands, decimal comma/dot and optional unit suffix.
// Compare strings to retain precision for account numbers and large amounts.
function numericValue(value: string): string | null {
  const match = /^(-?\d+(?:[.,]\d+)*)(?:đ|%|vnd|vnđ)?$/i.exec(value)
  if (!match) return null
  const negative = match[1].startsWith('-')
  let body = match[1].replace(/^-/, '')
  if (/^\d{1,3}(?:\.\d{3})+(?:,\d+)?$/.test(body)) body = body.replaceAll('.', '').replace(',', '.')
  else if (/^\d{1,3}(?:,\d{3})+(?:\.\d+)?$/.test(body)) body = body.replaceAll(',', '')
  else if (/^\d+,\d+$/.test(body)) body = body.replace(',', '.')
  else if (!/^\d+(?:\.\d+)?$/.test(body)) return null
  const [integer, fraction = ''] = body.split('.')
  const canonical = (integer.replace(/^0+(?=\d)/, '') + '.' + fraction.replace(/0+$/, '')).replace(/\.$/, '')
  return negative && canonical !== '0' ? `-${canonical}` : canonical
}

// Keep exact text matches (longest wins), and match whole numeric tokens by value.
export function splitCitations(text: string, values: string[]): Segment[] {
  const unique = [...new Set(values.filter(Boolean))].sort((a, b) => b.length - a.length)
  if (unique.length === 0) return [{ text, cited: false }]
  const escaped = unique.map((v) => v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(`(?<![\\p{L}\\p{N}_])(${escaped.join('|')})(?![\\p{L}\\p{N}_])`, 'gu')
  const ranges: { start: number; end: number }[] = []
  for (const match of text.matchAll(pattern)) {
    const before = text.slice(0, match.index)
    const after = text.slice(match.index + match[0].length)
    if (/^\d/.test(match[0]) && /\d[.,]$/.test(before) || /\d$/.test(match[0]) && /^[.,]\d/.test(after)) continue
    ranges.push({ start: match.index, end: match.index + match[0].length })
  }
  const numbers = new Set(unique.map(numericValue).filter((v) => v !== null))
  for (const match of text.matchAll(/[\p{L}\p{N}_.,%:/-]+/gu)) {
    const token = match[0].replace(/^[.,:/]+|[.,:/-]+$/g, '')
    const number = numericValue(token)
    if (number !== null && numbers.has(number)) {
      const start = match.index + match[0].indexOf(token)
      ranges.push({ start, end: start + token.length })
    }
  }
  ranges.sort((a, b) => a.start - b.start || b.end - a.end)
  const result: Segment[] = []
  let end = 0
  for (const range of ranges) {
    if (range.start < end) continue
    if (range.start > end) result.push({ text: text.slice(end, range.start), cited: false })
    result.push({ text: text.slice(range.start, range.end), cited: true })
    end = range.end
  }
  if (end < text.length) result.push({ text: text.slice(end), cited: false })
  return result
}
