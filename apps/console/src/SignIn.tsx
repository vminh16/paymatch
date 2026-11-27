import { ArrowLeft, ArrowRight } from 'lucide-react'
import { persona } from './lib/labels'
import { createStaffSession } from './sandbox/core'
import type { StaffSession } from './sandbox/model'
import { useConsole } from './sandbox/view'

// The public PayMatch page staff came from (apps/web); a back link when configured.
const LANDING_URL: string | undefined = import.meta.env.VITE_LANDING_URL || undefined

// Stand-in for staff SSO (sim /identity/staff-tokens → /console/auth/session): pick one of the two demo accounts.
export function SignIn({ onSignIn }: { onSignIn: (s: StaffSession) => void }) {
  const s = useConsole()
  return (
    <div className="flex h-full overflow-y-auto">
      <aside className="relative hidden w-[40%] max-w-[520px] flex-col justify-between overflow-hidden bg-brand p-10 text-white lg:flex">
        <span className="flex items-center gap-2.5 text-[15px] font-semibold"><span className="grid size-8 place-items-center rounded-lg bg-white/20 text-[12px] font-bold">PM</span>PayMatch Console</span>
        <span aria-hidden className="absolute -right-24 -bottom-24 size-[360px] rounded-full bg-white/10" />
        <div className="relative">
          <h2 className="text-[34px] leading-[1.1] font-bold tracking-[-0.02em]">Giám sát đội kế toán AI của mọi cửa hàng.</h2>
          <p className="mt-3 max-w-sm text-[15px] text-white/85">Cảnh báo gian lận, sự cố bot, ngắt khẩn cấp. Việc nguy hiểm luôn cần người thứ hai duyệt.</p>
        </div>
      </aside>
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center px-6">
          {LANDING_URL && <a href={LANDING_URL} className="flex items-center gap-1.5 text-[13.5px] text-muted hover:text-ink"><ArrowLeft size={15} aria-hidden /> Trang PayMatch</a>}
          <span className="ml-auto text-[12.5px] text-muted">Nội bộ MoMo</span>
        </header>
        <div className="mx-auto w-full max-w-[480px] px-6 py-10 lg:my-auto">
          <h1 className="text-[26px] font-semibold tracking-[-0.015em]">Đăng nhập Console</h1>
          <p className="mt-1.5 text-[14px] text-muted">Bản thật đăng nhập bằng SSO nhân viên. Bản demo chọn một trong hai tài khoản.</p>
          <ul className="mt-7 space-y-3">
            {s.staff.map((st) => {
              const p = persona(st.roles)
              return (
                <li key={st.staff_id}>
                  <button onClick={() => onSignIn(createStaffSession(st.staff_id))} aria-label={`Đăng nhập là ${st.name}`}
                    className="group flex w-full items-center gap-4 rounded-xl border border-line bg-surface p-4 text-left hover:border-momo/40 hover:shadow-sm">
                    <span className="grid size-11 shrink-0 place-items-center rounded-full bg-violet text-[15px] font-semibold text-white">{st.name.split(' ').pop()![0]}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-[15px] font-semibold">{p.title} <span className="font-normal text-muted">· {st.name}</span></span>
                      <span className="mt-0.5 block text-[13px] text-muted">{p.does}</span>
                    </span>
                    <ArrowRight size={17} aria-hidden className="text-muted group-hover:text-momo" />
                  </button>
                </li>
              )
            })}
          </ul>
          <p className="mt-5 rounded-lg bg-hover px-3.5 py-2.5 text-[12.5px] text-muted">
            Vì sao hai tài khoản: gỡ ngắt khẩn cấp, chặn cứng và đóng sự cố phải do người thứ hai duyệt, người làm không tự duyệt việc của mình. Thử: đăng nhập Vận hành để đề xuất, rồi đổi sang Kiểm soát để duyệt.
          </p>
        </div>
      </main>
    </div>
  )
}
