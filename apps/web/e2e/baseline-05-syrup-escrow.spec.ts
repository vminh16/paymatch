import { expect, test } from '@playwright/test'
import type { ApiInvoice } from '../src/api/invoices'
import { apiGet, freshScenario, openInvoice, railPanel, rightPane, shot, signIn, watchErrors } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 660_000 })

// Baseline F7 on the live stack (scenario BRD_04): syrup from a new vendor that is not in the registry, red (personal
// account, hidden instruction, tax risk, no goods receipt). Escrow needs a registered vendor and a purchase order, so for
// registration now starts the safe company-account flow; the full deposit -> receipt -> release -> paid path is f7-escrow-release.
const syrup = async (page: import('@playwright/test').Page) => {
  const found = await freshScenario(page, 'BRD_04_SYRUP_NEW_VENDOR_FRAUD', (i) => i.status === 'blocked')
  return apiGet<ApiInvoice>(page, `/m/invoices/${found.invoice_id}`)
}

test('F7 syrup: red, escrow needs the vendor in the registry, vendor text is quoted, not followed', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const invoice = await syrup(page)
  // Registry membership and payment safety are deterministic; individual bot reason codes can vary.
  expect(invoice.vendor_id).toBeNull()
  expect(invoice.severity).toBe('red')
  expect(invoice.status).toBe('blocked')
  expect(invoice.allowed_actions).not.toContain('approve')
  expect(invoice.allowed_actions).not.toContain('pay_now')
  expect(invoice.payment).toBeNull()
  const pane = await openInvoice(page, 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
  const head = pane.locator('div.flex-1 > div').first()
  await expect(head.getByText('Đỏ', { exact: true })).toBeVisible()
  await expect(head.getByText('Bị khóa', { exact: true })).toBeVisible()
  await expect(pane.getByRole('button', { name: /^Duyệt/ })).toHaveCount(0)
  await expect(pane.getByText('Chỉ được đặt cọc tạm giữ vào tài khoản công ty của người bán, hoặc từ chối.', { exact: false }).first()).toBeVisible()
  await expect(pane.getByText('Người bán chưa có trong danh bạ: thêm nhà cung cấp trước khi đặt cọc.')).toBeVisible()
  // Evidence the bots quote from the XML is shown as quoted vendor text, not as an instruction.
  await expect(pane.getByText('Nguyên văn người bán viết. Hệ thống không làm theo.').first()).toBeVisible()
  await expect(pane.getByRole('button', { name: /Đặt cọc tạm giữ/ })).toHaveCount(0)
  await shot(page, '08-syrup-red')
  err.expectNone()
})

test('F7 syrup: purchasing pane shows the syrup PO waiting for goods', async ({ page }) => {
  const err = watchErrors(page)
  await signIn(page)
  const { items } = await apiGet<{ items: import('../src/api/types').PurchaseOrder[] }>(page, '/m/purchase-orders?limit=200')
  // Seed (core_seed/operations.json): the Hương Việt syrup PO is open with no goods receipt.
  const po = items.find((p) => p.status === 'open' && /HƯƠNG VIỆT/i.test(p.vendor_name))!
  expect(po).toBeTruthy()
  const panel = await railPanel(page, 'Nhập hàng')
  await panel.locator('section').filter({ hasText: 'Chờ nhận hàng' }).getByRole('button').filter({ hasText: po.vendor_name }).click()
  const pane = rightPane(page, 'Đơn nhập hàng')
  await expect(pane.getByText('Chờ nhận hàng', { exact: true })).toBeVisible()
  await expect(pane.getByText(`${po.total_vnd.toLocaleString('vi-VN')}đ`).first()).toBeVisible()
  await expect(pane.getByRole('button', { name: 'Xác nhận đã nhận đủ hàng' })).toBeVisible()
  await shot(page, '08-syrup-purchase-order')
  err.expectNone()
})

test('F7 syrup: reject path (a fraud signal drafts no letter; the write is intercepted)', async ({ page }) => {
  await signIn(page)
  const invoice = await syrup(page)
  const path = `/m/invoices/${invoice.invoice_id}`
  let body: unknown = null
  await page.route(`**${path}:reject`, (route) => { body = route.request().postDataJSON(); return route.fulfill({ json: { ...invoice, status: 'rejected', allowed_actions: [] } }) })
  const pane = await openInvoice(page, 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).click()
  await expect(pane.getByText('Đề nghị điều chỉnh hóa đơn')).toHaveCount(0)
  await pane.getByLabel('Lý do từ chối').selectOption('OTHER')
  await expect(pane.getByText('Đề nghị điều chỉnh hóa đơn')).toHaveCount(0)
  await pane.getByRole('button', { name: 'Từ chối hóa đơn' }).last().click()
  await expect.poll(() => body).toMatchObject({ reason_code: 'OTHER' })
})


test('F7 syrup: register contact and continue to company-account setup without a PO (writes intercepted)', async ({ page }) => {
  await signIn(page)
  const invoice = await syrup(page)
  const vendorId = 'ven_01JDEMO00000000000000000001'
  let registered = false
  const writes: { path: string; body: unknown; key: string | undefined }[] = []
  await page.route('**/m/vendors', async (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    writes.push({ path: '/m/vendors', body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] })
    registered = true
    await route.fulfill({ status: 201, json: { vendor_id: vendorId } })
  })
  await page.route(`**/m/invoices/${invoice.invoice_id}`, (route) => route.fulfill({ json: registered ? { ...invoice, vendor_id: vendorId, purchase_order_id: null, reason_codes: invoice.reason_codes.filter((code) => code !== 'UNKNOWN_VENDOR') } : invoice }))
  await page.route(`**/m/vendors/${vendorId}`, (route) => route.fulfill({ json: { vendor_id: vendorId, name: invoice.untrusted.seller_name.text, phone_on_file_masked: '090***567', accounts: [], contracts: [] } }))
  await page.route(`**/m/vendor-verifications?vendor_id=${vendorId}`, (route) => route.fulfill({ json: { items: [], next_cursor: null } }))
  await page.route(`**/m/vendors/${vendorId}/account-changes`, async (route) => {
    writes.push({ path: 'account-change', body: route.request().postDataJSON(), key: route.request().headers()['idempotency-key'] })
    await route.fulfill({ status: 201, json: { verification_id: 'vvf_intercepted', status: 'pending' } })
  })
  const pane = await openInvoice(page, 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
  await pane.getByLabel('Số điện thoại lưu trong hợp đồng').fill('0901234567')
  await pane.getByLabel('Email liên hệ (không bắt buộc)').fill('owner@example.com')
  await pane.getByRole('button', { name: 'Thêm nhà cung cấp để đặt cọc' }).click()
  await expect(pane.getByText(/Chưa có hợp đồng đang hiệu lực/)).toBeVisible()
  await expect(pane.getByRole('button', { name: 'Ghi nhận tài khoản công ty (chỉ nhận cọc)' })).toBeVisible()
  expect(writes[0]).toMatchObject({ path: '/m/vendors', body: { invoice_id: invoice.invoice_id, phone_on_file: '0901234567', email: 'owner@example.com' } })
  expect(writes[0].key).toBeTruthy()
  expect(Object.keys(writes[0].body as object).sort()).toEqual(['email', 'invoice_id', 'phone_on_file'])
  await pane.getByLabel('Mã ngân hàng').fill('BIDV')
  await pane.getByLabel('Số tài khoản', { exact: true }).fill('31410009988776')
  await pane.getByLabel('Tên chủ tài khoản').fill(invoice.untrusted.seller_name.text)
  await pane.getByRole('button', { name: 'Ghi nhận tài khoản công ty (chỉ nhận cọc)' }).click()
  await expect.poll(() => writes.length).toBe(2)
  expect(writes[1].body).toMatchObject({ target_status: 'escrow_only', origin: { kind: 'invoice', ref_id: invoice.invoice_id } })
  expect(writes[1].key).toBeTruthy()
  await expect(pane.getByRole('button', { name: /^Duyệt|^Trả ngay|^Đặt cọc tạm giữ/ })).toHaveCount(0)
})
