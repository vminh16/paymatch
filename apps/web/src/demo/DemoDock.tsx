import { FlaskConical, X } from 'lucide-react'
import { useState } from 'react'
import { dayLabel } from '../lib/format'
import * as core from '../sandbox/core'
import { SCENARIOS } from '../sandbox/seed'
import { useSandbox } from '../sandbox/view'

// Demo operator controls (stand-in for /sim/scenario and, for the cross alert, the MoMo console).
// Not part of the merchant UI: it sits outside the app frame and is only built in when DEMO_MODE is on.
export const DEMO_MODE = import.meta.env.DEV || import.meta.env.VITE_DEMO_MODE === 'true'

export function DemoDock() {
  const s = useSandbox()
  const [open, setOpen] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const act = (label: string, fn: () => unknown) => {
    fn()
    setDone(label)
  }
  return (
    <div className="fixed right-3 bottom-3 z-50 flex flex-col items-end gap-2">
      {open && (
        <section aria-label="Bảng điều khiển demo" className="w-72 rounded-2xl border border-dashed border-muted/50 bg-surface p-3 shadow-[0_12px_40px_-12px_rgba(22,23,26,0.25)]">
          <header className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-semibold">Bảng điều khiển demo</h2>
              <p className="text-xs text-muted">Người điều khiển demo dùng, không thuộc app của chủ chuỗi. Giờ giả lập: {dayLabel(s.today)} {core.nowIso().slice(11, 16)}.</p>
            </div>
            <button aria-label="Đóng bảng điều khiển demo" onClick={() => setOpen(false)} className="grid size-7 place-items-center rounded-lg text-muted hover:bg-hover"><X size={15} aria-hidden /></button>
          </header>
          <ul className="mt-2 space-y-1.5">
            {SCENARIOS.map((x) => (
              <li key={x.id}>
                <button onClick={() => act(x.label, x.run)} className="w-full rounded-xl border border-line px-3 py-2 text-left hover:bg-hover">
                  <span className="block text-[13px] font-medium">{x.label}</span>
                  <span className="block text-xs text-muted">{x.hint}</span>
                </button>
              </li>
            ))}
            <li>
              <button onClick={() => act('Khôi phục dữ liệu demo', core.resetDemo)} className="w-full rounded-xl px-3 py-2 text-left text-[13px] text-muted hover:bg-hover">Khôi phục dữ liệu demo</button>
            </li>
          </ul>
          {done && <p role="status" className="px-1 pt-2 text-xs text-green">Đã chạy: {done}</p>}
        </section>
      )}
      <button
        aria-label="Bảng điều khiển demo"
        aria-expanded={open}
        title="Bảng điều khiển demo"
        onClick={() => setOpen((o) => !o)}
        className="grid size-9 place-items-center rounded-full border border-dashed border-muted/60 bg-surface text-muted hover:text-ink"
      >
        <FlaskConical size={16} aria-hidden />
      </button>
    </div>
  )
}
