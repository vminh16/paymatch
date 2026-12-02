import { expect, it } from 'vitest'
import { UNLOCK, unlockOf, unlockWhy } from './unlock'

it.each(Object.entries(UNLOCK))('keeps the documented safe route for %s', (code, way) => {
  expect(unlockOf([code])).toBe(way)
  expect(unlockWhy([code])[0]).not.toContain(code)
})

it('uses check failure for every code outside the unlock table', () => {
  for (const code of ['BOT_TIMEOUT', 'BOT_INVALID_OUTPUT', 'BOT_NOT_RUN', 'CUSTOM', 'FUTURE_REASON']) {
    expect(Object.hasOwn(UNLOCK, code)).toBe(false)
    expect(unlockOf([code])).toBe('check_failure')
    expect(unlockOf(['PERSONAL_ACCOUNT', code])).toBe('escrow')
    expect(unlockWhy([code])[0]).toContain('kiểm tra chưa đạt')
  }
})

it('keeps yellow registry warnings from replacing the safe escrow route', () => {
  expect(unlockOf(['PERSONAL_ACCOUNT', 'UNKNOWN_VENDOR'])).toBe('escrow')
  expect(unlockOf(['PAYEE_CHANGE_REQUEST', 'PERSONAL_ACCOUNT'])).toBe('escrow')
  expect(unlockOf(['PERSONAL_ACCOUNT', 'OFFICIAL_FRAUD_LIST'])).toBe('reject_only')
  expect(unlockOf(['OFFICIAL_FRAUD_LIST', 'FUTURE_FAILURE'])).toBe('reject_only')
})

it('preserves escrow for a red finding with yellow urgency and registry adjuncts', () => {
  expect(unlockOf(['PERSONAL_ACCOUNT', 'URGENCY_PRESSURE', 'UNKNOWN_VENDOR'])).toBe('escrow')
})
