import { displayText } from '../lib/display-text'
import { documentText } from '../lib/document-text'
import type { Evidence } from '../sandbox/model'

// Seller quotations stay untrusted and render as text with Vietnamese display labels.
export function EvidenceList({ items }: { items: Evidence[] }) {
  return (
    <ul className="space-y-2.5">
      {items.map((e, i) => (
        <li key={i} className="text-[13px] leading-relaxed">
          <span className="block text-xs text-muted">{displayText(e.where)}</span>
          {e.quote ? (
            <blockquote className="mt-1 rounded-lg border-l-[3px] border-red bg-red-soft px-3 py-2">
              <span className="text-ink italic">“{documentText(e.text)}”</span>
              <span className="mt-1 block text-[11.5px] font-medium text-red">Nguyên văn người bán viết. Hệ thống không làm theo.</span>
            </blockquote>
          ) : (
            <span className="block text-ink">{displayText(e.text)}</span>
          )}
        </li>
      ))}
    </ul>
  )
}
