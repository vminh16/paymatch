import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { Check, FileText } from 'lucide-react'
import { useEffect, useState } from 'react'
import { BOT_IDS } from '../bots'
import { BotAvatar } from '../components/BotAvatar'
import { cn } from '../lib/cn'
import type { Copy } from './copy'
import { C } from './motion'

const TICK_MS = 1100
const HOLD_TICKS = 4
const TONE = {
  red: { dot: 'bg-[#d92d4b]', pill: 'bg-[#fde7ec] text-[#b3203d]' },
  yellow: { dot: 'bg-[#e39b12]', pill: 'bg-[#fff2d6] text-[#8a5600]' },
  green: { dot: 'bg-[#16a06a]', pill: 'bg-[#e2f6ec] text-[#12804f]' },
}

// A scripted replay of one investigation per scenario: invoice in, bots check one by one, code gives the colour.
export function HeroDemo({ copy }: { copy: Copy }) {
  const reduce = useReducedMotion()
  const scenarios = copy.demo.scenarios
  const [at, setAt] = useState({ sc: 0, step: 0 })
  const scenario = scenarios[at.sc]
  const verdictStep = scenario.checks.length + 1
  const step = reduce ? verdictStep : at.step

  useEffect(() => {
    if (reduce) return
    const id = setInterval(() => {
      setAt(({ sc, step: st }) => (st >= scenarios[sc].checks.length + 1 + HOLD_TICKS ? { sc: (sc + 1) % scenarios.length, step: 0 } : { sc, step: st + 1 }))
    }, TICK_MS)
    return () => clearInterval(id)
  }, [reduce, scenarios])

  const active = step >= 1 && step < verdictStep ? scenario.checks[step - 1].bot : step === 0 ? 'chief-accountant' : null

  return (
    <div className="mx-auto w-full max-w-5xl">
      <div role="tablist" aria-label="Demo" className="mb-4 flex flex-wrap justify-center gap-2">
        {scenarios.map((x, i) => (
          <button
            key={x.id}
            role="tab"
            aria-selected={i === at.sc}
            onClick={() => setAt({ sc: i, step: 0 })}
            className={cn('flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-[13px] transition-colors', i === at.sc ? 'border-[#e8c4d8] bg-white font-medium shadow-sm' : 'border-transparent hover:bg-white/70')}
            style={{ color: i === at.sc ? C.ink : C.muted }}
          >
            <span className={cn('size-2 rounded-full', TONE[x.id].dot)} />
            {x.tab}
          </button>
        ))}
      </div>

      <div className="overflow-hidden rounded-[22px] border bg-white text-left shadow-[0_40px_100px_-40px_rgba(165,0,100,0.45)]" style={{ borderColor: C.line, color: C.ink }}>
        <div className="flex h-11 items-center gap-2 border-b px-4" style={{ borderColor: C.line, background: C.soft }}>
          <span className="size-3 rounded-full bg-[#ec3d5c]/60" />
          <span className="size-3 rounded-full bg-[#d82d8b]/50" />
          <span className="size-3 rounded-full bg-[#8b3fd9]/40" />
          <span className="mx-auto text-[13px]" style={{ color: C.muted }}>{copy.demo.window}</span>
        </div>
        <div className="grid min-h-[380px] md:grid-cols-[220px_1fr]">
          <aside className="hidden border-r p-3 md:block" style={{ borderColor: C.line }}>
            <p className="px-2 pb-2 text-xs" style={{ color: C.muted }}>{copy.demo.roster}</p>
            <ul className="space-y-0.5">
              {BOT_IDS.map((id) => (
                <li key={id} className="relative flex items-center gap-2.5 rounded-xl px-2 py-1.5">
                  {active === id && <motion.span layoutId="roster-active" className="absolute inset-0 rounded-xl" style={{ background: C.soft }} transition={{ type: 'spring', stiffness: 400, damping: 32 }} />}
                  <span className="relative"><BotAvatar id={id} size={28} mood={active === id ? 'thinking' : 'idle'} /></span>
                  <span className="relative truncate text-[13px]" style={{ color: active === id ? C.ink : C.muted }}>{copy.team.roles[id][0]}</span>
                </li>
              ))}
            </ul>
          </aside>

          <div className="flex flex-col gap-3 p-4 sm:p-6" aria-live="polite">
            <motion.div key={`in-${at.sc}`} initial={{ opacity: 0, y: 10, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ type: 'spring', stiffness: 300, damping: 24 }} className="flex items-start gap-3 self-start rounded-2xl px-4 py-3" style={{ background: C.soft }}>
              <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-white" style={{ color: C.momo }}><FileText size={17} aria-hidden /></span>
              <span className="min-w-0">
                <span className="block text-sm font-medium">{scenario.vendor} · <span className="tabular-nums">{scenario.amount}</span></span>
                <span className="block text-[13px]" style={{ color: C.muted }}>{scenario.arrived}</span>
              </span>
            </motion.div>

            <ul className="space-y-2">
              <AnimatePresence initial={false}>
                {scenario.checks.slice(0, Math.min(step, scenario.checks.length)).map((c, i) => {
                  const running = i === step - 1 && step < verdictStep
                  return (
                    <motion.li key={`${at.sc}-${i}`} initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} transition={{ type: 'spring', stiffness: 320, damping: 26 }} className="flex items-center gap-3">
                      <BotAvatar id={c.bot} size={30} mood={running ? 'thinking' : 'idle'} />
                      {running ? (
                        <span className="flex items-center gap-1.5 text-[13px]" style={{ color: C.muted }}>
                          {copy.demo.thinking}
                          {[0, 1, 2].map((d) => (
                            <motion.span key={d} className="size-1.5 rounded-full" style={{ background: C.pink }} animate={{ opacity: [0.2, 1, 0.2], y: [0, -2, 0] }} transition={{ duration: 0.9, repeat: Infinity, delay: d * 0.15 }} />
                          ))}
                        </span>
                      ) : (
                        <span className="flex min-w-0 items-center gap-2 text-sm">
                          <span className={cn('size-2 shrink-0 rounded-full', TONE[c.tone].dot)} />
                          <span className="truncate">{c.text}</span>
                        </span>
                      )}
                    </motion.li>
                  )
                })}
              </AnimatePresence>
            </ul>

            <AnimatePresence>
              {step >= verdictStep && (
                <motion.div key={`v-${at.sc}`} initial={{ opacity: 0, y: 14, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ type: 'spring', stiffness: 260, damping: 20 }} className="mt-auto rounded-2xl border p-4" style={{ borderColor: C.line }}>
                  <div className="flex items-center gap-3">
                    <BotAvatar id="chief-accountant" size={30} />
                    <span className={cn('rounded-full px-2.5 py-0.5 text-[13px] font-semibold', TONE[scenario.id].pill)}>{scenario.verdict}</span>
                    {scenario.id === 'green' && <Check size={16} className="text-[#12804f]" aria-hidden />}
                  </div>
                  <p className="mt-2 text-sm" style={{ color: C.muted }}>{scenario.outcome}</p>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  )
}
