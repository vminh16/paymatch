import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { ConversationAnalysis } from '../src/api/analysis'
import type { ApprovalPreview } from '../src/api/decisions'
import type { ApiInvoice } from '../src/api/invoices'
import { apiGet, openApprovalPreview, openInvoice, railPanel, rightPane, signIn, signMandateMode, stepUp, watchErrors } from './baseline-helpers'

// Explicit opt-in to a running live worker; normal CI/replay runs never wait for an absent LLM.
test.skip(process.env.E2E_LIVE_AGENT !== '1', 'Requires live agent; set E2E_LIVE_AGENT=1 on the demo stack')
test('T18: ask, explicitly start, watch one batch stream, reload and act on real results', async ({ page }) => {
  test.setTimeout(900_000)
  const errors = watchErrors(page)
  await signIn(page)
  const inbox = await railPanel(page, 'Hóa đơn')
  await expect(inbox.getByRole('button', { name: /Chưa phân tích$/ }).first()).toBeVisible()
  await signMandateMode(page, 'ask_first')
  await rightPane(page, 'Quy tắc chi tiền').getByRole('button', { name: 'Đóng' }).click()
  const jwt = await page.evaluate(() => JSON.parse(sessionStorage.getItem('paymatch.session')!).session_jwt as string)
  const headers = { Authorization: `Bearer ${jwt}`, 'Idempotency-Key': randomUUID() }
  // A fresh document avoids another spec owning its result; collection mode is the demo default.
  const number = String(Date.now()).slice(-8)
  const xml = (await readFile(new URL('../src/demo/samples/1C26TSV_00005511.xml', import.meta.url), 'utf8'))
    .replace('<SHDon>00005511</SHDon>', `<SHDon>${number}</SHDon>`)
  const upload = await page.request.post('/m/invoices:upload', { headers, multipart: {
    file: { name: `day-${number}.xml`, mimeType: 'application/xml', buffer: Buffer.from(xml) },
  } })
  expect(upload.status()).toBe(202)
  const invoiceId = (await upload.json()).invoice_id as string
  const collected = await apiGet<{ status: string }>(page, `/m/invoices/${invoiceId}`)
  expect(collected.status, 'T18 must run with the tenant in collection mode').toBe('new')
  await page.getByRole('textbox', { name: 'Nhắn Kế toán trưởng' }).fill('Hôm nay có gì?')
  await page.getByRole('button', { name: 'Gửi', exact: true }).click()
  const proposal = page.getByRole('region', { name: 'Đề xuất phân tích' })
  await expect(proposal.getByText(/chưa phân tích/)).toBeVisible()
  expect((await apiGet<{ status: string }>(page, `/m/invoices/${invoiceId}`)).status).toBe('new')
  const events: string[] = []
  page.on('request', (request) => { if (/\/analysis\/events$/.test(request.url())) events.push(request.url()) })
  const started = page.waitForResponse((response) => /\/analysis$/.test(response.url()) && response.request().method() === 'POST')
  await proposal.getByRole('button', { name: /^Phân tích \d+ hóa đơn mới$/ }).click()
  const response = await started
  expect(response.status()).toBe(202)
  const batch = await response.json()
  expect(batch.rows.some((row: { invoice_id: string }) => row.invoice_id === invoiceId)).toBe(true)
  const card = page.getByRole('region', { name: 'Lô phân tích' }).last()
  await expect(card.getByText(new RegExp(`/${batch.total_count} xong`))).toBeVisible()
  await expect.poll(() => events.length).toBe(1)
  await page.reload()
  const restored = page.getByRole('region', { name: 'Lô phân tích' }).last()
  await expect(restored.getByText(new RegExp(`/${batch.total_count} xong`))).toBeVisible()
  // Verify membership through the server after reload, then wait for the real jobs, not a fabricated colour.
  const path = new URL(response.url()).pathname
  await expect.poll(async () => {
    const state = await apiGet<ConversationAnalysis>(page, path)
    const stored = state.batches.find((b) => b.batch_id === batch.batch_id)!
    expect(stored.rows.map((r) => r.invoice_id)).toEqual(batch.rows.map((r: { invoice_id: string }) => r.invoice_id))
    return stored.completed_count
  }, { timeout: 750_000, intervals: [3_000, 5_000] }).toBe(batch.total_count)
  await expect(restored.getByText(`${batch.total_count}/${batch.total_count} xong · 100%`)).toBeVisible()
  const state = await apiGet<ConversationAnalysis>(page, path)
  const stored = state.batches.find((b) => b.batch_id === batch.batch_id)!
  const row = stored.rows.find((r) => r.invoice_id === invoiceId)!
  // The chat card only shows progress and counts; every invoice is listed in the side pane.
  await restored.getByRole('button', { name: 'Xem chi tiết từng hóa đơn' }).click()
  await rightPane(page, 'Kết quả kiểm hóa đơn').getByRole('button').filter({ hasText: row.vendor_name }).first().click()
  const detail = rightPane(page, 'Hóa đơn')
  await detail.getByRole('button', { name: /^Truy vết/ }).click()
  await detail.getByText('Xem bằng chứng', { exact: true }).first().click()
  await detail.locator(':scope > header').getByRole('button', { name: 'Đóng' }).click()

  await test.step('the owner approves a clean bank transfer and sees a settled receipt', async () => {
    let selected: { invoice: ApiInvoice; preview: ApprovalPreview } | undefined
    for (const id of stored.bulk_candidate_invoice_ids) {
      const invoice = await apiGet<ApiInvoice>(page, `/m/invoices/${id}`)
      expect(invoice).toMatchObject({ severity: 'green', status: 'pending_approval' })
      const preview = await apiGet<ApprovalPreview>(page, `/m/invoices/${id}/approval-preview`)
      if (preview.channel !== 'bank_transfer' || preview.gate_decision === 'DENY' || preview.verification_required) continue
      selected = { invoice, preview }
      break
    }
    expect(selected, 'the seed has a clean bank transfer waiting for owner approval').toBeTruthy()
    const { invoice, preview } = selected!
    const paymentPath = `/m/invoices/${invoice.invoice_id}`
    const pane = await openInvoice(page, invoice.vendor_name!, invoice.number, invoice.invoice_id)
    await openApprovalPreview(pane, preview)
    await pane.getByText('Trả ngay hôm nay', { exact: true }).click()
    await pane.getByRole('button', { name: 'Xác thực và duyệt' }).click()
    const payNow = page.waitForResponse((response) => response.url().endsWith(`${paymentPath}:pay-now`) && response.request().method() === 'POST')
    await stepUp(page, pane)
    expect((await payNow).status()).toBe(202)
    await expect.poll(async () => (await apiGet<ApiInvoice>(page, paymentPath)).status, { timeout: 120_000 }).toBe('paid')
    expect((await apiGet<ApiInvoice>(page, paymentPath)).payment).toMatchObject({ status: 'settled', channel: 'bank_transfer' })
    await expect(pane.getByRole('region', { name: 'Biên nhận chi tiền' })).toContainText('Chuyển khoản')
  })
  errors.expectNone()
})
