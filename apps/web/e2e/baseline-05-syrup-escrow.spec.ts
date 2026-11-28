import { expect, test } from '@playwright/test'
import { openInvoice, railPanel, rightPane, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// Baseline F7 (sandbox-demo.md §2): Si-rô Hương Việt, red (personal account, hidden instruction, tax risk, no goods receipt).
// Only way out besides rejecting: record the company account as escrow_only -> deposit -> store confirms receipt -> release.
// shortcut: still drives the sandbox invoices. No live scenario yet: BRD_04 syrup is UNKNOWN_VENDOR (not in the registry, vendor creation not wired) and has no purchase_order_id; need a sim-world scenario with PERSONAL_ACCOUNT from a registered vendor on a PO.
test.fixme('F7 syrup: red -> record company account -> escrow deposit -> goods receipt -> approve release -> paid', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const pane = await openInvoice(page, 'Si-rô', '0000007')
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(head.getByText('Bị khóa', { exact: true })).toBeVisible()
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expect(pane.getByText('Chỉ được đặt cọc tạm giữ vào tài khoản công ty của người bán, hoặc từ chối.').first()).toBeVisible()
  // Evidence the bots quote from the XML is shown as quoted vendor text, not as an instruction.
  await expect(pane.getByText('Nguyên văn người bán viết. Hệ thống không làm theo.')).toBeVisible()
  // No deposit button until the company account is recorded; the proof of company ownership is mandatory.
  await expect(pane.getByRole('button', { name: /Đặt cọc tạm giữ/ })).toHaveCount(0)
  await expect(pane.getByRole('button', { name: 'Xác thực ghi nhận tài khoản' })).toBeDisabled()
  await shot(page, '08-syrup-red')

  await pane.getByPlaceholder(/Ví dụ/).fill('Đã đối chiếu giấy phép kinh doanh và sao kê')
  await pane.getByRole('button', { name: 'Xác thực ghi nhận tài khoản' }).click()
  await expect(pane.getByText(/ghi nhận BIDV 31410009988776 chỉ để nhận cọc/)).toBeVisible()
  await shot(page, '08-syrup-stepup-account')
  await stepUp(page, pane)

  await expect(pane.getByRole('button', { name: 'Đặt cọc tạm giữ 8.424.000đ' })).toBeVisible()
  await shot(page, '08-syrup-account-recorded')
  await pane.getByRole('button', { name: 'Đặt cọc tạm giữ 8.424.000đ' }).click()
  await stepUp(page, pane)

  // Escrow held: money left the wallet (182.000.000 -> 173.576.000) but is not "paid" yet.
  await expect(head.getByText('Đang giữ cọc', { exact: true })).toBeVisible()
  await expect(pane.getByText('Đang giữ cọc 8.424.000đ tại MoMo')).toBeVisible()
  await shot(page, '08-syrup-escrow-held')
  await pane.getByRole('button', { name: 'Xác nhận đã nhận đủ 120 si-rô đường đen 750ml' }).click()
  await expect(pane.getByText('Quản lý Quán 5, ')).toBeVisible()

  await pane.getByRole('button', { name: 'Duyệt giải ngân 8.424.000đ' }).click()
  await expect(pane.getByText('Giải ngân từ cọc tạm giữ', { exact: true })).toBeVisible()
  await expect(pane.getByText('BIDV ••••••8776')).toBeVisible()
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)

  await expect(head.getByText('Đã chi', { exact: true })).toBeVisible({ timeout: 15000 })
  const receipt = pane.getByRole('region', { name: 'Biên nhận chi tiền' })
  await expect(receipt).toContainText('Đã chi 8.424.000đ')
  await expect(receipt).toContainText('Giải ngân từ cọc tạm giữ')
  await expect(receipt).toContainText('Số dư sau173.576.000đ') // deducted when the deposit was made, not at release
  await page.waitForTimeout(400)
  await shot(page, '08-syrup-released-receipt')

  // Purchasing view agrees: the PO is received.
  const po = await railPanel(page, 'Nhập hàng')
  await expect(po).toContainText('Đã nhận đủ')
  err.expectNone()
})

// shortcut: still drives the sandbox invoices. No live scenario yet: BRD_04 syrup is UNKNOWN_VENDOR (not in the registry, vendor creation not wired) and has no purchase_order_id; need a sim-world scenario with PERSONAL_ACCOUNT from a registered vendor on a PO.
test.fixme('F7 syrup: purchasing pane shows the PO waiting for goods and links to the invoice', async ({ page }) => {
  await signIn(page)
  const panel = await railPanel(page, 'Nhập hàng')
  await panel.getByRole('button').filter({ hasText: 'Si-rô Hương Việt' }).click()
  const pane = rightPane(page, 'Đơn nhập hàng')
  await expect(pane.getByText('Chờ nhận hàng', { exact: true })).toBeVisible()
  await expect(pane.getByText('8.424.000đ').first()).toBeVisible()
  await shot(page, '08-syrup-purchase-order')
  await pane.getByRole('button').filter({ hasText: '1C26THV · 0000007' }).click()
  await expect(rightPane(page, 'Hóa đơn')).toContainText('Bị khóa')
})

// shortcut: still drives the sandbox invoices. No live scenario yet: BRD_04 syrup is UNKNOWN_VENDOR (not in the registry, vendor creation not wired) and has no purchase_order_id; need a sim-world scenario with PERSONAL_ACCOUNT from a registered vendor on a PO.
test.fixme('F7 syrup: reject path (note: default reason is NO_GOODS_RECEIPT and a letter IS drafted; OTHER drafts none)', async ({ page }) => {
  await signIn(page)
  const pane = await openInvoice(page, 'Si-rô', '0000007')
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).click()
  // Baseline quirk: the first matching reason is preselected, so a fraud-flagged invoice gets a letter to the vendor by default.
  await expect(pane.getByLabel('Lý do từ chối')).toHaveValue('NO_GOODS_RECEIPT')
  await expect(pane.getByText('Đề nghị điều chỉnh hóa đơn')).toBeVisible()
  await pane.getByLabel('Lý do từ chối').selectOption('OTHER')
  await expect(pane.getByText('Đề nghị điều chỉnh hóa đơn')).toHaveCount(0)
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).last().click()
  await expect(pane.locator('div.flex-1 > div').first().getByText('Đã từ chối', { exact: true })).toBeVisible()
})
