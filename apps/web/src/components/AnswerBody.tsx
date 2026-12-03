import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { CitationSource, Message } from '../api/types'
import { splitCitations } from '../lib/citations'

type Props = {
  text: string
  citations: Message['citations']
  reveal?: boolean
  onOpenSource?: (source: NonNullable<CitationSource['open']>) => void
}

export function CitationValue({ text, source, onOpenSource }: { text: string; source?: CitationSource; onOpenSource?: Props['onOpenSource'] }) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const label = source?.label ?? 'Theo dữ liệu đã đối chiếu'
  const target = source?.open
  const navigable = target && onOpenSource
  return <span className="relative inline">
    <button ref={trigger} type="button" role={navigable ? 'link' : undefined} aria-label={`${text} · ${label}`} aria-expanded={navigable ? undefined : open} aria-haspopup={navigable ? undefined : 'dialog'} className="inline cursor-pointer rounded-sm text-left font-medium text-inherit underline decoration-accent/50 decoration-dotted underline-offset-4 hover:decoration-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent" onClick={() => navigable ? onOpenSource(target) : setOpen((value) => !value)}>{text}</button>
    {open && <span role="dialog" aria-label="Nguồn số liệu" onKeyDown={(event) => { if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() } }} className="absolute bottom-full left-0 z-20 mb-2 block w-56 max-w-[70vw] rounded-xl border border-line bg-surface p-3 text-sm leading-relaxed shadow-lg">
      {label}<button type="button" autoFocus className="mt-2 block text-xs underline" onClick={() => { setOpen(false); trigger.current?.focus() }}>Đóng nguồn</button>
    </span>}
  </span>
}

export function AnswerBody({ text, citations, reveal = false, onOpenSource }: Props) {
  const reduced = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches
  const [length, setLength] = useState(reveal && !reduced ? 0 : text.length)
  useEffect(() => {
    if (!reveal || reduced) return
    const ends = [...text.matchAll(/\S+\s*/g)].map((match) => match.index + match[0].length)
    const group = Math.max(1, Math.ceil(ends.length / 60))
    let step = 0
    const timer = window.setInterval(() => {
      step += group
      setLength(ends[Math.min(step, ends.length) - 1] ?? text.length)
      if (step >= ends.length) window.clearInterval(timer)
    }, 40)
    return () => window.clearInterval(timer)
  }, [text, reveal, reduced])
  const revealing = reveal && !reduced && length < text.length
  const inline = (value: string): ReactNode => value.split(/(\*\*[^*]+\*\*)/g).map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**')) return <strong key={index} className="font-semibold">{inline(part.slice(2, -2))}</strong>
    return splitCitations(part, citations.flatMap((citation) => citation.values)).map((segment, i) => {
      const citation = segment.cited && citations.find((c) => splitCitations(segment.text, c.values).some((s) => s.cited))
      return citation ? <CitationValue key={`${index}-${i}`} text={segment.text} source={citation.source} onOpenSource={onOpenSource} /> : <span key={`${index}-${i}`}>{segment.text}</span>
    })
  })
  return <div className="mt-3 space-y-4 text-[16px] leading-[1.65] [overflow-wrap:anywhere]">
    {revealing && <div className="sr-only"><Structure text={text} inline={(value) => value.replace(/\*\*([^*]+)\*\*/g, '$1')} /></div>}
    <div aria-hidden={revealing || undefined} className={revealing ? 'pointer-events-none space-y-4' : 'space-y-4'} inert={revealing || undefined}>
      <Structure text={revealing ? text.slice(0, length) : text} inline={inline} />
    </div>
  </div>
}

function Structure({ text, inline }: { text: string; inline: (text: string) => ReactNode }) {
  const lines = text.split('\n')
  const blocks: ReactNode[] = []
  for (let index = 0; index < lines.length;) {
    if (!lines[index].trim()) { index++; continue }
    // Models sometimes write a markdown pipe table in the text; show it as a table, never as raw pipes.
    if (/^\s*\|.*\|\s*$/.test(lines[index])) {
      const rows: string[][] = []
      while (index < lines.length && /^\s*\|.*\|\s*$/.test(lines[index])) {
        const cells = lines[index].trim().slice(1, -1).split('|').map((cell) => cell.trim())
        if (!cells.every((cell) => /^:?-{2,}:?$/.test(cell))) rows.push(cells)
        index++
      }
      const [head, ...body] = rows
      blocks.push(<div key={index} className="overflow-x-auto rounded-xl border border-line"><table className="w-full text-[14px]">
        <thead className="bg-canvas text-left"><tr>{head.map((cell, i) => <th key={i} className="px-3 py-2 font-semibold">{inline(cell)}</th>)}</tr></thead>
        <tbody>{body.map((row, r) => <tr key={r} className="border-t border-line">{row.map((cell, i) => <td key={i} className="px-3 py-2">{inline(cell)}</td>)}</tr>)}</tbody>
      </table></div>)
      continue
    }
    const list = /^(\s*)([-*+] |\d+[.)] )(.*)$/.exec(lines[index])
    if (list) {
      const ordered = /^\d/.test(list[2])
      const items: ReactNode[] = []
      const start = ordered ? Number.parseInt(list[2], 10) : undefined
      while (index < lines.length) {
        const item = /^(\s*)([-*+] |\d+[.)] )(.*)$/.exec(lines[index])
        if (!item || /^\d/.test(item[2]) !== ordered) break
        items.push(<li key={index} className="pl-1">{inline(item[3])}</li>)
        index++
      }
      blocks.push(ordered ? <ol key={index} start={start} className="list-decimal space-y-2 pl-6">{items}</ol> : <ul key={index} className="list-disc space-y-2 pl-6">{items}</ul>)
    } else {
      const paragraph: string[] = []
      do { paragraph.push(lines[index++]) } while (index < lines.length && lines[index].trim() && !/^\s*(?:[-*+] |\d+[.)] )/.test(lines[index]))
      blocks.push(<p key={index} className="whitespace-pre-line">{inline(paragraph.join('\n'))}</p>)
    }
  }
  return <>{blocks}</>
}
