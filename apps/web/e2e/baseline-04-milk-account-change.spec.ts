import { expect, test } from '@playwright/test'
import { openInvoice, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline F12 (sandbox-demo.md §2): Sữa Đồng Xanh, red (account change via Zalo + urgency) -> call the number on file ->
// step-up to update the registry -> re-investigation -> yellow -> approve -> paid to the NEW account.
// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 7.
test.fixme('F12 milk: red -> verified call -> step-up -> re-investigation -> yellow -> approve -> paid to new account', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const pane = await openInvoice(page, 'Sữa Đồng Xanh', '0001180')
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(head.getByText('Bị khóa', { exact: true })).toBeVisible()
  // Red invoice: there is no Approve button at all, only the unlock path and Reject.
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expect(pane.getByText('Vietcombank 0071001234', { exact: true })).toBeVisible()
  await expect(pane.getByText('ACB 2468135791, CONG TY CP SUA DONG XANH', { exact: true })).toBeVisible()
  await expect(pane.getByText('Gọi số lưu trong hợp đồng: 0908765432')).toBeVisible()
  await shot(page, '07-milk-red-unlock')

  await pane.getByRole('button', { name: 'Người bán xác nhận có đổi tài khoản' }).click()
  await pane.getByRole('button', { name: 'Xác thực đổi tài khoản' }).click()
  await expect(pane.getByText(/đổi tài khoản nhận của Sữa Đồng Xanh sang ACB 2468135791/)).toBeVisible()
  await shot(page, '07-milk-stepup')
  await stepUp(page, pane)

  // Re-investigation runs ~5-6 s in the sandbox (job events 1.1 s apart); the pane lists the bots as they take turns.
  await expect(head.getByText('Đang điều tra', { exact: true })).toBeVisible()
  await expect(pane.getByText(/Kế toán trưởng giao việc cho \d bot/)).toBeVisible()
  await shot(page, '07-milk-investigating-start')
  await page.waitForTimeout(2200)
  await shot(page, '07-milk-investigating-mid')
  await expect(head.getByText('Chờ duyệt', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(head.getByText('Vàng', { exact: true })).toBeVisible()
  await expect(pane.getByText('33.480.000đ lớn hơn hạn mức tự chi 30.000.000đ')).toBeVisible()
  await shot(page, '07-milk-yellow-pending')

  await pane.getByRole('button', { name: 'Duyệt 33.480.000đ' }).click()
  await expect(pane.getByText('ACB ••••••5791')).toBeVisible() // payee now comes from the updated registry
  await expect(pane.getByText('Vượt hạn mức tự chi 30.000.000đ mỗi hóa đơn.')).toBeVisible()
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)
  await expect(head.getByText('Đã xếp lịch', { exact: true })).toBeVisible()
  await pane.getByRole('button', { name: 'Trả ngay hôm nay' }).click()
  await expect(head.getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 15000 })
  const receipt = pane.getByRole('region', { name: 'Biên nhận chi tiền' })
  await expect(receipt).toContainText('Đã chi 33.480.000đ')
  await expect(receipt).toContainText('ACB 2468135791')
  await expect(receipt).toContainText('Số dư sau148.520.000đ') // 182.000.000 - 33.480.000
  await page.waitForTimeout(400)
  await shot(page, '07-milk-paid-receipt')
  err.expectNone()
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 7.
test.fixme('F12 branch: vendor denies the change -> keep old account, invoice stays red, can only be rejected (no letter)', async ({ page }) => {
  await signIn(page)
  const pane = await openInvoice(page, 'Sữa Đồng Xanh', '0001180')
  await pane.getByRole('button', { name: 'Người bán nói không hề yêu cầu đổi' }).click()
  await expect(pane.getByText('Người bán không yêu cầu đổi: tin nhắn là giả mạo')).toBeVisible()
  await shot(page, '07-milk-denied-by-vendor')
  await pane.getByRole('button', { name: 'Ghi nhận và giữ tài khoản cũ' }).click()
  await expect(pane.getByText(/Bạn đã không chấp nhận tài khoản mới/)).toBeVisible()
  await expect(pane.locator('div.flex-1 > div').first().getByText('Bị khóa', { exact: true })).toBeVisible()
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).first().click()
  await expect(pane.getByText(/Không soạn thư cho người bán vì hóa đơn có dấu hiệu lừa đảo/)).toBeVisible()
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).last().click()
  await expect(pane.locator('div.flex-1 > div').first().getByText('Đã từ chối', { exact: true })).toBeVisible()
  await expect(pane.getByText('Dấu hiệu lừa đảo đã gửi ẩn danh cho mạng cảnh báo chéo của MoMo')).toBeVisible()
  await shot(page, '07-milk-rejected-fraud')
})

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 7.
test.fixme('F12 branch: vendor not reachable -> warning, invoice stays red', async ({ page }) => {
  await signIn(page)
  const pane = await openInvoice(page, 'Sữa Đồng Xanh', '0001180')
  await pane.getByRole('button', { name: 'Không liên lạc được' }).click()
  await expect(pane.getByText('Lần gọi trước không liên lạc được. Gọi lại trước khi làm gì tiếp.')).toBeVisible()
  await expect(pane.getByRole('button', { name: 'Xác thực đổi tài khoản' })).toHaveCount(0)
  await expect(pane.locator('div.flex-1 > div').first().getByText('Bị khóa', { exact: true })).toBeVisible()
})
