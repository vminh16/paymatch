import { useQuery } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { ArrowLeft, ArrowRight, KeyRound, Phone, ShieldHalf, Store } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { BotAvatar } from '../components/BotAvatar'
import { cn } from '../lib/cn'
import { useLang } from '../lib/i18n'
import { listDemoAccounts, signInWithPassword, type Session } from '../api/auth'
import { ApiError } from '../api/http'
import { COPY } from './copy'
import { LangSwitch } from './Landing'
import { BrandMark, C, GRADIENT } from './motion'

// The console is its own internal app (architecture.md §9); this page only links to it when configured.
export const CONSOLE_URL: string | undefined = import.meta.env.VITE_CONSOLE_URL || undefined
export type SignInKind = 'store' | 'console'

export function SignIn({ kind: initial, onSignIn, onBack }: { kind: SignInKind; onSignIn: (s: Session) => void; onBack: () => void }) {
  const lang = useLang()
  const t = COPY[lang].login
  const [kind, setKind] = useState(initial)
  return (
    <div className="flex h-full overflow-y-auto [color-scheme:light]" style={{ background: C.ground, color: C.ink }}>
      <aside className="relative hidden w-[44%] max-w-[560px] flex-col overflow-hidden p-10 text-white lg:flex" style={{ background: GRADIENT }}>
        <motion.span aria-hidden className="absolute -right-24 -bottom-24 size-[380px] rounded-full bg-white/12" animate={{ scale: [1, 1.08, 1] }} transition={{ duration: 6, repeat: Infinity, ease: 'easeInOut' }} />
        <span className="relative flex items-center gap-2.5 font-semibold"><BrandMark size={34} /> PayMatch</span>
        <div className="relative mt-auto">
          <BotRow />
          <h2 className="mt-8 text-[40px] leading-[1.05] font-extrabold tracking-[-0.03em]">{t.panel[0]}</h2>
          <p className="mt-3 max-w-sm text-[16px] text-white/85">{t.panel[1]}</p>
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col px-6">
        <div className="flex h-16 shrink-0 items-center">
          <button onClick={onBack} className="flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm hover:bg-[#fdeef6]" style={{ color: C.muted }}>
            <ArrowLeft size={16} aria-hidden /> {t.back}
          </button>
          <span className="ml-auto"><LangSwitch lang={lang} label={COPY[lang].langLabel} tone="brand" /></span>
        </div>
        <motion.div initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ type: 'spring', stiffness: 260, damping: 26 }} className="mx-auto w-full max-w-[400px] py-8 lg:my-auto">
          <h1 className="text-[28px] font-bold tracking-tight">{t.title}</h1>
          <fieldset className="mt-5 grid grid-cols-2 rounded-full p-1" style={{ background: '#f6e3ee' }}>
            <legend className="sr-only">{t.kindLabel}</legend>
            {(['store', 'console'] as const).map((k) => (
              <label key={k} className="relative flex h-10 cursor-pointer items-center justify-center gap-2 rounded-full text-sm font-medium has-[:focus-visible]:outline-2" style={{ color: kind === k ? C.ink : C.muted }}>
                {kind === k && <motion.span layoutId="signin-kind" className="absolute inset-0 rounded-full bg-white shadow-sm" transition={{ type: 'spring', stiffness: 400, damping: 32 }} />}
                <input type="radio" name="kind" className="sr-only" checked={kind === k} onChange={() => setKind(k)} />
                <span className="relative flex items-center gap-2">{k === 'store' ? <Store size={15} aria-hidden /> : <ShieldHalf size={15} aria-hidden />}{t.kinds[k]}</span>
              </label>
            ))}
          </fieldset>
          {kind === 'store' ? <StoreForm onSignIn={onSignIn} /> : <ConsoleNote />}
        </motion.div>
      </main>
    </div>
  )
}

function StoreForm({ onSignIn }: { onSignIn: (s: Session) => void }) {
  const { data: accounts = [] } = useQuery({ queryKey: ['demo-accounts'], queryFn: listDemoAccounts })
  const t = COPY[useLang()].login
  const [phone, setPhone] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(false)

  const attempt = async (p: string, pw: string) => {
    try {
      onSignIn(await signInWithPassword(p, pw))
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 401) throw e
      setError(true)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    attempt(phone, password)
  }
  const field = 'flex h-12 items-center gap-2.5 rounded-xl border bg-white px-3.5 focus-within:border-[#d82d8b] focus-within:ring-3 focus-within:ring-[#d82d8b]/15'

  return (
    <>
      <p className="mt-4 text-[15px]" style={{ color: C.muted }}>{t.sub}</p>
      <form onSubmit={submit} className="mt-5 space-y-3" noValidate>
        <label className="block">
          <span className="mb-1.5 block text-[13px] font-medium">{t.phone}</span>
          <span className={field} style={{ borderColor: error ? C.red : C.line }}>
            <Phone size={16} aria-hidden style={{ color: C.muted }} />
            <input value={phone} onChange={(e) => { setPhone(e.target.value); setError(false) }} inputMode="tel" autoComplete="username" required className="min-w-0 flex-1 bg-transparent text-[15px] outline-none" />
          </span>
        </label>
        <label className="block">
          <span className="mb-1.5 block text-[13px] font-medium">{t.password}</span>
          <span className={field} style={{ borderColor: error ? C.red : C.line }}>
            <KeyRound size={16} aria-hidden style={{ color: C.muted }} />
            <input value={password} onChange={(e) => { setPassword(e.target.value); setError(false) }} type="password" autoComplete="current-password" required className="min-w-0 flex-1 bg-transparent text-[15px] outline-none" />
          </span>
        </label>
        {error && <p role="alert" className="text-[13px]" style={{ color: '#b3203d' }}>{t.error}</p>}
        <motion.button whileTap={{ scale: 0.98 }} type="submit" className="flex h-12 w-full items-center justify-center gap-2 rounded-full text-[15px] font-medium text-white shadow-[0_12px_30px_-12px_rgba(165,0,100,0.7)]" style={{ background: C.momo }}>
          {t.submit} <ArrowRight size={16} aria-hidden />
        </motion.button>
      </form>

      <section aria-labelledby="samples" className="mt-7 rounded-2xl border border-dashed p-3" style={{ borderColor: '#e8c4d8', background: '#fffafd' }}>
        <h2 id="samples" className="px-1 text-[13px] font-semibold">{t.samples}</h2>
        <p className="px-1 text-[12.5px]" style={{ color: C.muted }}>{t.samplesSub}</p>
        <ul className="mt-2 space-y-1">
          {accounts.map((u) => (
            <li key={u.phone}>
              <button onClick={() => { setPhone(u.phone); setPassword(u.password); attempt(u.phone, u.password) }} aria-label={`${t.quick} ${u.name}`} className="group flex w-full items-center gap-3 rounded-xl px-2 py-2 text-left hover:bg-white">
                <span className="grid size-9 shrink-0 place-items-center rounded-full text-[13px] font-semibold text-white" style={{ background: GRADIENT }}>{u.name.split(' ').pop()![0]}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{u.name} <span className="font-normal" style={{ color: C.muted }}>· {t.roles[u.role]}</span></span>
                  <span className="block font-mono text-[12px]" style={{ color: C.muted }}>{u.tenant_name} · {u.phone} / {u.password}</span>
                </span>
                <span className="text-[12.5px] font-medium opacity-70 group-hover:opacity-100" style={{ color: C.momo }}>{t.quick}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <p className="mt-4 text-xs" style={{ color: C.muted }}>{t.simulated}</p>
    </>
  )
}

function ConsoleNote() {
  const t = COPY[useLang()].login
  return (
    <div className="mt-5 rounded-2xl border p-5" style={{ borderColor: C.line, background: 'white' }}>
      <span className="grid size-11 place-items-center rounded-xl" style={{ background: '#f3e8fd', color: C.violet }}><ShieldHalf size={20} aria-hidden /></span>
      <p className="mt-3 text-[15px]">{t.console}</p>
      {CONSOLE_URL ? (
        <a href={CONSOLE_URL} className="mt-4 flex h-11 items-center justify-center gap-2 rounded-full text-sm font-medium text-white" style={{ background: C.violet }}>{t.consoleOpen} <ArrowRight size={16} aria-hidden /></a>
      ) : (
        <p className="mt-3 rounded-xl border border-dashed p-3 text-[13px]" style={{ borderColor: '#e8c4d8', color: C.muted }}>{t.consoleOff}</p>
      )}
    </div>
  )
}

// Bots in white rings so they read on the gradient instead of blending into it.
export function BotRow({ className }: { className?: string }) {
  return (
    <div className={cn('flex gap-3', className)}>
      {(['fraud-control', 'chief-accountant', 'treasury'] as const).map((id, i) => (
        <motion.span key={id} initial={{ y: 30, opacity: 0 }} whileInView={{ y: 0, opacity: 1 }} viewport={{ once: true }} transition={{ type: 'spring', stiffness: 160, damping: 14, delay: 0.2 + i * 0.12 }}>
          <motion.span className="grid size-[76px] place-items-center rounded-full bg-white shadow-[0_18px_40px_-14px_rgba(60,0,40,0.55)] ring-4 ring-white/30" animate={{ y: [0, -8, 0] }} transition={{ duration: 3, repeat: Infinity, delay: i * 0.4, ease: 'easeInOut' }}>
            <BotAvatar id={id} size={54} />
          </motion.span>
        </motion.span>
      ))}
    </div>
  )
}
