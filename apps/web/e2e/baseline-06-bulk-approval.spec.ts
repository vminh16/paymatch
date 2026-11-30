import type { ApprovalQueue, BatchPreview, Mandate } from '../src/api/operations'
import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { apiGet, signMandateMode, openApprovalPreview, openInvoice, openPendingInvoice, railPanel, rightPane, scenario, shot, signIn, stepUp } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 660_000 })

// Green invoices wait for approval only when auto-pay is off: sign "ask first" through the real mandate screen with OTP
// before these tests, so they do not depend on the live agent, and sign the original mode back afterwards.
test.describe('with auto-pay off', () => {
  let original: Mandate['mode'] | undefined
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage({ baseURL: test.info().project.use.baseURL, viewport: { width: 1440, height: 900 } })
    await signIn(page)
    original = (await apiGet<Mandate>(page, '/m/mandate')).mode
    await signMandateMode(page, 'ask_first')
    await page.close()
  })
  test.afterAll(async ({ browser }) => {
    const page = await browser.newPage({ baseURL: test.info().project.use.baseURL, viewport: { width: 1440, height: 900 } })
    await signIn(page)
    if (original && original !== 'ask_first') await signMandateMode(page, original)
    await page.close()
  })

  test('bulk approval uses the live queue and preview; batch creation is intercepted', async ({ page }) => {
    await page.route('**/m/mandates', (route) => route.fulfill({ status: 500, json: { code: 'UNEXPECTED_WRITE' } }))
    await page.route('**/m/auto-pay-suspensions/*:lift', (route) => route.fulfill({ status: 500, json: { code: 'UNEXPECTED_WRITE' } }))
    let preview: BatchPreview | undefined
    await page.route('**/m/approval-batches', async (route) => {
      expect(route.request().method()).toBe('POST')
      expect(route.request().postDataJSON()).toEqual({ preview_id: preview!.preview_id, auth_proof: expect.any(String) })
      expect(route.request().headers()['idempotency-key']).toBeTruthy()
      await route.fulfill({ status: 201, json: {
        batch_id: 'batch_e2e_intercepted', preview_id: preview!.preview_id, mandate_version: preview!.mandate_version,
        created_by: 'owner_e2e', created_at: new Date().toISOString(), items: preview!.items.map((i) => ({
          invoice_id: i.invoice_id, intent_hash: i.intent_hash, result: i.eligible ? 'approved' : 'excluded',
          excluded_reason: i.excluded_reason, approval_id: i.eligible ? `approval_${i.invoice_id}` : null,
        })),
      } })
    })
    await signIn(page)
    // The mandate's bulk rule covers a PDF invoice under 2 million (EDGE_NON_XML_PDF_SMALL); under "ask first" the
    // same-day green invoices wait too, and the yellow one over the daily cap is excluded with its reason.
    await scenario(page, 'EDGE_NON_XML_PDF_SMALL')
    await scenario(page, 'EDGE_BULK_OVER_DAILY')
    const queue = await apiGet<ApprovalQueue>(page, '/m/approval-queue')
    expect(queue.groups.some((g) => g.bulk_approvable_count > 0), 'the live queue has a bulk-approvable invoice').toBe(true)
    const sidebar = await railPanel(page, 'Hàng chờ duyệt')
    await sidebar.getByRole('button', { name: 'Mở hàng chờ duyệt' }).click()
    const qpane = rightPane(page, 'Hàng chờ duyệt')
    const waiting = page.waitForResponse((r) => new URL(r.url()).pathname === '/m/approval-batches:preview')
    await qpane.getByRole('button', { name: /Xem trước duyệt hàng loạt/ }).click()
    const response = await waiting
    expect(response.status()).toBe(201)
    preview = await response.json() as BatchPreview
    const pendingIds = [...new Set(queue.groups.flatMap((g) => g.invoices.filter((i) => i.status === 'pending_approval').map((i) => i.invoice_id)))].slice(0, 200)
    expect(response.request().postDataJSON()).toEqual({ invoice_ids: pendingIds })
    const pane = rightPane(page, 'Duyệt hàng loạt')
    await expect(pane.getByText(`Được duyệt một lần · quy tắc chi tiền v${preview.mandate_version}`)).toBeVisible()
    await expect(pane.getByText(/Hết hạn:/)).toBeVisible()
    const count = preview.items.filter((i) => i.eligible).length
    expect(count, 'eligible invoices in the preview').toBeGreaterThan(0)
    const excluded = preview.items.find((i) => !i.eligible)
    expect(excluded?.excluded_reason, 'at least one excluded line with its reason').toBeTruthy()
    await expect(pane.getByText('Không đưa vào lô này')).toBeVisible()
    await shot(page, '09-bulk-preview')
    await pane.getByRole('button', { name: /Xác thực và duyệt/ }).click()
    await stepUp(page, pane)
    await expect(pane.getByRole('status')).toHaveText(`Đã duyệt ${count} khoản trong một lần xác thực`)
    await expect(pane.getByText('Đã duyệt', { exact: true })).toHaveCount(count)
    await expect(pane.getByText(/chưa xác nhận đã chi tiền/)).toBeVisible()
    await shot(page, '09-bulk-result')
  })

  test('one-tap approve of a clean invoice', async ({ page }) => {
    await signIn(page)
    const { pane, path, preview } = await openPendingInvoice(page, 'EDGE_BULK_OVER_DAILY', 'approve', 'green')
    const invoice = await apiGet<ApiInvoice>(page, path)
    await page.route(`**${path}:approve`, (route) => route.fulfill({ status: 200, json: { approval: {}, invoice: { ...invoice, status: 'approved' } } }))
    await page.route(`**${path}`, (route) => route.fulfill({ json: { ...invoice, status: 'approved', allowed_actions: [] } }))
    await openApprovalPreview(pane, preview!)
    await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
    await stepUp(page, pane)
    await expect(pane.getByText('Đã duyệt', { exact: true }).first()).toBeVisible()
    await shot(page, '09-single-green-approved')
  })
})

test('cancel a scheduled payment sends the invoice back to the queue', async ({ page }) => {
  await signIn(page)
  // The green electricity bill (bill pay) is scheduled by the mandate for its due date; the cancel write is intercepted.
  const [bill] = await scenario(page, 'EDGE_XML_EVN_EMPTY_DGIA')
  await expect.poll(async () => (await apiGet<ApiInvoice>(page, `/m/invoices/${bill.invoice_id}`)).status, { timeout: 120_000, message: `EDGE_XML_EVN_EMPTY_DGIA is scheduled; the live agent produced ${bill.status}/${bill.severity}` }).toBe('scheduled')
  let cursor: string | null = null
  do {
    const query: string = `status=scheduled&limit=200${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    const { items, next_cursor } = await apiGet<{ items: ApiInvoiceSummary[]; next_cursor: string | null }>(page, `/m/invoices?${query}`)
    for (const item of items) {
      const path = `/m/invoices/${item.invoice_id}`
      const invoice = await apiGet<ApiInvoice>(page, path)
      if (invoice.status !== 'scheduled' || !invoice.allowed_actions.includes('cancel_payment')) continue

      const pane = await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
      await page.route(`**${path}:cancel-payment`, (route) => route.fulfill({ json: { ...invoice, status: 'pending_approval' } }))
      await page.route(`**${path}`, (route) => route.fulfill({ json: { ...invoice, status: 'pending_approval', allowed_actions: [] } }))
      await pane.getByRole('button', { name: 'Hủy lịch trả' }).click()
      await expect(pane.getByText('Chờ duyệt', { exact: true })).toBeVisible()
      await shot(page, '09-schedule-cancelled')
      return
    }
    cursor = next_cursor
  } while (cursor)
  throw new Error('No scheduled invoice allows cancel_payment in the live tenant.')
})
