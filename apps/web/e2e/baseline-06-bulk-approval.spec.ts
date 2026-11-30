import type { ApprovalQueue, BatchPreview } from '../src/api/operations'
import { expect, test } from '@playwright/test'
import type { ApiInvoice, ApiInvoiceSummary } from '../src/api/invoices'
import { apiGet, openApprovalPreview, openInvoice, openPendingInvoice, railPanel, rightPane, shot, signIn, stepUp } from './baseline-helpers'

test.use({ video: 'on' })
test.describe.configure({ timeout: 120_000 })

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
  const queue = await apiGet<ApprovalQueue>(page, '/m/approval-queue')
  test.skip(!queue.groups.some((g) => g.bulk_approvable_count > 0), 'The live queue has no bulk-approvable invoices.')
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
  test.skip(count === 0, 'Eligibility changed between the queue and preview; no batch can be approved.')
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
  const { pane, path, preview } = await openPendingInvoice(page, 'approve', 'green')
  const invoice = await apiGet<ApiInvoice>(page, path)
  await page.route(`**${path}:approve`, (route) => route.fulfill({ status: 200, json: { approval: {}, invoice: { ...invoice, status: 'approved' } } }))
  await page.route(`**${path}`, (route) => route.fulfill({ json: { ...invoice, status: 'approved', allowed_actions: [] } }))
  await openApprovalPreview(pane, preview!)
  await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
  await stepUp(page, pane)
  await expect(pane.getByText('Đã duyệt', { exact: true }).first()).toBeVisible()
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
  test.skip(true, 'No scheduled invoice allows cancel_payment in the live tenant.')
})
