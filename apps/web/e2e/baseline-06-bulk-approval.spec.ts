import type { ApprovalQueue, BatchPreview, Mandate } from '../src/api/operations'
import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { EXCLUDED } from '../src/labels'
import { apiGet, signMandateMode, openApprovalPreview, openInvoice, openPendingInvoice, railPanel, resetDemo, rightPane, scenario, shot, signIn, stepUp } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 1_320_000 })

test('cancel a scheduled payment sends the invoice back to the queue', async ({ page }) => {
  await signIn(page)
  // Own the clock, daily budget and mandate even when another spec left auto-pay off.
  await resetDemo(page)
  await page.reload()
  // The seeded mandate after reset is already auto-pay; saving an unchanged rule is disabled, so sign only when needed.
  if ((await apiGet<Mandate>(page, '/m/mandate')).mode !== 'auto_pay') await signMandateMode(page, 'auto_pay')
  expect((await apiGet<Mandate>(page, '/m/mandate')).mode).toBe('auto_pay')
  // The analysis command includes the morning batch. EVN may already be settled (Treasury can propose today).
  // Cancellation is a read/intercept test: select an actual future schedule, without changing another spec's invoice.
  await scenario(page, 'EDGE_XML_EVN_EMPTY_DGIA')
  const { today } = await apiGet<{ today: string }>(page, '/m/business-clock')
  let scheduled: ApiInvoiceSummary | undefined
  await expect.poll(async () => {
    const { items } = await apiGet<{ items: ApiInvoiceSummary[] }>(page, '/m/invoices?status=scheduled&severity=green&limit=200')
    scheduled = items.find((i) => i.scheduled_for && i.scheduled_for > today)
    return !!scheduled
  }, { timeout: Number(process.env.E2E_PAYMENT_TIMEOUT_MS ?? 600_000), intervals: [2_000, 5_000], message: 'the analysed morning batch has a green future scheduled payment to cancel' }).toBe(true)
  const path = `/m/invoices/${scheduled!.invoice_id}`
  const invoice = await apiGet<ApiInvoice>(page, path)
  expect(invoice.status).toBe('scheduled')
  expect(invoice.severity).toBe('green')
  expect(invoice.approval).toMatchObject({ method: 'mandate', status: 'active' })
  expect(invoice.payment?.status).not.toBe('settled')
  expect(invoice.allowed_actions, 'the scheduled bill can be cancelled').toContain('cancel_payment')
  const pane = await openInvoice(page, invoice.vendor_name ?? 'Người bán chưa có trong danh bạ', invoice.number, invoice.invoice_id)
  // Reads keep the real invoice until the owner cancels, so a refetch never hides the button before the click.
  let cancelled = false
  await page.route(`**${path}:cancel-payment`, (route) => { cancelled = true; return route.fulfill({ json: { ...invoice, status: 'pending_approval' } }) })
  await page.route(`**${path}`, (route) => cancelled ? route.fulfill({ json: { ...invoice, status: 'pending_approval', allowed_actions: [] } }) : route.continue())
  await pane.getByRole('button', { name: 'Hủy lịch trả' }).click()
  await expect(pane.getByText('Chờ duyệt', { exact: true })).toBeVisible()
  await shot(page, '09-schedule-cancelled')
})

// Green invoices wait for approval only when auto-pay is off: sign "ask first" through the real mandate screen with OTP
// before these tests. Earlier cases may already have spent the day's auto-pay budget.
test.describe('with auto-pay off', () => {
  let original: Mandate['mode'] | undefined
  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage({ baseURL: test.info().project.use.baseURL, viewport: { width: 1440, height: 900 } })
    await signIn(page)
    await resetDemo(page)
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
    // Under "ask first" clean invoices wait for approval without consuming the daily auto-pay budget.
    // Use the separate tax-portal review case to exercise exclusion regardless of that budget.
    const scenarios = [
      ...await scenario(page, 'EDGE_NON_XML_PDF_SMALL'),
      ...await scenario(page, 'EDGE_BULK_OVER_DAILY'),
      ...await scenario(page, 'EDGE_XML_C_EMPTY_MCCQT'),
    ]
    const mine = new Set(scenarios.map((i) => i.invoice_id))
    const queue = await apiGet<ApprovalQueue>(page, '/m/approval-queue')
    const outcomes = scenarios.map((invoice) => `${invoice.number}: ${invoice.status}/${invoice.severity} (${invoice.reason_codes.join(', ')})`).join('; ')
    expect(queue.groups.some((g) => g.bulk_approvable_count > 0), `the live queue has a bulk-approvable invoice. ${outcomes}`).toBe(true)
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
    // Judge only the invoices this spec sent; other lines in the live queue are not this test's data.
    const own = preview.items.filter((i) => mine.has(i.invoice_id))
    expect(own.some((i) => i.eligible), `one of this spec's invoices is eligible. ${outcomes}`).toBe(true)
    const excluded = own.find((i) => !i.eligible && i.excluded_reason)
    expect(excluded, `one of this spec's invoices is excluded with its reason. ${outcomes}`).toBeTruthy()
    const excludedInvoice = scenarios.find((invoice) => invoice.invoice_id === excluded!.invoice_id)!
    const excludedSection = pane.locator('section').filter({ has: page.getByRole('heading', { name: 'Không đưa vào lô này', exact: true }) })
    const excludedRow = excludedSection.getByRole('listitem').filter({ hasText: `${excludedInvoice.symbol} / ${excludedInvoice.number}` })
    await expect(excludedRow.getByText(EXCLUDED[excluded!.excluded_reason!], { exact: true })).toBeVisible()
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
