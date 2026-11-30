import { expect, test } from '@playwright/test'
import type { InvoiceTraceData } from '../src/api/invoice-trace'
import { apiGet, openInvoice, scenario, signIn } from './baseline-helpers'

for (const role of ['owner', 'accountant', 'manager'] as const) {
  test(`invoice trace from merchant records with inline evidence: ${role}`, async ({ page }) => {
    // Authentication is allowed; every subsequent business write is intercepted.
    await page.route('**/m/**', route => route.request().method() === 'GET' || new URL(route.request().url()).pathname === '/m/auth/session'
      ? route.continue()
      : route.fulfill({ status: 403, contentType: 'application/json', body: JSON.stringify({ detail: 'Kiểm thử chỉ đọc dữ liệu.' }) }))
    test.setTimeout(660_000)
    await signIn(page, role)
    // Sending is a sim-world call, not a merchant write; this spec's own template lands in the kitchen every role can see.
    const [invoice] = await scenario(page, 'TAX_PORTAL_CANCELLED')
    expect(invoice, 'the invoice this test sent').toBeTruthy()
    const history = await apiGet<InvoiceTraceData>(page, `/m/invoices/${invoice.invoice_id}/trace`)
    let failRead = true
    await page.route(`**/m/invoices/${invoice.invoice_id}/trace`, route => failRead
      ? route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Không tải được truy vết hóa đơn.' }) })
      : route.continue())
    const pane = await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number || null, invoice.invoice_id)
    await pane.getByRole('button', { name: /^Truy vết/ }).click()
    await expect(pane.getByRole('alert').filter({ hasText: 'Không tải được truy vết' })).toBeVisible()
    failRead = false
    await pane.getByRole('button', { name: 'Thử tải lại truy vết' }).click()
    await expect(pane.getByRole('button', { name: `Truy vết (${history.items.length} bước)` })).toBeVisible()
    for (const step of history.items) {
      await expect(pane.getByText(step.description, { exact: true }).first()).toBeVisible()
    }
    if (history.items.length) {
      await pane.getByText('Xem bằng chứng', { exact: true }).first().click()
      await expect(pane.getByText(history.items[0].evidence.source, { exact: true }).first()).toBeVisible()
      await expect(pane.getByText(history.items[0].evidence.document, { exact: true }).first()).toBeVisible()
    }
    for (const width of [900, 1280, 1920]) {
      await page.setViewportSize({ width, height: 1080 })
      await expect(pane).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    }
    await expect(pane).not.toContainText(/NON_XML_SOURCE|UPSTREAM_UNAVAILABLE|<\/?[A-Za-z_][^>]*>|\b(?:inv|job|usr|tcl)_[0-9A-HJKMNP-TV-Z]{26}\b/)
  })
}
