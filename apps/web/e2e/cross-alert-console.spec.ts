import { createHash, randomUUID } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import { apiGet, apiRead, openInvoice, scenario, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })

// console-api is not behind the web dev proxy; the e2e calls it directly (port from compose, overridable).
const CONSOLE = process.env.CONSOLE_API_URL ?? 'http://localhost:8002'
// Trần Minh Quân, risk analyst in sim-world's identity.json.
const ANALYST = 'stf_01M88AJW8RJ1TCEHH0JBCXPD34'

type Alert = { alert_id: string; reason_codes: string[] }
type Indicator = { indicator_id: string; kind: string; value_hash: string }
const hash = (value: string) => createHash('sha256').update(value).digest('hex')

async function staffJwt(page: Page) {
  const sso = await page.request.post('/sim/identity/staff-tokens', { data: { staff_id: ANALYST } })
  await expect(sso).toBeOK()
  const session = await page.request.post(`${CONSOLE}/console/auth/session`, { data: { sso_token: (await sso.json()).sso_token } })
  await expect(session).toBeOK()
  return (await session.json() as { staff_jwt: string }).staff_jwt
}

// Baseline F3 cross alert across tenants on the live stack: Lan's syrup invoice (BRD_04) raises a fraud alert; the risk
// analyst publishes it network-wide through console-api; Cường's unpaid invoice from the front company of the same ring
// (TRAP_02, tenant B) turns yellow with a mandatory call-back. Nothing is left that blocks payments (no kill switch).
test('cross alert from the console pulls tenant B\'s matching invoice to yellow with a mandatory call-back', async ({ page, browser }) => {
  test.setTimeout(1_500_000)
  await signIn(page)
  // Read-only use of the syrup scenario: sending it again returns the same invoice spec 05 checks.
  const [syrup] = await scenario(page, 'BRD_04_SYRUP_NEW_VENDOR_FRAUD')
  const document = await apiRead(page, `/m/invoices/${syrup.invoice_id}/document`)
  const phone = await page.evaluate((xml) => new DOMParser().parseFromString(xml, 'application/xml')
    .querySelector('NBan > SDThoai')?.textContent?.replace(/\D/g, ''), await document.text())
  expect(phone, 'the syrup invoice has a seller phone shared with the second seller').toBeTruthy()
  const phoneHash = hash(phone!)
  const sellerHash = hash(syrup.seller_tax_id.trim())

  const owner = await (await browser.newContext({ baseURL: test.info().project.use.baseURL, viewport: { width: 1440, height: 900 } })).newPage()
  const err = watchErrors(owner)
  await signIn(owner, 'cuong')
  const [trap] = await scenario(owner, 'TRAP_02_CROSS_ALERT_TENANT_B')
  const path = `/m/invoices/${trap.invoice_id}`
  expect(trap.status, `TRAP_02 is awaiting approval before publishing the alert (${trap.reason_codes.join(', ')})`).toBe('pending_approval')
  expect(trap.reason_codes).not.toContain('CROSS_ALERT_HIT')

  const jwt = await staffJwt(page)
  const auth = { Authorization: `Bearer ${jwt}` }
  const killSwitchesBefore = await (await page.request.get(`${CONSOLE}/console/kill-switches`, { headers: auth })).json()
  let matching: { alert: Alert; phone: Indicator } | undefined
  await expect.poll(async () => {
    const res = await page.request.get(`${CONSOLE}/console/alerts?status=open&limit=50`, { headers: auth })
    await expect(res).toBeOK()
    const { items } = await res.json() as { items: Alert[] }
    for (const alert of items) {
      if (!alert.reason_codes.some((code) => ['PERSONAL_ACCOUNT', 'HIDDEN_INSTRUCTION', 'PAYEE_CHANGE_REQUEST'].includes(code))) continue
      const detail = await page.request.get(`${CONSOLE}/console/alerts/${alert.alert_id}`, { headers: auth })
      await expect(detail).toBeOK()
      const { indicators } = await detail.json() as { indicators: Indicator[] }
      if (!indicators.some((i) => i.kind === 'tax_id' && i.value_hash === sellerHash)) continue
      const sharedPhone = indicators.find((i) => i.kind === 'phone' && i.value_hash === phoneHash)
      if (!sharedPhone) continue
      matching = { alert, phone: sharedPhone }
      return true
    }
    return false
  }, { timeout: 120_000, intervals: [2_000, 5_000], message: 'the console alert contains the syrup seller and the shared phone' }).toBe(true)

  const published = await page.request.post(`${CONSOLE}/console/cross-alerts`, {
    headers: { ...auth, 'Idempotency-Key': randomUUID() },
    data: { alert_id: matching!.alert.alert_id, indicator_ids: [matching!.phone.indicator_id], reason_codes: matching!.alert.reason_codes, note: 'E2E: cùng đường dây si-rô, phát cảnh báo chéo toàn mạng.' },
  })
  expect(published.status(), await published.text()).toBe(201)

  await expect.poll(async () => {
    const inv = await apiGet<ApiInvoice>(owner, path)
    return `${inv.severity}/${inv.verification_required}/${inv.reason_codes.includes('CROSS_ALERT_HIT')}`
  }, { timeout: 120_000, intervals: [2_000, 5_000], message: 'TRAP_02 becomes yellow with a mandatory call-back' }).toBe('yellow/true/true')

  const invoice = await apiGet<ApiInvoice>(owner, path)
  const pane = await openInvoice(owner, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Vàng', { exact: true })).toBeVisible()
  await expect(pane.getByText('Người nhận khớp cảnh báo chéo của MoMo. Duyệt cần ghi kết quả gọi số lưu sẵn.')).toBeVisible()
  await expect(pane).not.toContainText(/cxa_|ind_|alr_/)
  await shot(owner, '15-cross-alert-tenant-b')

  // Clean-up check: publishing a cross alert creates no kill switch.
  const killSwitchesAfter = await (await page.request.get(`${CONSOLE}/console/kill-switches`, { headers: auth })).json()
  expect(killSwitchesAfter).toEqual(killSwitchesBefore)
  err.expectNone()
})
