import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { apiGet, openApprovalPreview, openInvoice, openPendingInvoice, railPanel, rightPane, shot, signIn, stepUp, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

// shortcut: still drives the sandbox invoices; restore against the merchant API at wiring step 9.
test.fixme('bulk approval: 3 small invoices in one step-up, others excluded with a reason', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const queue = await railPanel(page, 'Hàng chờ duyệt')
  await queue.getByRole('button', { name: /Mở hàng chờ/ }).click()
  const qpane = rightPane(page, 'Hàng chờ duyệt')
  await expect(qpane.getByRole('button', { name: 'Duyệt hàng loạt 3 khoản nhỏ' })).toBeVisible()
  await shot(page, '09-queue-pane')
  await qpane.getByRole('button', { name: 'Duyệt hàng loạt 3 khoản nhỏ' }).click()

  const pane = rightPane(page, 'Duyệt hàng loạt')
  await expect(pane.getByText('Được duyệt một lần · quy tắc chi tiền v3')).toBeVisible()
  await expect(pane.getByText('Không đưa vào lô này')).toBeVisible()
  await expect(pane.getByText('Lý do này phải duyệt từng khoản')).toHaveCount(2) // cups (yellow) and water (yellow)
  const confirm = pane.getByRole('button', { name: 'Xác thực và duyệt 3 khoản · 4.653.700đ' }) // 2.203.200 + 850.500 + 1.600.000
  await expect(confirm).toBeVisible()
  await shot(page, '09-bulk-preview')
  await confirm.click()
  await expect(pane.getByText(/tổng 4\.653\.700đ/)).toBeVisible()
  await shot(page, '09-bulk-stepup')
  await stepUp(page, pane)

  await expect(pane.getByText('Đã duyệt 3 khoản trong một lần xác thực')).toBeVisible()
  await expect(pane.getByText('Đã duyệt', { exact: true })).toHaveCount(3)
  await shot(page, '09-bulk-result')

  // Each invoice has its own approval and is now scheduled (due dates are in the future); queue shrinks 7 -> 4.
  const list = await railPanel(page, 'Hóa đơn')
  for (const [vendor, no] of [['Văn phòng phẩm Hồng Hà', '0000502'], ['Văn phòng phẩm Hồng Hà', '0000215'], ['Đá viên Tinh Khiết', '0000930']]) {
    await expect(list.getByRole('button').filter({ hasText: vendor }).filter({ hasText: `${no} · Đã xếp lịch` })).toBeVisible()
  }
  await expect(page.getByRole('navigation', { name: 'Điều hướng chính' }).getByRole('button', { name: 'Hàng chờ duyệt' })).toContainText('4')
  err.expectNone()
})

test('one-tap approve of a clean invoice', async ({ page }) => {
  await signIn(page)
  const { pane, path, preview } = await openPendingInvoice(page, 'approve', 'green')
  await openApprovalPreview(pane, preview!)
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status)
    .toMatch(/^(approved|scheduled|paying|paid)$/)
  await shot(page, '09-single-green-approved')
})

test('cancel a scheduled payment sends the invoice back to the queue', async ({ page }) => {
  await signIn(page)
  let cursor: string | null = null
  do {
    const query: string = `status=scheduled&limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    const { items, next_cursor } = await apiGet<{ items: ApiInvoiceSummary[]; next_cursor: string | null }>(page, `/m/invoices?${query}`)
    for (const item of items) {
      const path = `/m/invoices/${item.invoice_id}`
      const invoice = await apiGet<ApiInvoice>(page, path)
      if (invoice.status !== 'scheduled' || !invoice.allowed_actions.includes('cancel_payment')) continue

      const pane = await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number)
      await pane.getByRole('button', { name: 'Hủy lịch trả' }).click()
      await expect.poll(async () => (await apiGet<ApiInvoice>(page, path)).status).toBe('pending_approval')
      await expect(pane.getByText('Chờ duyệt', { exact: true })).toBeVisible()
      await shot(page, '09-schedule-cancelled')
      return
    }
    cursor = next_cursor
  } while (cursor)
  test.skip(true, 'No scheduled invoice allows cancel_payment in the live tenant.')
})
