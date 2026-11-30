import { expect, test, type Locator } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import { unlockOf, UNLOCK_TEXT } from '../src/lib/unlock'
import { reasonLabel } from '../src/labels'
import { apiGet, freshScenario, openInvoice, scenario, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline F12 on the live stack (scenario BRD_02): milk invoice, red for the Zalo payee request (the agent may call it an
// account change or a personal account). The UI offers the unlock for the most restrictive reason; rejecting drafts no
// letter for a fraud signal. The reject write is intercepted.
test('F12 milk: red with a readable payee reason and its unlock, reject drafts nothing for a fraud signal', async ({ page }) => {
  test.setTimeout(660_000)
  const err = watchErrors(page)
  await signIn(page)
  const found = await freshScenario(page, 'BRD_02_MILK_31M_ZALO_PAYEE', (i) => i.status === 'blocked')
  const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)
  const path = `/m/invoices/${invoice.invoice_id}`
  let rejected = 0
  await page.route(`**${path}:reject`, (route) => { rejected++; return route.fulfill({ json: { ...invoice, status: 'rejected', allowed_actions: [] } }) })

  const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(head.getByText('Bị khóa', { exact: true })).toBeVisible()
  // Red invoice: there is no Approve button at all, only the unlock path and Reject.
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expectReasonAndUnlock(pane, invoice.reason_codes)
  await shot(page, '07-milk-red-unlock')

  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).click()
  // A fraud signal never drafts an adjustment letter to the vendor.
  await expect(pane.getByText('Đề nghị điều chỉnh hóa đơn')).toHaveCount(0)
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).last().click()
  await expect.poll(() => rejected).toBe(1)
  err.expectNone()
})

// What the rules guarantee for a payee-change fraud: red, a readable reason (account change or personal account), and the
// unlock the UI offers for the most restrictive reason (escrow for a personal account, call-back for an account change).
async function expectReasonAndUnlock(pane: Locator, codes: string[]) {
  const payee = codes.filter((c) => c === 'PAYEE_CHANGE_REQUEST' || c === 'PERSONAL_ACCOUNT')
  expect(payee.length, `red for the payee request; the live agent produced ${codes}`).toBeGreaterThan(0)
  for (const code of payee) await expect(pane.getByText(reasonLabel(code)).first()).toBeVisible()
  const unlock = unlockOf(codes)!
  await expect(pane.getByText(UNLOCK_TEXT[unlock], { exact: false }).first()).toBeVisible()
  if (unlock === 'escrow') await expect(pane.getByText('Cần một đơn đặt hàng để đặt cọc tạm giữ; hóa đơn này không gắn đơn đặt nào.')).toBeVisible()
  if (unlock === 'account_change') await expect(pane.getByRole('button', { name: 'Ghi nhận yêu cầu đổi tài khoản' })).toBeVisible()
}

// Live BEC email (lookalike domain, ghost-company account). The account-change happy and unhappy paths run on the
// genuine change in f12-account-change-approve.spec.ts; here only the guaranteed outcome is checked, nothing is written.
test('BEC: red with a readable payee reason and the matching unlock, approve impossible', async ({ page }) => {
  test.setTimeout(660_000)
  const err = watchErrors(page)
  await signIn(page)
  const [bec] = await scenario(page, 'SCAM_BEC_EMAIL_DOMAIN')
  const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${bec.invoice_id}`)
  expect(invoice.status, `BEC is blocked; the live agent produced ${invoice.status}/${invoice.severity} ${invoice.reason_codes}`).toBe('blocked')
  const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expectReasonAndUnlock(pane, invoice.reason_codes)
  await shot(page, '30-bec-red-unlock')
  err.expectNone()
})
