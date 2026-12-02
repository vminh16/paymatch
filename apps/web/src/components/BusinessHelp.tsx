import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, motion } from 'motion/react'
import { botPurpose, conceptHelp, TOUR_STEPS, type TourTarget } from '../labels'
import { displayText } from '../lib/display-text'
import { Button } from './ui/button'

export function BusinessHelp({ concept, description }: { concept: string; description?: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return <span className="relative inline-block align-middle" onKeyDown={e => { if (e.key === 'Escape') setOpen(false) }}>
    <button type="button" aria-label="Để làm gì?" aria-expanded={open} aria-controls={id} onClick={() => setOpen(v => !v)} className="mx-1 inline-grid size-6 place-items-center rounded-full border border-line text-xs text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-ink">?</button>
    {open && <span id={id} role="note" className="absolute right-0 top-full z-40 mt-1 block w-64 max-w-[80vw] rounded-xl border border-line bg-surface p-3 text-left text-xs font-normal text-ink shadow-lg">{description ? displayText(concept === 'bot' ? botPurpose(description) : description) : conceptHelp(concept)}</span>}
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
