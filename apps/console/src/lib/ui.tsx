import { X } from 'lucide-react'
import { createContext, useContext, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { ApiError } from '../sandbox/core'
import type { BotId } from '../sandbox/model'
import { cn } from './cn'
import { BOT_COLOR, type Tone } from './labels'

const TONE: Record<Tone, string> = {
  red: 'bg-red-soft text-red',
  amber: 'bg-amber-soft text-amber',
  green: 'bg-green-soft text-green',
  violet: 'bg-violet-soft text-violet',
  momo: 'bg-soft text-momo',
  muted: 'bg-hover text-muted',
}
export const Pill = ({ tone, children, className }: { tone: Tone; children: ReactNode; className?: string }) => (
  <span className={cn('inline-flex items-center gap-1 rounded px-1.5 py-px text-[12px] font-medium whitespace-nowrap', TONE[tone], className)}>{children}</span>
)

type Variant = 'primary' | 'danger' | 'ghost' | 'outline'
const VARIANT: Record<Variant, string> = {
  primary: 'bg-momo text-white hover:bg-momo/90',
  danger: 'bg-red text-white hover:bg-red/90',
  outline: 'border border-line bg-surface hover:bg-hover',
  ghost: 'text-ink/80 hover:bg-hover',
}
export function Button({ variant = 'outline', className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return <button {...rest} className={cn('inline-flex h-8 items-center justify-center gap-1.5 rounded-md px-3 text-[13px] font-medium whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-45', VARIANT[variant], className)} />
}

export const Card = ({ className, children }: { className?: string; children: ReactNode }) => (
  <div className={cn('rounded-xl border border-line bg-surface', className)}>{children}</div>
)

export const Empty = ({ title, hint }: { title: string; hint?: string }) => (
  <div className="px-4 py-10 text-center">
    <p className="text-[14px] font-medium">{title}</p>
    {hint && <p className="mx-auto mt-1 max-w-sm text-[13px] text-muted">{hint}</p>}
  </div>
)

// A bot is identified by name; the colour dot only helps scan a long trace.
export const BotDot = ({ id }: { id: BotId }) => <span aria-hidden className="inline-block size-2 shrink-0 rounded-full" style={{ background: BOT_COLOR[id] }} />

// ---------- table: the default way to show lists in the console ----------
export function Table({ head, children, className }: { head: ReactNode[]; children: ReactNode; className?: string }) {
  return (
    <div className={cn('overflow-x-auto rounded-xl border border-line bg-surface', className)}>
      <table className="w-full text-[13.5px]">
        <thead className="border-b border-line bg-ground/70 text-left text-[12px] text-muted">
          <tr>{head.map((h, i) => <th key={i} className="px-4 py-2.5 font-medium whitespace-nowrap">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  )
}
export const Td = ({ children, className }: { children?: ReactNode; className?: string }) => <td className={cn('px-4 py-2.5 align-middle', className)}>{children}</td>

// ---------- actions: run a console call, show success or the API's own message ----------
type Toast = { id: number; tone: 'ok' | 'error'; text: string }
const ToastCtx = createContext<(t: Omit<Toast, 'id'>) => void>(() => {})
const TOAST_MS = 4000

export function ToastHost({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = (t: Omit<Toast, 'id'>) => {
    const id = Date.now() + Math.random()
    setToasts((xs) => [...xs, { ...t, id }])
    setTimeout(() => setToasts((xs) => xs.filter((x) => x.id !== id)), TOAST_MS)
  }
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-[70] flex flex-col items-end gap-2">
        {toasts.map((t) => (
          <div key={t.id} role={t.tone === 'error' ? 'alert' : 'status'} className={cn('rounded-md px-3.5 py-2 text-[13.5px] text-white shadow-md', t.tone === 'ok' ? 'bg-ink' : 'bg-red')}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function useAct() {
  const push = useContext(ToastCtx)
  return (fn: () => unknown, done?: string): boolean => {
    try {
      fn()
      if (done) push({ tone: 'ok', text: done })
      return true
    } catch (e) {
      if (!(e instanceof ApiError)) throw e
      push({ tone: 'error', text: e.message })
      return false
    }
  }
}

// ---------- dialog: every risky action states its effect and asks why ----------
export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const id = useId()
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/25 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby={id} onKeyDown={(e) => e.key === 'Escape' && onClose()} className={cn('w-full rounded-2xl bg-surface p-6 shadow-2xl', wide ? 'max-w-2xl' : 'max-w-md')}>
        <div className="flex items-start gap-3">
          <h2 id={id} className="text-[16px] font-semibold">{title}</h2>
          <button aria-label="Đóng" onClick={onClose} className="ml-auto grid size-7 place-items-center rounded-md text-muted hover:bg-hover"><X size={16} aria-hidden /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function ReasonDialog({ title, effect, label = 'Lý do', confirm, danger, ready = true, onConfirm, onClose, children }: {
  title: string
  ready?: boolean
  effect?: ReactNode
  label?: string
  confirm: string
  danger?: boolean
  onConfirm: (reason: string) => boolean
  onClose: () => void
  children?: ReactNode
}) {
  const [reason, setReason] = useState('')
  const box = useRef<HTMLTextAreaElement>(null)
  useEffect(() => box.current?.focus(), [])
  return (
    <Dialog title={title} onClose={onClose}>
      {effect && <div className={cn('mt-3 border-l-2 py-0.5 pl-3 text-[13.5px]', danger ? 'border-red text-red' : 'border-line text-ink')}>{effect}</div>}
      {children}
      <form className="mt-4" onSubmit={(e) => { e.preventDefault(); if (reason.trim() && ready && onConfirm(reason.trim())) onClose() }}>
        <label className="block text-[13px] font-medium">
          {label}
          <textarea ref={box} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className="mt-1.5 block w-full resize-none rounded-md border border-line bg-surface px-3 py-2 text-[14px] outline-none focus:border-ink/40" />
        </label>
        <div className="mt-4 flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Hủy</Button>
          <Button type="submit" variant={danger ? 'danger' : 'primary'} disabled={!reason.trim() || !ready}>{confirm}</Button>
        </div>
      </form>
    </Dialog>
  )
}

export const PageHead = ({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) => (
  <div className="flex flex-wrap items-end gap-3 pb-5">
    <div className="min-w-0">
      <h1 className="text-[24px] font-semibold tracking-[-0.015em]">{title}</h1>
      {sub && <p className="mt-0.5 max-w-3xl text-[13.5px] text-muted">{sub}</p>}
    </div>
    {right && <div className="ml-auto flex items-center gap-2">{right}</div>}
  </div>
)

export const Section = ({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) => (
  <section className="mt-8">
    <div className="mb-2 flex items-center gap-2">
      <h2 className="text-[15px] font-semibold">{title}</h2>
      {right && <div className="ml-auto">{right}</div>}
    </div>
    {children}
  </section>
)
