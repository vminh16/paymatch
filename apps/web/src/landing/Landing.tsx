import { AnimatePresence, LayoutGroup, motion, useReducedMotion, useScroll, useTransform } from 'motion/react'
import { ArrowRight, Building2, Check, FileSearch, ShieldCheck, ShieldHalf, Store, Workflow } from 'lucide-react'
import { useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { BOT_IDS } from '../bots'
import { BotAvatar } from '../components/BotAvatar'
import { cn } from '../lib/cn'
import { setLang, useLang, type Lang } from '../lib/i18n'
import { COPY, type Copy } from './copy'
import { HeroDemo } from './HeroDemo'
import { BotRow, CONSOLE_URL, type SignInKind } from './SignIn'
import { Assemble, BrandMark, C, GRADIENT, Intro, INTRO_MS, ScrollFill, ScrollRoot, Tile, useIntro, Wordmark, Words } from './motion'

export function Landing({ onSignIn }: { onSignIn: (kind: SignInKind) => void }) {
  const onMerchant = () => onSignIn('store')
  const lang = useLang()
  const t = COPY[lang]
  const intro = useIntro()
  // Hero text waits for the opening to finish, but only on the visit that played it.
  const [start] = useState(() => (intro ? INTRO_MS / 1000 : 0))
  // Stacked Vietnamese diacritics need more room between uppercase lines.
  const display = cn('tracking-[-0.03em] uppercase', lang === 'vi' ? 'leading-[1.15]' : 'leading-[0.95]')
  const [scrolled, setScrolled] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  useEffect(() => {
    document.documentElement.lang = lang
  }, [lang])

  return (
    <LayoutGroup>
      <ScrollRoot.Provider value={scroller}>
        <div ref={scroller} onScroll={(e) => setScrolled(e.currentTarget.scrollTop > 24)} className="h-full overflow-x-hidden overflow-y-auto [color-scheme:light]" style={{ background: C.ground, color: C.ink }}>
          <AnimatePresence>{intro && <Intro key="intro" />}</AnimatePresence>

          {/* Header: full width at the top, a floating white pill once the page scrolls. */}
          <header className="sticky top-0 z-30 px-3">
            <div className={cn('mx-auto flex items-center gap-6 transition-all duration-500 ease-out', scrolled ? 'mt-3 h-14 max-w-4xl rounded-full bg-white/90 px-3 pl-4 shadow-[0_12px_40px_-16px_rgba(165,0,100,0.35)] backdrop-blur-md' : 'h-16 max-w-6xl px-2')}>
              <a href="#top" className="flex items-center gap-2.5 font-semibold tracking-tight">
                {intro ? <span className="size-8" /> : <BrandMark />}
                PayMatch
              </a>
              <nav aria-label="Landing" className="hidden gap-6 text-sm md:flex" style={{ color: C.muted }}>
                <a href="#team" className="hover:text-[#2a0f24]">{t.nav.team}</a>
                <a href="#how" className="hover:text-[#2a0f24]">{t.nav.how}</a>
                <a href="#safety" className="hover:text-[#2a0f24]">{t.nav.safety}</a>
              </nav>
              <div className="ml-auto flex items-center gap-2">
                <LangSwitch lang={lang} label={t.langLabel} tone="brand" />
                <button onClick={onMerchant} className="h-9 rounded-full px-4 text-sm font-medium text-white hover:opacity-90" style={{ background: C.momo }}>{t.nav.signIn}</button>
              </div>
            </div>
          </header>

          <main id="top">
            <Hero t={t} display={display} start={start} onMerchant={onMerchant} onConsole={() => onSignIn('console')} />

            {/* Team: characters drop in on a spring; eyes follow the pointer. */}
            <section id="team" className="px-5 py-20">
              <div className="mx-auto max-w-6xl">
                <h2 className="max-w-xl text-4xl font-semibold tracking-tight sm:text-5xl"><Words text={t.team.title} /></h2>
                <Reveal><p className="mt-4 max-w-xl text-[17px]" style={{ color: C.muted }}>{t.team.sub}</p></Reveal>
                <ul className="mt-12 grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-4 lg:grid-cols-7">
                  {BOT_IDS.map((id, i) => (
                    <motion.li key={id} initial={{ opacity: 0, y: -60, rotate: i % 2 ? 12 : -12 }} whileInView={{ opacity: 1, y: 0, rotate: 0 }} viewport={{ once: true, margin: '-60px' }} transition={{ delay: i * 0.07, type: 'spring', stiffness: 260, damping: 13 }} className="flex flex-col items-center text-center">
                      <motion.span whileHover={{ y: -10, rotate: -6, scale: 1.08 }} transition={{ type: 'spring', stiffness: 300, damping: 10 }}>
                        <BotAvatar id={id} size={76} />
                      </motion.span>
                      <span className="mt-3 text-sm font-medium">{t.team.roles[id][0]}</span>
                      <span className="mt-0.5 text-[13px]" style={{ color: C.muted }}>{t.team.roles[id][1]}</span>
                    </motion.li>
                  ))}
                </ul>
              </div>
            </section>

            {/* Statement: lights up word by word with the scroll. */}
            <section className="px-5 py-16">
              <ScrollFill text={t.statement} className="mx-auto max-w-5xl text-[34px] leading-[1.15] font-semibold tracking-[-0.02em] sm:text-[56px]" />
            </section>

            {/* Three promises: halo pops, block drops, coins follow, column by column. */}
            <section id="how" className="px-3 sm:px-5">
              <div className="mx-auto max-w-6xl rounded-[28px] px-6 py-16 sm:px-12" style={{ background: C.soft }}>
                <div className="grid gap-12 md:grid-cols-3">
                  {t.trio.map((f, i) => (
                    <div key={f.title} className="text-center">
                      <Tile icon={[FileSearch, ShieldCheck, Workflow][i]} hue={[C.red, C.pink, C.violet][i]} delay={i * 0.15} />
                      <h3 className="mt-6 text-[22px] leading-tight font-extrabold tracking-[-0.02em] uppercase"><Words text={f.title} delay={0.3 + i * 0.15} /></h3>
                      <Reveal delay={0.5 + i * 0.15}><p className="mx-auto mt-2 max-w-xs text-[15px]" style={{ color: C.muted }}>{f.body}</p></Reveal>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            {/* Bento: cards slide in from alternating sides, each with a live piece of the product. */}
            <section id="safety" className="px-5 py-24">
              <div className="mx-auto max-w-6xl">
                <div className="text-center">
                  <h2 className="mx-auto max-w-2xl text-4xl font-semibold tracking-tight sm:text-5xl"><Words text={t.bento.title} /></h2>
                  <Reveal><p className="mx-auto mt-4 max-w-xl text-[17px]" style={{ color: C.muted }}>{t.bento.sub}</p></Reveal>
                </div>
                <div className="mt-12 grid gap-4 md:grid-cols-2">
                  <Card from="left" title={t.bento.cards[0].title} body={t.bento.cards[0].body}><DocMini t={t} /></Card>
                  <Card from="right" title={t.bento.cards[1].title} body={t.bento.cards[1].body}><OtpMini t={t} /></Card>
                  <Card from="left" title={t.bento.cards[2].title} body={t.bento.cards[2].body}><GateMini t={t} /></Card>
                  <Card from="right" title={t.bento.cards[3].title} body={t.bento.cards[3].body}><AlertMini t={t} /></Card>
                </div>
              </div>
            </section>

            {/* Brand band: red to pink to violet; words fly in and lock into place. */}
            <section className="px-3 pb-10 sm:px-5">
              <div className="relative mx-auto max-w-6xl overflow-hidden rounded-[28px] px-6 py-16 text-white sm:px-12" style={{ background: GRADIENT }}>
                <motion.div aria-hidden className="absolute -right-24 -bottom-24 size-[380px] rounded-full bg-white/12" animate={{ scale: [1, 1.08, 1] }} transition={{ duration: 6, repeat: Infinity, ease: 'easeInOut' }} />
                <motion.div aria-hidden className="absolute right-28 -top-16 size-40 rounded-full bg-white/12" animate={{ y: [0, 14, 0] }} transition={{ duration: 5, repeat: Infinity, ease: 'easeInOut' }} />
                <div className="relative">
                  <h2 className={cn('text-[40px] font-extrabold sm:text-[64px]', display)}><Assemble lines={t.band.title} /></h2>
                  <Reveal delay={0.4}><p className="mt-4 max-w-lg text-[17px] text-white/85">{t.band.sub}</p></Reveal>
                  <Reveal delay={0.55}>
                    <button onClick={onMerchant} className="mt-8 flex h-12 items-center gap-2 rounded-full bg-white px-6 text-[15px] font-medium hover:bg-white/90" style={{ color: C.momo }}>
                      {t.band.cta} <ArrowRight size={17} aria-hidden />
                    </button>
                  </Reveal>
                </div>
                <BotRow className="pointer-events-none absolute right-12 bottom-12 hidden lg:flex" />
              </div>
            </section>
          </main>

          <footer className="px-5 pt-6">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 text-[13px]" style={{ color: C.muted }}>
              <span>© 2026 PayMatch</span>
              <span>{t.footer}</span>
              <span className="ml-auto"><LangSwitch lang={lang} label={t.langLabel} tone="brand" /></span>
            </div>
            <div className="mx-auto mt-8 max-w-6xl pb-6"><Wordmark text="PayMatch" /></div>
          </footer>

        </div>
      </ScrollRoot.Provider>
    </LayoutGroup>
  )
}

function Hero({ t, display, start, onMerchant, onConsole }: { t: Copy; display: string; start: number; onMerchant: () => void; onConsole: () => void }) {
  const reduce = useReducedMotion()
  const root = useContext(ScrollRoot)
  const demo = useRef<HTMLDivElement>(null)
  // The product window starts tilted back and stands up as it scrolls into view.
  const { scrollYProgress } = useScroll({ target: demo, container: root ?? undefined, offset: ['start end', 'start 0.25'] })
  const rotateX = useTransform(scrollYProgress, [0, 1], [reduce ? 0 : 22, 0])
  const scale = useTransform(scrollYProgress, [0, 1], [reduce ? 1 : 0.9, 1])
  const appear = (d: number) => ({ initial: reduce ? false : { opacity: 0, y: 16 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.6, delay: start + d, ease: [0.2, 0.7, 0.2, 1] as const } })

  return (
    <section className="relative px-5 pt-14 pb-20 text-center sm:pt-20">
      {/* Drifting colour fields behind the headline. */}
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
        {[{ c: C.red, x: '12%', y: '4%', d: 0 }, { c: C.pink, x: '48%', y: '-6%', d: 1.5 }, { c: C.violet, x: '74%', y: '10%', d: 3 }].map((b) => (
          <motion.span key={b.c} className="absolute size-[420px] rounded-full opacity-25 blur-[90px]" style={{ background: b.c, left: b.x, top: b.y }} animate={reduce ? undefined : { x: [0, 40, -20, 0], y: [0, 30, 10, 0] }} transition={{ duration: 14, repeat: Infinity, ease: 'easeInOut', delay: b.d }} />
        ))}
      </div>
      <motion.p {...appear(0)} className="relative mx-auto inline-flex items-center gap-2 rounded-full border bg-white/70 px-3.5 py-1.5 text-[13px] backdrop-blur" style={{ borderColor: C.line, color: C.muted }}>
        <span className="size-1.5 rounded-full" style={{ background: C.pink }} />
        {t.hero.pill}
      </motion.p>
      <h1 className={cn('relative mx-auto mt-6 max-w-4xl text-[44px] font-extrabold sm:text-[76px]', display)}>
        <Words text={t.hero.title[0]} delay={start + 0.1} inView={false} />
        <br />
        <span className="bg-clip-text text-transparent" style={{ backgroundImage: GRADIENT }}>
          <Words text={t.hero.title[1]} delay={start + 0.35} inView={false} />
        </span>
      </h1>
      <motion.p {...appear(0.6)} className="relative mx-auto mt-6 max-w-2xl text-[17px] leading-relaxed" style={{ color: C.muted }}>{t.hero.sub}</motion.p>
      <motion.div {...appear(0.75)} className="relative mt-8 flex flex-wrap justify-center gap-3">
        <motion.button whileHover={{ scale: 1.03 }} whileTap={{ scale: 0.97 }} onClick={onMerchant} className="flex h-12 items-center gap-2 rounded-full px-6 text-[15px] font-medium text-white shadow-[0_12px_30px_-10px_rgba(165,0,100,0.6)]" style={{ background: C.momo }}>
          <Store size={17} aria-hidden /> {t.hero.merchant}
        </motion.button>
        {/* With a console URL configured, staff go straight to the console app; otherwise the sign-in page explains. */}
        <motion.a whileHover={{ scale: 1.03 }} whileTap={{ scale: 0.97 }} href={CONSOLE_URL ?? '#'} onClick={(e) => { if (!CONSOLE_URL) { e.preventDefault(); onConsole() } }} className="flex h-12 items-center gap-2 rounded-full border bg-white px-6 text-[15px] font-medium" style={{ borderColor: C.line }}>
          <ShieldHalf size={17} aria-hidden /> {t.hero.console}
        </motion.a>
      </motion.div>
      <motion.div ref={demo} {...appear(0.9)} className="relative mt-14" style={{ perspective: 1400 }}>
        <motion.div style={{ rotateX, scale, transformOrigin: '50% 0%' }}>
          <HeroDemo copy={t} />
        </motion.div>
      </motion.div>
    </section>
  )
}

export function LangSwitch({ lang, label, tone }: { lang: Lang; label: string; tone: 'brand' | 'light' }) {
  return (
    <fieldset className={cn('inline-flex rounded-full p-0.5 text-[12.5px]', tone === 'brand' ? 'bg-[#f6e3ee]' : 'bg-ground')}>
      <legend className="sr-only">{label}</legend>
      {(['en', 'vi'] as const).map((l) => (
        <label key={l} className={cn('relative cursor-pointer rounded-full px-2.5 py-1 font-medium has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[#d82d8b]/50', lang === l ? (tone === 'brand' ? 'bg-white text-[#2a0f24] shadow-sm' : 'bg-surface text-ink shadow-sm') : tone === 'brand' ? 'text-[#7a5d71]' : 'text-muted')}>
          <input type="radio" name={`lang-${tone}`} value={l} checked={lang === l} onChange={() => setLang(l)} className="sr-only" />
          <span aria-label={l === 'en' ? 'English' : 'Tiếng Việt'}>{l.toUpperCase()}</span>
        </label>
      ))}
    </fieldset>
  )
}

function Reveal({ children, delay = 0, className }: { children: ReactNode; delay?: number; className?: string }) {
  const reduce = useReducedMotion()
  return (
    <motion.div className={className} initial={reduce ? false : { opacity: 0, y: 18 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: '-40px' }} transition={{ duration: 0.55, delay, ease: [0.2, 0.7, 0.2, 1] }}>
      {children}
    </motion.div>
  )
}

function Card({ title, body, from, children }: { title: string; body: string; from: 'left' | 'right'; children: ReactNode }) {
  const reduce = useReducedMotion()
  const dx = from === 'left' ? -90 : 90
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, x: dx, rotate: from === 'left' ? -2 : 2 }}
      whileInView={{ opacity: 1, x: 0, rotate: 0 }}
      viewport={{ once: true, margin: '-80px' }}
      transition={{ type: 'spring', stiffness: 110, damping: 18 }}
      whileHover={{ y: -4 }}
      className="flex flex-col overflow-hidden rounded-[24px] border bg-white p-7 shadow-[0_20px_50px_-30px_rgba(165,0,100,0.35)]"
      style={{ borderColor: C.line }}
    >
      <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
      <p className="mt-2 max-w-md text-[15px]" style={{ color: C.muted }}>{body}</p>
      <div className="mt-6 flex min-h-44 flex-1 items-end">{children}</div>
    </motion.div>
  )
}

// Steps through 0..n-1 forever; holds the last frame when the user prefers less motion.
function useLoop(n: number, ms: number) {
  const reduce = useReducedMotion()
  const [i, setI] = useState(0)
  useEffect(() => {
    if (reduce) return
    const id = setInterval(() => setI((x) => (x + 1) % n), ms)
    return () => clearInterval(id)
  }, [n, ms, reduce])
  return reduce ? n - 1 : i
}

function DocMini({ t }: { t: Copy }) {
  const on = useLoop(2, 1600)
  return (
    <div className="w-full rounded-2xl p-4 text-[12.5px]" style={{ background: C.ground }}>
      <p className="text-center text-[11px] font-semibold tracking-wide" style={{ color: C.muted }}>VAT INVOICE · 1C26THV · 0000007</p>
      <div className="mt-3 space-y-1.5">
        <div className="h-2 w-2/3 rounded bg-[#2a0f24]/8" />
        <div className="h-2 w-1/2 rounded bg-[#2a0f24]/8" />
      </div>
      <motion.div animate={{ scale: on ? 1.02 : 1 }} className={cn('mt-3 rounded-lg px-2 py-1.5 transition-colors duration-500', on ? 'bg-[#fde7ec] ring-2 ring-[#d92d4b]/60' : 'bg-transparent')}>
        <span style={{ color: C.muted }}>{t.bento.doc.seller}: </span>
        <span className="font-medium">{t.bento.doc.bank}</span>
      </motion.div>
      <div className="mt-1.5 rounded-lg bg-[#fff2d6] px-2 py-1.5 italic">{t.bento.doc.note}</div>
    </div>
  )
}

function OtpMini({ t }: { t: Copy }) {
  const typed = useLoop(8, 450)
  const digits = '509797'
  const ready = typed >= digits.length
  return (
    <div className="w-full rounded-2xl p-4" style={{ background: C.ground }}>
      <p className="text-[13px]" style={{ color: C.muted }}>{t.bento.otp.label}</p>
      <div className="mt-2 flex gap-2">
        {digits.split('').map((d, i) => (
          <span key={i} className={cn('grid h-11 w-9 place-items-center rounded-lg border bg-white text-lg font-semibold tabular-nums transition-colors', i < typed ? 'border-[#d82d8b]/50' : 'border-[#f1dbe8]')}>
            <AnimatePresence>{i < typed && <motion.span initial={{ y: 8, opacity: 0 }} animate={{ y: 0, opacity: 1 }}>{d}</motion.span>}</AnimatePresence>
          </span>
        ))}
      </div>
      <motion.div animate={{ scale: ready ? [1, 1.03, 1] : 1 }} className="mt-3 flex h-10 items-center justify-center rounded-xl text-sm font-medium transition-colors" style={{ background: ready ? C.momo : '#f6e3ee', color: ready ? '#fff' : C.muted }}>
        {t.bento.otp.pay}
      </motion.div>
    </div>
  )
}

function GateMini({ t }: { t: Copy }) {
  const done = useLoop(t.bento.gate.length + 2, 900)
  return (
    <ol className="w-full space-y-2.5">
      {t.bento.gate.map((label, i) => (
        <li key={label} className="flex items-center gap-3 text-sm">
          <motion.span animate={{ scale: i === done - 1 ? [1, 1.25, 1] : 1 }} className={cn('grid size-6 place-items-center rounded-full border transition-colors', i < done ? 'border-transparent bg-[#16a06a] text-white' : 'border-[#e8c4d8]')}>
            {i < done && <Check size={13} strokeWidth={3} aria-hidden />}
          </motion.span>
          <span style={{ color: i < done ? C.ink : C.muted }}>{label}</span>
        </li>
      ))}
    </ol>
  )
}

function AlertMini({ t }: { t: Copy }) {
  const shown = useLoop(3, 1500)
  return (
    <div className="relative h-36 w-full">
      <AnimatePresence>
        {shown > 0 && (
          <motion.div initial={{ opacity: 0, y: 24, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -8 }} transition={{ type: 'spring', stiffness: 260, damping: 22 }} className="absolute inset-x-0 bottom-0 flex gap-3 rounded-2xl border bg-white p-4 shadow-[0_16px_40px_-24px_rgba(165,0,100,0.5)]" style={{ borderColor: C.line }}>
            <BotAvatar id="fraud-control" size={36} mood="thinking" />
            <span className="min-w-0">
              <span className="flex items-center gap-2 text-sm font-medium"><Building2 size={14} aria-hidden style={{ color: C.pink }} /> {t.bento.alert.title}</span>
              <span className="mt-0.5 block text-[13px]" style={{ color: C.muted }}>{t.bento.alert.body}</span>
            </span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
