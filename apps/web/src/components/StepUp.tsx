import { ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { ApiError, stepUpChallenge, verifyStepUp, type AuthProof } from '../sandbox/core'
import { Button } from './ui/button'

const OTP_LEN = 6

// MoMo step-up for one action_hash: the proof only signs exactly what the owner saw (merchant-api.md "Luồng step-up").
export function StepUp({ actionHash, summary, onProof, onCancel }: { actionHash: string; summary: string; onProof: (p: AuthProof) => void; onCancel: () => void }) {
  const [challenge, setChallenge] = useState<ReturnType<typeof stepUpChallenge> | null>(null)
  const [otp, setOtp] = useState('')
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    setChallenge(stepUpChallenge(actionHash))
    input.current?.focus()
  }, [actionHash])

  const submit = () => {
    if (!challenge) return
    try {
      onProof(verifyStepUp(challenge.challenge_id, otp))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Không xác thực được')
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
      className="space-y-3"
    >
      <p className="flex items-start gap-2 text-[13px] leading-relaxed">
        <ShieldCheck size={16} aria-hidden className="mt-0.5 shrink-0 text-green" />
        <span>Xác thực MoMo cho đúng giao dịch: <span className="font-medium">{summary}</span>. Mã OTP chỉ dùng được cho giao dịch này.</span>
      </p>
      <label className="block">
        <span className="text-xs text-muted">Mã OTP gửi tới số của chủ chuỗi</span>
        <input
          ref={input}
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={OTP_LEN}
          value={otp}
          onChange={(e) => {
            setOtp(e.target.value.replace(/\D/g, ''))
            setError(null)
          }}
          aria-invalid={!!error}
          className="mt-1 h-11 w-full rounded-xl border border-line bg-surface px-3 text-center text-lg tracking-[0.4em] tabular-nums outline-none focus:border-ink/40"
        />
      </label>
      {challenge && <p className="text-xs text-muted">Môi trường thử: mã là <span className="font-medium text-ink tabular-nums">{challenge.sandbox_otp}</span></p>}
      {error && <p role="alert" className="text-[13px] text-red">{error}</p>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" className="flex-1" disabled={otp.length !== OTP_LEN}>Xác nhận</Button>
        <Button type="button" variant="outline" onClick={onCancel}>Quay lại</Button>
      </div>
    </form>
  )
}
