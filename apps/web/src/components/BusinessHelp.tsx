import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, motion } from 'motion/react'
import { botPurpose, conceptHelp, TOUR_STEPS, type TourTarget } from '../labels'
import { displayText } from '../lib/display-text'
import { Button } from './ui/button'

const NOTE_WIDTH = 256
const GAP = 8

// The note renders in a portal at a fixed position so a scrolling or clipped parent (sidebar, pane, table) never cuts it.
export function BusinessHelp({ concept, description }: { concept: string; description?: string }) {
  const [place, setPlace] = useState<{ top?: number; bottom?: number; left: number } | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const id = useId()
  const open = place !== null
  useEffect(() => {
    if (!open) return
    const close = () => setPlace(null)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    return () => { window.removeEventListener('resize', close); window.removeEventListener('scroll', close, true) }
  }, [open])
  const toggle = () => {
    if (open || !button.current) return setPlace(null)
    const r = button.current.getBoundingClientRect()
    const width = Math.min(NOTE_WIDTH, window.innerWidth - 2 * GAP)
    const left = Math.min(Math.max(GAP, r.left), window.innerWidth - width - GAP)
    // Open upward when the lower half of the screen has no room.
    setPlace(r.bottom > window.innerHeight * 0.6 ? { bottom: window.innerHeight - r.top + 4, left } : { top: r.bottom + 4, left })
  }
  return <span className="inline-block align-middle" onKeyDown={e => { if (e.key === 'Escape') { setPlace(null); button.current?.focus() } }}>
    <button ref={button} type="button" aria-label="Để làm gì?" aria-expanded={open} aria-controls={id} onClick={toggle} className="mx-1 inline-grid size-6 place-items-center rounded-full border border-line text-xs text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-ink">?</button>
    {place && createPortal(<span id={id} role="note" style={{ ...place, width: Math.min(NOTE_WIDTH, window.innerWidth - 2 * GAP) }} className="fixed z-50 block max-h-[60vh] overflow-y-auto rounded-xl border border-line bg-surface p-3 text-left text-xs font-normal leading-relaxed text-ink shadow-lg">{description ? displayText(concept === 'bot' ? botPurpose(description) : description) : conceptHelp(concept)}</span>, document.body)}
  </span>
}

export function BusinessTour({ userId, onStep, showPaymentRules = true, container }: { showPaymentRules?: boolean; userId: string; onStep: (target: TourTarget) => void; container?: HTMLElement | null }) {
  const steps = useMemo(() => showPaymentRules ? TOUR_STEPS : TOUR_STEPS.filter(s => s.target !== 'gate'), [showPaymentRules])
  const storageKey = `paymatch.tour.${userId}`
  const [step, setStep] = useState<number | null>(() => {
    try { return localStorage.getItem(storageKey) === 'dismissed' ? null : 0 } catch { return 0 }
  })
  const onStepRef = useRef(onStep)
  useEffect(() => { onStepRef.current = onStep }, [onStep])
  const id = useId()
  useEffect(() => {
    if (step === null) return
    const current = steps[step]
    if (step > 0) onStepRef.current(current.target)
    const target = document.querySelector<HTMLElement>(`[data-tour="${current.anchor}"]`)
    const previous = target?.getAttribute('aria-describedby')
    target?.setAttribute('aria-describedby', [previous, id].filter(Boolean).join(' '))
    target?.classList.add('ring-2', 'ring-accent')
    return () => {
      target?.classList.remove('ring-2', 'ring-accent')
      if (previous) target?.setAttribute('aria-describedby', previous)
      else target?.removeAttribute('aria-describedby')
    }
  }, [step, id, steps])
  const dismiss = () => {
    setStep(null)
    try { localStorage.setItem(storageKey, 'dismissed') } catch { /* The guide can close even when storage is unavailable. */ }
  }
  const guide = <AnimatePresence>{step !== null && <motion.section key="tour" role="region" aria-label="Hướng dẫn sử dụng" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} className="mx-2 mt-2 max-h-[35dvh] overflow-y-auto rounded-2xl border border-line bg-surface px-4 py-3 text-sm text-ink">
      <p className="text-xs text-muted">Hướng dẫn · {step + 1}/{steps.length}</p>
      <h2 className="mt-1 font-semibold">{steps[step].title}</h2>
      <p id={id} aria-live="polite" className="mt-2 leading-relaxed">{steps[step].text}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={() => onStepRef.current(steps[step].target)}>Mở vị trí này</Button>
        <Button size="sm" onClick={dismiss}>Để sau</Button>
        {step > 0 && <Button size="sm" onClick={() => setStep(step - 1)}>Quay lại</Button>}
        <Button size="sm" variant="primary" onClick={() => step === steps.length - 1 ? dismiss() : setStep(step + 1)}>{step === steps.length - 1 ? 'Đã hiểu' : 'Tiếp theo'}</Button>
      </div>
    </motion.section>}</AnimatePresence>
  return <>
    <Button size="icon" aria-label="Trợ giúp sử dụng PayMatch" title="Trợ giúp" onClick={() => setStep(0)}>?</Button>
    {container ? createPortal(guide, container) : container === undefined && guide}
  </>
}
