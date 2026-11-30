import { expect, test } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import { apiGet, openApprovalPreview, openPendingInvoice, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
// Each test waits for its scenario's live investigation (up to 10 minutes) before acting.
test.describe.configure({ timeout: 720_000 })

test('approve a pending invoice with OTP and request payment today', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { pane, path, preview } = await openPendingInvoice(page, 'EDGE_THREE_WAY_SHORTAGE', 'approve')
  await openApprovalPreview(pane, preview!)
  await expect(pane.locator('dd').filter({ hasText: preview!.payee!.account_name })).toBeVisible()
  await pane.getByText('Trả ngay hôm nay', { exact: true }).click()
  await shot(page, '05-approve-preview')
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await expect(pane.getByText('Xác thực MoMo cho đúng giao dịch')).toBeVisible()
  await shot(page, '05-approve-stepup')

  const paidToday = page.waitForResponse((response) => response.url().endsWith(`${path}:pay-now`) && response.request().method() === 'POST')
  await stepUp(page, pane)
  expect((await paidToday).status()).toBe(202)
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status)
    .toMatch(/^(approved|scheduled|paying|paid)$/)
  await expect(pane.getByText('Cổng thanh toán PayMatch kiểm lại và giữ chỗ hạn mức')
    .or(pane.getByRole('region', { name: 'Biên nhận chi tiền' }))).toBeVisible()
  err.expectNone()
})

test('cancel from step-up and from the approve preview returns to decision buttons', async ({ page }) => {
  await signIn(page)
  const { pane, path, preview } = await openPendingInvoice(page, 'BRD_03_CUPS_SHRINKFLATION', 'approve')
  await openApprovalPreview(pane, preview!)
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await pane.getByRole('button', { name: 'Quay lại' }).click()
  await expect(pane.getByRole('button', { name: 'Xác thực và duyệt' })).toBeVisible()
  await pane.getByRole('button', { name: 'Hủy' }).click()
  await expect(pane.getByRole('button', { name: /^Duyệt / })).toBeVisible()
  expect((await apiGet<ApiInvoice>(page, path)).status).toBe('pending_approval')
})

test('reject a pending invoice with a reason', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { pane, path } = await openPendingInvoice(page, 'BRD_03_CUPS_SHRINKFLATION', 'reject')
  await pane.getByRole('button', { name: 'Từ chối', exact: true }).click()
  const reasons = pane.getByLabel('Lý do từ chối')
  const reason = await reasons.locator('option').first().getAttribute('value')
  expect(reason).toBeTruthy()
  await reasons.selectOption(reason!)
  await pane.getByLabel('Ghi chú (không bắt buộc)').fill('Vui lòng kiểm tra lại hóa đơn')
  await shot(page, '06-reject-form')
  const rejected = page.waitForResponse((response) => response.url().endsWith(`${path}:reject`) && response.request().method() === 'POST')
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).click()
  const response = await rejected
  expect(response.ok()).toBe(true)
  expect(response.request().postDataJSON()).toMatchObject({ reason_code: reason })
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status).toBe('rejected')
  err.expectNone()
})
