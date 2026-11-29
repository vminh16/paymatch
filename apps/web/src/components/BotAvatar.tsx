import { useEffect, useRef, type ReactNode } from 'react'
import type { BotId } from '../api/types'
import { BOTS } from '../bots'
import { cn } from '../lib/cn'
import { gazeOffset, subscribePointer } from '../lib/pointer'

// Eyes and pupils stay ink; the shell takes each bot's own colour.
const HEAD = '#1f2433'
const W = '#ffffff'

type Face = {
  body: (accent: string, head: string) => ReactNode
  // Drawn inside the moving group: these follow the cursor and blink.
  eyes: (accent: string) => ReactNode
  range: [number, number]
}

// Flat heads: coloured shell, white face, ink eyes, a contrasting accent (antenna tip, ears, signal).
const FACES: Record<BotId, Face> = {
  // Kế toán trưởng: boxy head, two antennae, ears.
  'chief-accountant': {
    body: (a, h) => (
      <>
        <path d="M17 12 14 5M31 12l3-7" stroke={h} strokeWidth="2.4" strokeLinecap="round" />
        <circle cx="14" cy="4.5" r="2.6" fill={a} />
        <circle cx="34" cy="4.5" r="2.6" fill={a} />
        <rect x="3.5" y="20" width="5" height="11" rx="2" fill={a} />
        <rect x="39.5" y="20" width="5" height="11" rx="2" fill={a} />
        <rect x="7.5" y="11" width="33" height="29" rx="7" fill={h} />
        <circle cx="18" cy="23" r="5" fill={W} />
        <circle cx="30" cy="23" r="5" fill={W} />
        <rect x="19" y="32" width="10" height="2.6" rx="1.3" fill={W} />
      </>
    ),
    eyes: () => (
      <>
        <circle cx="18" cy="23" r="2.4" fill={HEAD} />
        <circle cx="30" cy="23" r="2.4" fill={HEAD} />
      </>
    ),
    range: [2.2, 2],
  },
  // Thu mua: wide oval shell with a white face band.
  procurement: {
    body: (a, h) => (
      <>
        <circle cx="38" cy="10" r="3" fill={a} />
        <ellipse cx="24" cy="27" rx="21" ry="14" fill={h} />
        <ellipse cx="24" cy="25.5" rx="15.5" ry="8.5" fill={W} />
      </>
    ),
    eyes: () => (
      <>
        <circle cx="18.5" cy="25.5" r="3.2" fill={HEAD} />
        <circle cx="29.5" cy="25.5" r="3.2" fill={HEAD} />
      </>
    ),
    range: [3, 1.6],
  },
  // Công nợ: speech-bubble head with a signal antenna.
  'accounts-payable': {
    body: (a, h) => (
      <>
        <path d="M18 7.5q6-5 12 0M14.5 4q9.5-7.5 19 0" stroke={a} strokeWidth="2.2" strokeLinecap="round" fill="none" />
        <path d="M24 11v5" stroke={h} strokeWidth="2.4" />
        <circle cx="24" cy="11" r="2.3" fill={h} />
        <path d="M8 27a11 11 0 0 1 11-11h10a11 11 0 0 1 11 11v14H19A11 11 0 0 1 8 30z" fill={h} />
        <rect x="13" y="21.5" width="22" height="12" rx="6" fill={W} />
      </>
    ),
    eyes: () => (
      <>
        <circle cx="19.5" cy="27.5" r="2.6" fill={HEAD} />
        <circle cx="28.5" cy="27.5" r="2.6" fill={HEAD} />
      </>
    ),
    range: [2.6, 1.4],
  },
  // Chống gian lận: round helmet with a narrow visor.
  'fraud-control': {
    body: (a, h) => (
      <>
        <path d="M24 6v7" stroke={h} strokeWidth="2.4" />
        <circle cx="24" cy="5" r="3" fill={a} />
        <circle cx="24" cy="28" r="16" fill={h} />
        <rect x="10" y="23.5" width="28" height="9" rx="4.5" fill={W} />
      </>
    ),
    eyes: () => (
      <>
        <rect x="14" y="26" width="6" height="4" rx="2" fill={HEAD} />
        <rect x="28" y="26" width="6" height="4" rx="2" fill={HEAD} />
      </>
    ),
    range: [3.2, 0.6],
  },
  // Thuế: round head, side ears with thin antennae, big round face.
  tax: {
    body: (a, h) => (
      <>
        <path d="M8.5 22 7.5 8M39.5 22l1-14" stroke={h} strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="7.5" cy="7" r="2.4" fill={a} />
        <circle cx="40.5" cy="7" r="2.4" fill={a} />
        <rect x="4.5" y="22" width="6" height="11" rx="3" fill={h} />
        <rect x="37.5" y="22" width="6" height="11" rx="3" fill={h} />
        <circle cx="24" cy="27.5" r="15" fill={h} />
        <circle cx="24" cy="27.5" r="10.5" fill={W} />
      </>
    ),
    eyes: () => (
      <>
        <circle cx="20" cy="27.5" r="2.8" fill={HEAD} />
        <circle cx="28" cy="27.5" r="2.8" fill={HEAD} />
      </>
    ),
    range: [2, 2],
  },
  // Vận hành chi nhánh: TV head watching the meters.
  'branch-operations': {
    body: (a, h) => (
      <>
        <path d="M24 8v7" stroke={h} strokeWidth="2.4" />
        <circle cx="24" cy="7" r="3" fill={a} />
        <rect x="6" y="15" width="36" height="26" rx="9" fill={h} />
        <rect x="11" y="20" width="26" height="16" rx="6" fill={W} />
        <rect x="16" y="41" width="16" height="3" rx="1.5" fill={a} />
      </>
    ),
    eyes: () => (
      <>
        <circle cx="18.5" cy="28" r="3.2" fill={HEAD} />
        <circle cx="29.5" cy="28" r="3.2" fill={HEAD} />
      </>
    ),
    range: [2.8, 2],
  },
  // Thủ quỹ: compact head with square eyes and a collar, coin-gold antenna.
  treasury: {
    body: (a, h) => (
      <>
        <path d="M24 7v6" stroke={h} strokeWidth="2.4" />
        <circle cx="24" cy="6" r="3.2" fill={a} />
        <rect x="9.5" y="12" width="29" height="25" rx="10" fill={h} />
        <rect x="14" y="17" width="20" height="15" rx="6" fill={W} />
        <path d="M13 41.5q11-7 22 0" stroke={h} strokeWidth="3.2" strokeLinecap="round" fill="none" />
      </>
    ),
    eyes: () => (
      <>
        <rect x="17.5" y="21.5" width="4" height="6" rx="1.6" fill={HEAD} />
        <rect x="26.5" y="21.5" width="4" height="6" rx="1.6" fill={HEAD} />
      </>
    ),
    range: [2.2, 1.6],
  },
}

const BLINK_MS = 130
const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
const randomBetween = (min: number, max: number) => min + Math.random() * (max - min)

type Props = { id: string; size?: number; className?: string; mood?: 'idle' | 'thinking'; animated?: boolean }

export function BotAvatar({ id, size = 40, className, mood = 'idle', animated = size >= 24 }: Props) {
  const known = Object.hasOwn(BOTS, id)
  const avatarId = known ? id as BotId : 'chief-accountant'
  const face = FACES[avatarId]
  const { color, accent, name } = BOTS[avatarId]
  const svgRef = useRef<SVGSVGElement>(null)
  const gazeRef = useRef<SVGGElement>(null)
  const lidRef = useRef<SVGGElement>(null)

  const look = (x: number, y: number) => {
    if (gazeRef.current) gazeRef.current.style.transform = `translate(${x}px, ${y}px)`
  }

  // Follow the cursor while idle; scan around while thinking.
  useEffect(() => {
    if (!animated || reducedMotion()) return
    if (mood === 'thinking') {
      const [rx, ry] = face.range
      const spots: [number, number][] = [[-rx, -ry], [rx, -ry], [0, -ry], [-rx * 0.6, 0]]
      let i = 0
      const timer = window.setInterval(() => look(...spots[i++ % spots.length]), 520)
      return () => window.clearInterval(timer)
    }
    return subscribePointer((px, py) => {
      const box = svgRef.current?.getBoundingClientRect()
      if (!box || box.width === 0) return
      look(...gazeOffset(box.left + box.width / 2, box.top + box.height / 2, px, py, face.range))
    })
  }, [animated, mood, face])

  // Blink every few seconds, sometimes twice.
  useEffect(() => {
    if (!animated || reducedMotion()) return
    let timer = 0
    const setLid = (closed: boolean) => lidRef.current?.style.setProperty('transform', closed ? 'scaleY(0.12)' : 'scaleY(1)')
    const blink = (times: number) => {
      setLid(true)
      timer = window.setTimeout(() => {
        setLid(false)
        timer = times > 1 ? window.setTimeout(() => blink(times - 1), 160) : window.setTimeout(() => blink(Math.random() < 0.25 ? 2 : 1), randomBetween(2400, 6000))
      }, BLINK_MS)
    }
    timer = window.setTimeout(() => blink(1), randomBetween(800, 4000))
    return () => window.clearTimeout(timer)
  }, [animated])

  return (
    <svg
      ref={svgRef}
      role="img"
      aria-label={known ? name : 'Trợ lý'}
      width={size}
      height={size}
      viewBox="0 0 48 48"
      className={cn('shrink-0 overflow-visible', animated && (mood === 'thinking' ? 'bot-think' : 'bot-idle'), className)}
      style={{ animationDelay: `${-((id.length * 397) % 3000)}ms` }}
    >
      {face.body(accent, color)}
      <g ref={gazeRef} className="transition-transform duration-200 ease-out">
        <g ref={lidRef} className="bot-lid">
          {face.eyes(accent)}
        </g>
      </g>
    </svg>
  )
}
