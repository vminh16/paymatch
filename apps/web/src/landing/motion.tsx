import { motion, useReducedMotion, useScroll, useTransform, type MotionValue, type TargetAndTransition } from 'motion/react'
import { createContext, Fragment, useContext, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import type { LucideIcon } from 'lucide-react'

// MoMo-leaning palette: red-pink, magenta, violet on a near-white pink ground.
export const C = {
  ground: '#fff7fb',
  soft: '#fdeef6',
  ink: '#2a0f24',
  muted: '#7a5d71',
  line: '#f1dbe8',
  momo: '#a50064',
  pink: '#d82d8b',
  red: '#ec3d5c',
  violet: '#8b3fd9',
}
export const GRADIENT = `linear-gradient(100deg, ${C.red} 0%, ${C.pink} 45%, ${C.violet} 100%)`
const EASE = [0.2, 0.7, 0.2, 1] as const

// The landing page scrolls inside its own container, so scroll-linked effects need that element.
export const ScrollRoot = createContext<RefObject<HTMLDivElement | null> | null>(null)

// Words rise and sharpen one after another (faded tint first, then solid).
export function Words({ text, delay = 0, className, inView = true }: { text: string; delay?: number; className?: string; inView?: boolean }) {
  const reduce = useReducedMotion()
  const words = text.split(' ')
  const to = { opacity: [0, 0.35, 1], y: 0, filter: 'blur(0px)' }
  return (
    <span className={className}>
      {words.map((w, i) => (
        <Fragment key={`${w}-${i}`}>
          {i > 0 && ' '}
          <motion.span
            className="inline-block"
            initial={reduce ? false : { opacity: 0, y: '0.4em', filter: 'blur(10px)' }}
            {...(inView ? { whileInView: to, viewport: { once: true } } : { animate: to })}
            transition={{ duration: 0.7, delay: delay + i * 0.08, ease: EASE }}
          >
            {w}
          </motion.span>
        </Fragment>
      ))}
    </span>
  )
}

// Each word lights up as the reader scrolls past the sentence.
export function ScrollFill({ text, className }: { text: string; className?: string }) {
  const root = useContext(ScrollRoot)
  const ref = useRef<HTMLParagraphElement>(null)
  const { scrollYProgress } = useScroll({ target: ref, container: root ?? undefined, offset: ['start 0.85', 'end 0.4'] })
  const words = text.split(' ')
  return (
    <p ref={ref} className={className}>
      {words.map((w, i) => (
        <Fragment key={`${w}-${i}`}>
          {i > 0 && ' '}
          <FillWord progress={scrollYProgress} range={[i / words.length, (i + 1) / words.length]}>{w}</FillWord>
        </Fragment>
      ))}
    </p>
  )
}

function FillWord({ progress, range, children }: { progress: MotionValue<number>; range: [number, number]; children: ReactNode }) {
  const opacity = useTransform(progress, range, [0.14, 1])
  return <motion.span style={{ opacity }}>{children}</motion.span>
}

// Words fly in from scattered spots and lock into the sentence.
const SCATTER = [
  { x: -140, y: -60, rotate: -14 }, { x: 120, y: -90, rotate: 10 }, { x: -60, y: 80, rotate: 8 },
  { x: 160, y: 50, rotate: -10 }, { x: -170, y: 30, rotate: 12 }, { x: 70, y: -70, rotate: -6 },
]
export function Assemble({ lines, className }: { lines: string[]; className?: string }) {
  const reduce = useReducedMotion()
  const offsets = lines.map((_, li) => lines.slice(0, li).reduce((k, l) => k + l.split(' ').length, 0))
  return (
    <span className={className}>
      {lines.map((line, li) => (
        <span key={li} className="block">
          {line.split(' ').map((w, wi) => {
            const n = offsets[li] + wi + 1
            const from = SCATTER[(n - 1) % SCATTER.length]
            return (
              <Fragment key={wi}>
              {wi > 0 && ' '}
              <motion.span
                className="inline-block"
                initial={reduce ? false : { ...from, opacity: 0 }}
                whileInView={{ x: 0, y: 0, rotate: 0, opacity: 1 }}
                viewport={{ once: true, margin: '-80px' }}
                transition={{ type: 'spring', stiffness: 120, damping: 16, delay: n * 0.06 }}
              >
                {w}
              </motion.span>
              </Fragment>
            )
          })}
        </span>
      ))}
    </span>
  )
}

// Giant brand word whose letters rise out of a clipped baseline.
// The row is watched, not each letter: a letter parked below the clip never counts as in view.
const RISE = { hidden: { y: '120%' }, shown: { y: '0%' } }
export function Wordmark({ text }: { text: string }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      aria-hidden
      className="flex justify-between overflow-hidden pb-[0.2em] leading-[0.9] font-extrabold tracking-[-0.05em] select-none"
      style={{ fontSize: 'min(19vw, 250px)' }}
      initial={reduce ? false : 'hidden'}
      whileInView="shown"
      viewport={{ once: true, amount: 0.3 }}
      transition={{ staggerChildren: 0.05 }}
    >
      {text.split('').map((ch, i) => (
        <motion.span
          key={i}
          variants={RISE}
          className="inline-block bg-clip-text text-transparent"
          style={{ backgroundImage: GRADIENT, backgroundSize: `${text.length * 100}% 100%`, backgroundPosition: `${(i / (text.length - 1)) * 100}% 0` }}
          transition={{ duration: 0.8, ease: EASE }}
        >
          {ch}
        </motion.span>
      ))}
    </motion.div>
  )
}

// A soft 3D tile: halo pops, the icon block drops in with a bounce, coins follow.
export function Tile({ icon: Icon, hue, delay = 0 }: { icon: LucideIcon; hue: string; delay?: number }) {
  const reduce = useReducedMotion()
  const appear = (from: TargetAndTransition, d: number) => ({
    initial: reduce ? false : from,
    whileInView: { opacity: 1, scale: 1, y: 0, rotate: 'rotate' in from ? -10 : 0 },
    viewport: { once: true, margin: '-60px' },
    transition: { type: 'spring' as const, stiffness: 260, damping: 14, delay: delay + d },
  })
  return (
    <div className="relative mx-auto grid size-36 place-items-center">
      <motion.span aria-hidden className="absolute inset-0 rounded-full" style={{ background: hue, opacity: 0.16 }} {...appear({ scale: 0 }, 0)} />
      <motion.span
        aria-hidden
        className="relative grid size-20 place-items-center rounded-[22px] text-white shadow-[0_18px_30px_-12px_rgba(120,0,70,0.45),inset_0_2px_0_rgba(255,255,255,0.4)]"
        style={{ background: hue }}
        whileHover={{ rotate: 0, scale: 1.06 }}
        {...appear({ opacity: 0, y: -70, rotate: -40 }, 0.18)}
      >
        <Icon size={34} strokeWidth={2} />
      </motion.span>
      <motion.span aria-hidden className="absolute top-4 right-5 size-5 rounded-full bg-[#ffc53d] shadow-[inset_0_-2px_0_rgba(0,0,0,0.15)]" {...appear({ scale: 0 }, 0.42)} />
      <motion.span aria-hidden className="absolute bottom-6 left-4 size-3.5 rounded-full bg-[#ffc53d] shadow-[inset_0_-2px_0_rgba(0,0,0,0.15)]" {...appear({ scale: 0 }, 0.5)} />
    </div>
  )
}

// Opening: a dot appears, grows into the brand mark, the name unfolds; then the mark flies to the header (shared layoutId).
const INTRO_KEY = 'paymatch.intro-seen'
export const INTRO_MS = 1700

export function useIntro(): boolean {
  const reduce = useReducedMotion()
  const [on, setOn] = useState(() => !reduce && !sessionStorage.getItem(INTRO_KEY))
  useEffect(() => {
    if (!on) return
    sessionStorage.setItem(INTRO_KEY, '1')
    const id = setTimeout(() => setOn(false), INTRO_MS)
    return () => clearTimeout(id)
  }, [on])
  return on
}

export function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <motion.span layoutId="brand-mark" aria-hidden className="grid shrink-0 place-items-center rounded-[30%] font-bold text-white" style={{ width: size, height: size, fontSize: size * 0.38, background: GRADIENT }}>
      PM
    </motion.span>
  )
}

export function Intro() {
  return (
    <motion.div className="fixed inset-0 z-[60] grid place-items-center" style={{ background: C.ground }} exit={{ opacity: 0 }} transition={{ duration: 0.4, delay: 0.2 }}>
      <div className="flex items-center gap-3">
        <motion.span initial={{ scale: 0 }} animate={{ scale: [0, 1.25, 1] }} transition={{ duration: 0.6, ease: EASE }}>
          <BrandMark size={56} />
        </motion.span>
        <span className="flex overflow-hidden text-[40px] font-extrabold tracking-[-0.04em]" style={{ color: C.ink }}>
          {'PayMatch'.split('').map((ch, i) => (
            <motion.span key={i} className="inline-block" initial={{ y: '110%', opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ delay: 0.5 + i * 0.05, duration: 0.5, ease: EASE }}>
              {ch}
            </motion.span>
          ))}
        </span>
      </div>
    </motion.div>
  )
}
