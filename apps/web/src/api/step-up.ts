import { readSession } from '../lib/session'
import { ApiError, http } from './http'

export type StepUpChallenge = { challenge_id: string; expires_at: string; demo_otp: string | null }

const path = '/sim/identity/step-up-challenges'

export const createStepUpChallenge = (action_hash: string) => {
  const momo_token = readSession()?.momo_token
  if (!momo_token) throw new ApiError(401, 'UNAUTHENTICATED', 'Phiên MoMo không khả dụng.')
  return http<StepUpChallenge>(path, { body: { momo_token, action_hash }, token: '' })
}

export const verifyStepUpChallenge = (id: string, otp: string) =>
  http<{ auth_proof: string }>(`${path}/${id}:verify`, { body: { otp }, token: '' }).then((response) => response.auth_proof)
