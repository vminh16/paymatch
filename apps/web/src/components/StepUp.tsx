import { displayText } from '../lib/display-text'
import { ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { operationMessage } from '../api/operation-errors'
import { createStepUpChallenge, verifyStepUpChallenge } from '../api/step-up'
import * as core from '../sandbox/core'
import { ActionFeedback } from './ui/action-feedback'
import { Button } from './ui/button'

const OTP_LEN = 6

type Props<Proof> = { actionHash: string; summary: string; onProof: (proof: Proof) => unknown; onCancel: () => void }
type Challenge = { challenge_id: string; demo_otp: string | null }

const sandboxChallenge = (actionHash: string): Challenge => {
  const challenge = core.stepUpChallenge(actionHash)
  return { challenge_id: challenge.challenge_id, demo_otp: challenge.sandbox_otp }
}

export function StepUp(props: Props<core.AuthProof>) {
  return <StepUpForm key={props.actionHash} {...props} create={sandboxChallenge} verify={core.verifyStepUp} />
}

export function RealStepUp(props: Props<string>) {
  return <StepUpForm key={props.actionHash} {...props} create={createStepUpChallenge} verify={verifyStepUpChallenge} />
}

function stepUpError(error: unknown, context: 'read' | 'write' | 'challenge' = 'read') {
  return error instanceof core.ApiError ? displayText(error.message) : operationMessage(error, context)
}

// MoMo step-up for one action_hash: the proof only signs exactly what the owner saw.
function StepUpForm<Proof>({ actionHash, summary, onProof, onCancel, create, verify }: Props<Proof> & {
  create: (hash: string) => Challenge | Promise<Challenge>
  verify: (id: string, otp: string) => Proof | Promise<Proof>
}) {
  const [challenge, setChallenge] = useState<Challenge | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [otp, setOtp] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const request = useRef<Promise<Challenge>>(null)
  useEffect(() => {
    let active = true
    request.current ??= Promise.resolve().then(() => create(actionHash))
    request.current.then(
      (result) => { if (active) setChallenge(result) },
      (e: unknown) => { if (active) setError(stepUpError(e)) },
    )
    input.current?.focus()
    return () => { active = false }
  }, [actionHash, create, attempt])

  const submit = async () => {
    if (!challenge || submitting || otp.length !== OTP_LEN) return
    setSubmitting(true)
    setError(null)
    let verified = false
    try {
      const proof = await verify(challenge.challenge_id, otp)
      verified = true
      await onProof(proof)
    } catch (e) {
      setError(stepUpError(e, verified ? 'write' : 'challenge'))
    } finally {
      setSubmitting(false)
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
            if (challenge) setError(null)
          }}
          aria-invalid={!!error}
          className="mt-1 h-11 w-full rounded-xl border border-line bg-surface px-3 text-center text-lg tracking-[0.4em] tabular-nums outline-none focus:border-ink/40"
        />
      </label>
      {challenge?.demo_otp && <p className="text-xs text-muted">Môi trường thử: mã là <span className="font-medium text-ink tabular-nums">{challenge.demo_otp}</span></p>}
      {error && <><ActionFeedback message={error} /><Button type="button" variant="outline" disabled={submitting} onClick={() => { request.current = null; setChallenge(null); setOtp(''); setError(null); setAttempt((n) => n + 1) }}>Xin mã mới</Button></>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" className="flex-1" disabled={!challenge || otp.length !== OTP_LEN || submitting}>Xác nhận</Button>
        <Button type="button" variant="outline" onClick={onCancel} disabled={submitting}>Quay lại</Button>
      </div>
    </form>
  )
}
