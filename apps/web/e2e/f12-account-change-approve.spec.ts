import { expect, test } from '@playwright/test'
import type { ApprovalPreview } from '../src/api/decisions'
import type { ApiInvoice } from '../src/api/invoices'
import type { VendorDetail } from '../src/api/vendors'
import { unlockOf } from '../src/lib/unlock'
import { apiGet, openApprovalPreview, openInvoice, scenario, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })

// Same invoice, before the real change: a call-back that does not reach the vendor keeps it red. The verification and its
// callback are intercepted, so nothing is written and the positive test below starts clean.
test('F12 branch: vendor not reachable -> warning, invoice stays red', async ({ page }) => {
  test.setTimeout(660_000)
  await signIn(page)
  const [landed] = await scenario(page, 'F12_VENDOR_NEW_COMPANY_ACCOUNT')
  const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${landed.invoice_id}`)
  expect(unlockOf(invoice.reason_codes), `the live agent produced ${invoice.status}/${invoice.severity} ${invoice.reason_codes}`).toBe('account_change')
  const vendor = await apiGet<VendorDetail>(page, `/m/vendors/${invoice.vendor_id}`)
  let verification = {
    verification_id: 'vvf_e2e_intercepted', target_status: 'verified', status: 'pending',
    origin: { kind: 'invoice', ref_id: invoice.invoice_id },
    proposed_account: { bank_code: 'VNMB02', account_number: '990010000105', account_name: 'CONG TY TNHH KEM SUA MAY TRANG' }, callback: null as null | { result: string },
  }
  await page.route(`**/m/vendor-verifications?vendor_id=${invoice.vendor_id}*`, (route) => route.fulfill({ json: { items: [verification], next_cursor: null } }))
  await page.route('**/m/vendor-verifications/vvf_e2e_intercepted:record-callback', (route) => {
    verification = { ...verification, callback: { result: route.request().postDataJSON().result } }
    return route.fulfill({ json: verification })
  })
  const pane = await openInvoice(page, invoice.vendor_name ?? vendor.name, invoice.number, invoice.invoice_id)
  await pane.getByRole('button', { name: 'Không liên lạc được' }).click()
  await expect(pane.getByText('Lần gọi trước không liên lạc được. Gọi lại trước khi làm gì tiếp.')).toBeVisible()
  expect(verification.callback).toEqual({ result: 'not_reachable' })
  await expect(pane.getByRole('button', { name: 'Xác thực đổi tài khoản' })).toHaveCount(0)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Bị khóa', { exact: true })).toBeVisible()
})

// Baseline F12 positive path on the live stack (template F12_VENDOR_NEW_COMPANY_ACCOUNT, used by no other spec): the vendor
// really moves to a new company account and the invoice carries exactly that account, so it is red (not in the registry).
// The owner records the account, the vendor confirms it on the phone number in the contract, the owner signs the change,
// the invoice is investigated again (now matching the registry) and the owner approves and pays to the new account.
// Chờ chủ dự án quyết: email NCC báo đổi sang đúng TK đã xác minh F12 có được coi là đã giải quyết không (30/11).
// Code đối chiếu TK (T12d) tạm tắt 01/12 (điều phối viên): cách tự đối chiếu số TK chưa chặn được mọi dạng viết tách.
test.fixme('F12: vendor confirms a new company account -> verified -> re-investigated -> approve -> paid to the new account', async ({ page }) => {
  test.setTimeout(1_200_000)
  const err = watchErrors(page)
  await signIn(page)
  const [landed] = await scenario(page, 'F12_VENDOR_NEW_COMPANY_ACCOUNT')
  const path = `/m/invoices/${landed.invoice_id}`
  const invoice = await apiGet<ApiInvoice>(page, path)
  expect(unlockOf(invoice.reason_codes), `F12_VENDOR_NEW_COMPANY_ACCOUNT unlocks by account change; the live agent produced ${invoice.status}/${invoice.severity} ${invoice.reason_codes}`).toBe('account_change')
  const vendorPath = `/m/vendors/${invoice.vendor_id}`
  const vendor = await apiGet<VendorDetail>(page, vendorPath)
  // The vendor's new company account, known to sim-world's bank (demo_spec.json) so the payment settles.
  const accountNumber = '990010000105'
  const accountName = 'CONG TY TNHH KEM SUA MAY TRANG'

  const pane = await openInvoice(page, invoice.vendor_name ?? vendor.name, invoice.number, invoice.invoice_id)
  await pane.getByLabel('Mã ngân hàng').fill('VNMB02')
  await pane.getByLabel('Số tài khoản').fill(accountNumber)
  await pane.getByLabel('Tên chủ tài khoản').fill(accountName)
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`${vendorPath}/account-changes`) && r.request().method() === 'POST'),
    pane.getByRole('button', { name: 'Ghi nhận yêu cầu đổi tài khoản' }).click(),
  ])
  expect(created.status(), await created.text()).toBe(201)
  await pane.getByRole('button', { name: 'Người bán xác nhận có đổi tài khoản' }).click()
  await pane.getByRole('button', { name: 'Xác thực đổi tài khoản' }).click()
  await stepUp(page, pane)
  await expect.poll(async () => (await apiGet<VendorDetail>(page, vendorPath)).accounts
    .some((a) => a.kind === 'bank_account' && a.status === 'verified' && a.account_number_masked?.endsWith(accountNumber.slice(-4))), { timeout: 60_000 }).toBe(true)
  await shot(page, '42-f12-account-verified')

  let after: ApiInvoice | undefined
  await expect.poll(async () => (after = await apiGet<ApiInvoice>(page, path)).status, { timeout: 600_000, intervals: [2_000, 5_000] })
    .not.toMatch(/^(new|investigating|blocked)$/)
  expect(after!.reason_codes, `after the account change the live agent produced ${after!.status}/${after!.severity} ${after!.reason_codes}`).not.toContain('PAYEE_CHANGE_REQUEST')
  const fresh = await openInvoice(page, after!.vendor_name ?? vendor.name, after!.number, after!.invoice_id)
  if (after!.status === 'pending_approval') {
    const preview = await apiGet<ApprovalPreview>(page, `${path}/approval-preview`)
    expect(preview.payee.account_number_masked).toContain(accountNumber.slice(-4))
    await openApprovalPreview(fresh, preview)
    await fresh.getByRole('button', { name: 'Xác thực và duyệt' }).click()
    await stepUp(page, fresh)
  }
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).allowed_actions, { timeout: 60_000 }).toContain('pay_now')
  await fresh.getByRole('button', { name: 'Trả ngay hôm nay' }).click()
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status, { timeout: 180_000, intervals: [2_000, 5_000] }).toBe('paid')
  await expect(fresh.getByRole('region', { name: 'Biên nhận chi tiền' })).toBeVisible({ timeout: 30_000 })
  await shot(page, '43-f12-paid-new-account')
  err.expectNone()
})
