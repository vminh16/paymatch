import { afterEach, expect, it, vi } from 'vitest'
import { getMandate, signMandate } from './operations'

afterEach(() => vi.unstubAllGlobals())
it('treats only mandate 404 as unsigned and sends signed payload with an idempotency key', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(new Response('{}', { status: 404 })).mockResolvedValueOnce(new Response('{"version":1}', { status: 201 }))
  vi.stubGlobal('fetch', fetch)
  expect(await getMandate()).toBeNull()
  const payload = { mode: 'review_only' as const, limits: { per_invoice_vnd: 0, per_day_vnd: 0 }, auto_pay_vendor_ids: [], channel_rules: [], bulk_approvable: [], auto_pay_window: { start: '08:00', end: '17:00' } }
  expect(await signMandate(payload, 'proof')).toEqual({ version: 1 })
  expect(fetch.mock.calls[1]).toEqual(['/m/mandates', expect.objectContaining({ method: 'POST', body: JSON.stringify({ ...payload, auth_proof: 'proof' }), headers: expect.objectContaining({ 'Idempotency-Key': expect.any(String) }) })])
})
